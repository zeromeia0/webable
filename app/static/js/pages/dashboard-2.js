/* Page script for templates/dashboard.html (moved out of the template). */
    const chartData = wbData("wb-data-dashboard-2").chart_data;
    const base = window.WebableCharts.darkChartOptions();
    const moneyTick = function (v) {
      if (window.WebableCurrency) return window.WebableCurrency.format(v);
      return 'EUR ' + Number(v).toLocaleString(undefined, { minimumFractionDigits: 0, maximumFractionDigits: 0 });
    };
    const incChart = new Chart(document.getElementById('incomeExpenseChart'), {
      type: 'bar',
      data: {
        labels: chartData.workspace_labels,
        datasets: [
          { label: 'Income', data: chartData.workspace_income, backgroundColor: '#34d399' },
          { label: 'Expenses', data: chartData.workspace_expenses, backgroundColor: '#f87171' }
        ]
      },
      options: Object.assign({}, base, {
        plugins: Object.assign({}, base.plugins, {
          tooltip: Object.assign({}, base.plugins.tooltip, {
            callbacks: {
              title: function (items) {
                const i = items[0].dataIndex;
                return chartData.workspace_labels[i] || '';
              },
              label: function (ctx) {
                return ctx.dataset.label + ': ' + window.WebableCharts.fmtEUR(ctx.parsed.y);
              },
              footer: function (items) {
                const i = items[0].dataIndex;
                const inc = chartData.workspace_income[i] || 0;
                const exp = chartData.workspace_expenses[i] || 0;
                const net = inc - exp;
                return 'Net: ' + window.WebableCharts.fmtEUR(net);
              }
            }
          })
        }),
        scales: {
          x: Object.assign({}, base.scales.x),
          y: Object.assign({}, base.scales.y, { ticks: Object.assign({}, base.scales.y.ticks, { callback: moneyTick }) })
        }
      })
    });
    const savChart = new Chart(document.getElementById('savingsTrendChart'), {
      type: 'line',
      data: {
        labels: chartData.monthly_labels,
        datasets: [{
          label: 'Savings',
          data: chartData.monthly_savings,
          borderColor: '#60a5fa',
          backgroundColor: 'rgba(96,165,250,0.2)',
          fill: true,
          tension: 0.3,
          pointRadius: 2,
          pointHoverRadius: 5
        }]
      },
      options: Object.assign({}, base, {
        plugins: Object.assign({}, base.plugins, {
          tooltip: Object.assign({}, base.plugins.tooltip, {
            callbacks: {
              title: function (items) {
                const i = items[0].dataIndex;
                return 'Month: ' + (chartData.monthly_labels[i] || '');
              },
              label: function (ctx) {
                return 'Savings: ' + window.WebableCharts.fmtEUR(ctx.parsed.y);
              }
            }
          })
        }),
        scales: {
          x: Object.assign({}, base.scales.x),
          y: Object.assign({}, base.scales.y, { ticks: Object.assign({}, base.scales.y.ticks, { callback: moneyTick }) })
        }
      })
    });

    window.webableRefreshCharts = function () {
      if (incChart && incChart.options && incChart.options.scales && incChart.options.scales.y) {
        incChart.options.scales.y.ticks.callback = moneyTick;
        incChart.update();
      }
      if (savChart && savChart.options && savChart.options.scales && savChart.options.scales.y) {
        savChart.options.scales.y.ticks.callback = moneyTick;
        savChart.update();
      }
    };


    (function () {
      const root = document.getElementById('categoryBreakdown');
      if (!root) return;
      const WS_ID = wbData("wb-data-dashboard-2").workspace_id;
      let data = wbData("wb-data-dashboard-2").category_breakdown;
      let cbChart = null;
      const PALETTE = ['#818cf8', '#34d399', '#f59e0b', '#f472b6', '#60a5fa', '#a78bfa', '#fb7185', '#2dd4bf', '#facc15', '#94a3b8', '#c084fc'];
      const fmt = function (n) { return window.WebableCurrency ? window.WebableCurrency.format(n) : Number(n).toFixed(2); };
      const pct = function (n) { return (Math.round(n * 10) / 10).toFixed(1) + '%'; };
      function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }

      function showDetail(i) {
        const c = data.categories[i];
        if (!c) return;
        document.getElementById('cbDetailTitle').textContent = c.category + ' — ' + fmt(c.total) + ' (' + pct(c.share_pct) + ')';
        document.getElementById('cbDetailList').innerHTML = c.entries.map(function (e) {
          const meta = e.kind === 'expense'
            ? ('recurring · ' + fmt(e.unit_amount) + ' × ' + e.months + ' month' + (e.months === 1 ? '' : 's'))
            : ('one-time · ' + esc(e.date));
          return '<li class="flex justify-between gap-3 py-1.5"><span class="min-w-0">' + esc(e.name) +
            ' <span class="text-xs text-slate-500">' + meta + (e.expense_type ? ' · ' + e.expense_type : '') + '</span></span>' +
            '<span class="shrink-0 text-rose-300">' + fmt(e.amount) + '</span></li>';
        }).join('');
        document.getElementById('cbDetail').classList.remove('hidden');
      }

      function render() {
        const cats = data.categories || [];
        document.getElementById('cbRangeText').textContent = data.start + ' → ' + data.end;
        document.getElementById('cbTotal').textContent = fmt(data.total || 0);
        document.getElementById('cbEmpty').classList.toggle('hidden', cats.length > 0);
        document.getElementById('cbChartWrap').classList.toggle('hidden', cats.length === 0);
        document.getElementById('cbDetail').classList.add('hidden');
        document.getElementById('cbTable').innerHTML = cats.length ? cats.map(function (c, i) {
          return '<tr class="border-t border-slate-800 hover:bg-slate-800/50 cursor-pointer" data-cat="' + i + '" tabindex="0">' +
            '<td class="p-2"><span class="inline-block w-2.5 h-2.5 rounded-sm mr-2 align-middle" style="background:' + PALETTE[i % PALETTE.length] + '"></span>' + esc(c.category) + '</td>' +
            '<td class="p-2 text-right text-rose-200">' + fmt(c.total) + '</td>' +
            '<td class="p-2 text-right">' + pct(c.share_pct) + '</td>' +
            '<td class="p-2 text-right text-slate-400">' + c.count + '</td></tr>';
        }).join('') : '<tr><td colspan="4" class="p-3 text-center text-slate-500">No expenses in this period.</td></tr>';
        document.getElementById('cbFixed').innerHTML = (data.fixed_variable || []).map(function (t) {
          const color = t.type === 'fixed' ? 'bg-sky-400' : (t.type === 'variable' ? 'bg-amber-400' : 'bg-slate-500');
          return '<div><div class="flex justify-between text-xs mb-1"><span>' + t.label + '</span><span>' + fmt(t.total) + ' · ' + pct(t.share_pct) + '</span></div>' +
            '<div class="w-full h-2 rounded bg-slate-800"><div class="h-2 rounded ' + color + '" style="width:' + Math.max(0, Math.min(100, t.share_pct)) + '%"></div></div></div>';
        }).join('');
        document.getElementById('cbUnclassifiedHint').classList.toggle('hidden', !data.has_unclassified);

        document.getElementById('cbChartWrap').style.height = Math.max(160, 44 * cats.length + 40) + 'px';
        if (cbChart) cbChart.destroy();
        if (!cats.length) return;
        const base = window.WebableCharts.darkChartOptions();
        cbChart = new Chart(document.getElementById('cbChart'), {
          type: 'bar',
          data: {
            labels: cats.map(function (c) { return c.category; }),
            datasets: [{ label: 'Expenses', data: cats.map(function (c) { return c.total; }), backgroundColor: cats.map(function (_, i) { return PALETTE[i % PALETTE.length]; }), borderRadius: 4 }]
          },
          options: Object.assign({}, base, {
            indexAxis: 'y',
            onClick: function (_e, els) { if (els && els.length) showDetail(els[0].index); },
            plugins: Object.assign({}, base.plugins, {
              legend: { display: false },
              tooltip: Object.assign({}, base.plugins.tooltip, {
                callbacks: {
                  label: function (ctx) {
                    const c = cats[ctx.dataIndex];
                    return [fmt(c.total) + ' · ' + pct(c.share_pct) + ' of expenses', c.count + ' entr' + (c.count === 1 ? 'y' : 'ies') + ' — click for details'];
                  }
                }
              })
            }),
            scales: {
              x: Object.assign({}, base.scales.x, { ticks: Object.assign({}, base.scales.x.ticks, { callback: function (v) { return fmt(v); } }) }),
              y: Object.assign({}, base.scales.y)
            }
          })
        });
      }

      document.getElementById('cbTable').addEventListener('click', function (e) {
        const tr = e.target.closest('[data-cat]');
        if (tr) showDetail(Number(tr.getAttribute('data-cat')));
      });
      document.getElementById('cbTable').addEventListener('keydown', function (e) {
        const tr = e.target.closest('[data-cat]');
        if (tr && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); showDetail(Number(tr.getAttribute('data-cat'))); }
      });
      document.getElementById('cbDetailClose').addEventListener('click', function () { document.getElementById('cbDetail').classList.add('hidden'); });
      document.getElementById('cbRange').addEventListener('change', function (e) {
        const sel = e.target;
        sel.disabled = true;
        fetch('/instances/' + WS_ID + '/category-breakdown?range=' + encodeURIComponent(sel.value), { credentials: 'same-origin' })
          .then(function (r) { if (!r.ok) throw new Error('load'); return r.json(); })
          .then(function (d) { data = d; render(); })
          .catch(function () { alert('Could not load the category breakdown.'); })
          .finally(function () { sel.disabled = false; });
      });
      document.addEventListener('webable:currency', render);
      render();
    })();

    fetch('/api/build-info', { credentials: 'same-origin' })
      .then(function (r) { return r.json(); })
      .then(function (j) {
        var el = document.getElementById('wbAboutDeployment');
        if (!el) return;
        el.textContent = JSON.stringify(j, null, 2);
      })
      .catch(function () {
        var el = document.getElementById('wbAboutDeployment');
        if (el) el.textContent = 'Could not load build info.';
      });
  
