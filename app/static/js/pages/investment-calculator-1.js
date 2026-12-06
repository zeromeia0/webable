/* Page script for templates/investment_calculator.html (moved out of the template). */
    const INSTANCE_ID = wbData("wb-data-investment-calculator-1").instance_id;
    let icChart;
    let lrChart;
    let lastIcPayload = null;
    const base = window.WebableCharts.darkChartOptions();

    function fmt(n) {
      if (window.WebableCurrency && window.WebableCurrency.format) return window.WebableCurrency.format(n);
      return window.WebableCharts.fmtEUR(n);
    }

    function moneyTick(v) {
      return fmt(v);
    }

    function paintProfitEl(el, v) {
      el.textContent = fmt(v);
      el.classList.remove('text-emerald-300', 'text-rose-300', 'text-slate-200');
      if (Number(v) > 0) el.classList.add('text-emerald-300');
      else if (Number(v) < 0) el.classList.add('text-rose-300');
      else el.classList.add('text-slate-200');
    }

    // Shared chart: contributions area + growth band + balance line, one tooltip row per month.
    function splitChart(canvasId, labels, contributed, balance, extraDatasets, titleFn, extraLines) {
      const opts = Object.assign({}, base, {
        interaction: { mode: 'index', intersect: false },
        plugins: Object.assign({}, base.plugins, {
          legend: { labels: { color: '#cbd5e1', boxWidth: 12, padding: 10 } },
          tooltip: Object.assign({}, base.plugins.tooltip, {
            filter: function (item) { return item.datasetIndex === 0; },
            callbacks: {
              title: function (items) { return titleFn(items[0].dataIndex); },
              label: function (ctx) {
                const i = ctx.dataIndex;
                const lines = [
                  'Total contributed: ' + fmt(contributed[i]),
                  'Compound growth: ' + fmt(balance[i] - contributed[i]),
                  'Projected balance: ' + fmt(balance[i])
                ];
                return extraLines ? lines.concat(extraLines(i)) : lines;
              }
            }
          })
        }),
        scales: {
          x: Object.assign({}, base.scales.x, { ticks: Object.assign({}, base.scales.x.ticks, { maxTicksLimit: 14, autoSkip: true }) }),
          y: Object.assign({}, base.scales.y, { ticks: Object.assign({}, base.scales.y.ticks, { callback: moneyTick }) })
        }
      });
      return new Chart(document.getElementById(canvasId), {
        type: 'line',
        data: {
          labels: labels,
          datasets: [
            { label: 'Total contributions', data: contributed, borderColor: '#a78bfa', backgroundColor: 'rgba(167,139,250,0.30)', fill: 'origin', borderWidth: 1.5, tension: 0.2, pointRadius: 0, pointHoverRadius: 4 },
            { label: 'Projected balance (incl. compound growth)', data: balance, borderColor: '#34d399', fill: { target: '-1', above: 'rgba(52,211,153,0.35)', below: 'rgba(248,113,113,0.35)' }, borderWidth: 2.4, tension: 0.2, pointRadius: 0, pointHoverRadius: 5 }
          ].concat(extraDatasets || [])
        },
        options: opts
      });
    }

    function icBody() {
      return {
        initial_balance: parseFloat(document.getElementById('icInitial').value) || 0,
        monthly_contribution: parseFloat(document.getElementById('icMonthly').value) || 0,
        annual_rate_pct: parseFloat(document.getElementById('icAnnual').value) || 0,
        years: parseFloat(document.getElementById('icYears').value) || 1,
        compounding_per_year: parseInt(document.getElementById('icN').value, 10) || 0,
        contribution_timing: document.getElementById('icTiming').value
      };
    }

    function paintIcSummary(data) {
      const s = data.summary;
      const m = data.meta;
      document.getElementById('icInitialOut').textContent = fmt(s.initial_balance);
      document.getElementById('icMonthlyOut').textContent = fmt(s.monthly_contribution);
      document.getElementById('icFinal').textContent = fmt(s.final_balance);
      document.getElementById('icContrib').textContent = fmt(s.total_contributions);
      paintProfitEl(document.getElementById('icProfit'), s.compound_growth);
      const tx = data.tax || {};
      const taxBox = document.getElementById('icTaxBox');
      if (tx.rate_pct > 0) {
        taxBox.classList.remove('hidden');
        document.getElementById('icTaxText').textContent = 'After ' + tx.rate_pct + '% investment tax on gains: ' + fmt(tx.final_after_tax) +
          ' (tax ' + fmt(tx.tax) + ', gains ' + fmt(tx.gains_pre_tax) + ' → ' + fmt(tx.gains_after_tax) + ').';
      } else {
        taxBox.classList.add('hidden');
      }
      const conv = m.compounding_per_year ? ('nominal rate compounded ' + m.compounding_per_year + '×/year') : 'effective annual rate, monthly rate = (1 + r)^(1/12) − 1';
      document.getElementById('icAssumptions').textContent = 'Assumptions: ' + m.annual_rate_pct + '% per year (' + conv + ' = ' +
        (m.effective_monthly_rate * 100).toFixed(4) + '%/month), contributions at the ' + m.contribution_timing + ' of each month, ' +
        m.months + ' months. Estimates only.';
    }

    let icAbort;
    async function runIc() {
      if (icAbort) icAbort.abort();
      icAbort = new AbortController();
      let res;
      try {
        res = await fetch('/instances/' + INSTANCE_ID + '/investment-calculator/simulate', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          credentials: 'same-origin',
          body: JSON.stringify(icBody()),
          signal: icAbort.signal
        });
      } catch (e) { return; }
      const data = await res.json();
      if (!res.ok) return;
      lastIcPayload = data;
      paintIcSummary(data);
      const d = data.series;
      if (icChart) icChart.destroy();
      icChart = splitChart('icChart', d.labels, d.cumulative_contributed, d.balance, [], function (i) { return 'Month ' + d.month_index[i]; });
      window.webableRefreshCharts = function () {
        [icChart, lrChart].forEach(function (ch) {
          if (!ch || !ch.options || !ch.options.scales || !ch.options.scales.y) return;
          ch.options.scales.y.ticks.callback = moneyTick;
          ch.update();
        });
      };
      const lrA = document.getElementById('lrAnnual');
      if (lrA && !lrA.dataset.touched) lrA.value = String(document.getElementById('icAnnual').value || '0');
    }

    async function exportIcPdf(includeProjection) {
      const body = Object.assign(icBody(), { include_projection: !!includeProjection });
      if (includeProjection) {
        body.invest_pct = parseFloat(document.getElementById('lrPct').value) || 0;
        body.horizon_years = parseFloat(document.getElementById('lrYears').value) || 1;
        body.projection_annual_rate_pct = parseFloat(document.getElementById('lrAnnual').value) || 0;
        body.projection_initial_amount = parseFloat(document.getElementById('lrInitial').value) || 0;
        body.projection_contribution_timing = document.getElementById('lrTiming').value;
      }
      if (window.WebableCurrency && typeof window.WebableCurrency.getCode === 'function') {
        body.display_currency = window.WebableCurrency.getCode();
      }
      try {
        const res = await fetch('/instances/' + INSTANCE_ID + '/investment-calculator/pdf', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          credentials: 'same-origin',
          body: JSON.stringify(body)
        });
        if (!res.ok) throw new Error('pdf');
        await window.WebableDownload.save(res, 'Webable_Investment-Projection.pdf');
      } catch (e) {
        alert('Could not export PDF. Check login and server dependencies.');
      }
    }

    document.getElementById('icRun').addEventListener('click', runIc);
    document.getElementById('icExportPdf').addEventListener('click', function () { exportIcPdf(false); });
    const icHdr = document.getElementById('icExportPdfHeader');
    if (icHdr) icHdr.addEventListener('click', function () { exportIcPdf(false); });
    const lrPdf = document.getElementById('lrExportPdf');
    if (lrPdf) lrPdf.addEventListener('click', function () { exportIcPdf(true); });

    let icDeb;
    ['icInitial','icMonthly','icAnnual','icYears','icN','icTiming'].forEach(function (id) {
      ['input', 'change'].forEach(function (ev) {
        document.getElementById(id).addEventListener(ev, function () { clearTimeout(icDeb); icDeb = setTimeout(runIc, 200); });
      });
    });
    const lrAnnualEl = document.getElementById('lrAnnual');
    if (lrAnnualEl) lrAnnualEl.addEventListener('input', function () { lrAnnualEl.dataset.touched = '1'; });

    let lrTooltipRows = [];
    let lastLrSim = null;
    const lrBtn = document.getElementById('lrRun');
    if (lrBtn) {
      lrBtn.addEventListener('click', async function () {
        const q = new URLSearchParams({
          invest_pct: document.getElementById('lrPct').value,
          annual_rate: document.getElementById('lrAnnual').value,
          horizon_years: document.getElementById('lrYears').value,
          initial_amount: document.getElementById('lrInitial').value || '0',
          contribution_timing: document.getElementById('lrTiming').value
        });
        const res = await fetch('/instances/' + INSTANCE_ID + '/investment-simulation?' + q.toString(), { credentials: 'same-origin' });
        const data = await res.json();
        if (!res.ok) return;
        lastLrSim = data;
        lrTooltipRows = data.projection_tooltip || [];
        paintLrSummary(data);
        const c = data.chart;
        if (lrChart) lrChart.destroy();
        lrChart = splitChart(
          'lrChart', c.months, c.cumulative_contributed, c.investment_balance,
          [{ label: 'Total projected wealth', data: c.accumulated_wealth, borderColor: '#60a5fa', borderDash: [6, 4], fill: false, borderWidth: 1.6, tension: 0.2, pointRadius: 0, pointHoverRadius: 4 }],
          function (i) { return 'Month ' + (i + 1) + ' (' + c.months[i] + ')'; },
          function (i) {
            const pt = lrTooltipRows[i];
            if (!pt) return [];
            if (pt.note) return [pt.note];
            return pt.projected_savings != null ? ['Projected savings: ' + fmt(pt.projected_savings)] : [];
          }
        );
        window.webableRefreshCharts = function () {
          [icChart, lrChart].forEach(function (ch) {
            if (!ch || !ch.options || !ch.options.scales || !ch.options.scales.y) return;
            ch.options.scales.y.ticks.callback = moneyTick;
            ch.update();
          });
        };
      });
    }

    function paintLrSummary(d) {
      const el = document.getElementById('lrSummary');
      if (!el) return;
      el.classList.remove('hidden');
      el.innerHTML =
        '<strong>Initial:</strong> ' + fmt(Number(d.summary.initial_amount || 0)) +
        ' · <strong>Total contributions:</strong> ' + fmt(Number(d.summary.final_cumulative_contributed)) +
        ' · <strong>Compound growth:</strong> ' + fmt(Number(d.summary.final_compounded_profit)) +
        ' · <strong>Projected balance:</strong> ' + fmt(Number(d.summary.final_investment_balance));
    }

    document.addEventListener('webable:currency', function () {
      if (lastIcPayload) paintIcSummary(lastIcPayload);
      if (lastLrSim && lastLrSim.summary) paintLrSummary(lastLrSim);
    });

    runIc();
  
