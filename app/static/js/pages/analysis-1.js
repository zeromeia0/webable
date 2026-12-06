/* Page script for templates/analysis.html (moved out of the template). */
    (function () {
      const raw = document.getElementById('wbAnalysisJson');
      let DATA = {};
      try { DATA = JSON.parse(raw.textContent || '{}'); } catch (e) { DATA = {}; }
      const INSTANCE_ID = wbData("wb-data-analysis-1").instance_id;
      let savChart;
      function fmt(n) {
        if (window.WebableCurrency && window.WebableCurrency.format) return window.WebableCurrency.format(Number(n));
        return '€ ' + Number(n).toFixed(2);
      }
      function moneyClass(n) {
        n = Number(n);
        if (n > 0) return 'text-emerald-300';
        if (n < 0) return 'text-rose-300';
        return 'text-slate-300';
      }
      function renderAll() {
      const hasRecurring = (DATA.top_income_sources && DATA.top_income_sources.length) || (DATA.top_expense_sources && DATA.top_expense_sources.length);
      const hasTrend = DATA.monthly_trend && DATA.monthly_trend.some(function (x) { return x.savings_eur !== 0 || x.inflow_eur !== 0; });
      document.getElementById('analysisEmpty').classList.toggle('hidden', !!(hasRecurring || hasTrend));
      var hs = document.getElementById('anHeadSav');
      hs.textContent = fmt(DATA.headline_savings_eur || 0);
      hs.className = 'text-2xl font-bold mt-2 tabular-nums ' + moneyClass(DATA.headline_savings_eur || 0);
      var mom = DATA.mom || {};
      var momEl = document.getElementById('anMom');
      var dp = mom.savings_delta_pct;
      var de = mom.savings_delta_eur;
      if (de != null && dp != null) {
        momEl.innerHTML = '<span class="' + moneyClass(de) + '">' + fmt(de) + '</span> <span class="text-slate-500">(' + (dp >= 0 ? '+' : '') + Number(dp).toFixed(1) + '%)</span>';
      }
      var st = DATA.statements || {};
      document.getElementById('anStmt').textContent = (st.count || 0) + ' uploaded' + (st.latest_month ? ' · latest ' + st.latest_month : '');
      var pr = DATA.projection || {};
      document.getElementById('anProj').textContent = pr.available
        ? ('Saved run: ' + (pr.saved_months || 0) + ' months · end balance ' + fmt(pr.final_accumulated_eur || 0))
        : 'No completed database calculation yet.';

      function fillTop(id, rows) {
        var ul = document.getElementById(id);
        ul.innerHTML = '';
        (rows || []).forEach(function (r) {
          var li = document.createElement('li');
          li.className = 'flex justify-between gap-3 border-b border-slate-800/80 pb-2';
          li.innerHTML = '<span class="text-slate-300 truncate">' + (r.label || '') + '</span><span class="shrink-0 text-slate-100 font-medium">' + fmt(r.amount_eur) + ' <span class="text-slate-500 text-xs">(' + r.pct + '%)</span></span>';
          ul.appendChild(li);
        });
        if (!(rows || []).length) {
          var li = document.createElement('li');
          li.className = 'text-slate-500';
          li.textContent = 'No data yet.';
          ul.appendChild(li);
        }
      }
      fillTop('anTopInc', DATA.top_income_sources);
      fillTop('anTopExp', DATA.top_expense_sources);

      var insUl = document.getElementById('anInsights');
      insUl.innerHTML = '';
      (DATA.insights || []).forEach(function (t) {
        var li = document.createElement('li');
        li.textContent = t;
        insUl.appendChild(li);
      });
      if (!(DATA.insights || []).length) {
        var li = document.createElement('li');
        li.textContent = 'Keep logging transactions — insights appear as patterns emerge.';
        insUl.appendChild(li);
      }
      var eh = DATA.emergency_fund_hint || {};
      document.getElementById('anEmerg').textContent = (eh.note || '') + ' Recurring expenses ≈ ' + fmt(eh.recurring_expenses_monthly_eur || 0) + '/mo; rough 6-month cushion ≈ ' + fmt(eh.suggested_6m_buffer_eur || 0) + '.' +
        (eh.months_covered != null ? ' Your emergency fund covers ≈ ' + eh.months_covered + ' months of recurring expenses.' : '');
      document.getElementById('anEmergHave').textContent = 'You have ' + fmt(eh.current_emergency_fund_eur || 0) +
        ((eh.still_needed_eur || 0) > 0 ? ' · still needed ' + fmt(eh.still_needed_eur) : ' · target reached');
      var ePct = eh.progress_pct == null ? 0 : eh.progress_pct;
      document.getElementById('anEmergPct').textContent = eh.progress_pct == null ? '—' : ePct + '%';
      document.getElementById('anEmergBar').style.width = Math.max(0, Math.min(100, ePct)) + '%';

      function buildCharts() {
        var base = window.WebableCharts.darkChartOptions();
        var moneyTick = function (v) { return fmt(v); };
        var trend = DATA.monthly_trend || [];
        var labels = trend.map(function (x) { return x.month; });
        var savings = trend.map(function (x) { return x.savings_eur; });
        if (savChart) savChart.destroy();
        savChart = new Chart(document.getElementById('anChartSav'), {
          type: 'line',
          data: {
            labels: labels,
            datasets: [{
              label: 'Net savings',
              data: savings,
              borderColor: '#34d399',
              backgroundColor: 'rgba(52,211,153,0.15)',
              tension: 0.25,
              fill: true,
              pointRadius: 3,
              pointHoverRadius: 6,
              pointBackgroundColor: '#34d399'
            }]
          },
          options: Object.assign({}, base, {
            scales: {
              x: { ticks: { color: '#94a3b8' } },
              y: { ticks: { color: '#94a3b8', callback: moneyTick } }
            },
            plugins: {
              tooltip: Object.assign({}, base.plugins.tooltip, {
                callbacks: {
                  label: function (ctx) { return 'Savings: ' + fmt(ctx.parsed.y); }
                }
              })
            }
          })
        });
        window.webableRefreshCharts = function () {
          if (savChart && savChart.options.scales && savChart.options.scales.y) {
            savChart.options.scales.y.ticks.callback = moneyTick;
            savChart.update();
          }
        };
      }
      buildCharts();
      }
      renderAll();
      document.addEventListener('webable:balances', function (e) {
        if (!e.detail || e.detail.instanceId !== INSTANCE_ID) return;
        fetch('/instances/' + INSTANCE_ID + '/analysis-data', { credentials: 'same-origin' })
          .then(function (r) { return r.ok ? r.json() : null; })
          .then(function (d) { if (d) { DATA = d; renderAll(); } })
          .catch(function () { /* keep current view */ });
      });
      document.addEventListener('webable:currency', function () {
        if (typeof window.webableRefreshCharts === 'function') window.webableRefreshCharts();
      });
    })();
  
