/* Page script for templates/instance.html (moved out of the template). */
      (function () {
        const INSTANCE_ID = wbData("wb-data-instance-1").instance_id;
        const JOB_ID = wbData("wb-data-instance-1").job_id;
        const canvas = document.getElementById('investmentGrowthChart');
        if (!canvas) return;
        const finalEl = document.getElementById('invFinalAmount');
        const invPct = document.getElementById('invPct');
        const invAnnual = document.getElementById('invAnnual');
        const invHorizon = document.getElementById('invHorizon');
        const invInitial = document.getElementById('invInitial');
        const invTiming = document.getElementById('invTiming');
        const invTotalInvested = document.getElementById('invTotalInvested');
        const invProfit = document.getElementById('invProfit');
        const invInitialOut = document.getElementById('invInitialOut');
        const invAssumptions = document.getElementById('invAssumptions');
        let chart;
        let debTimer;
        let abortCtl;
        let projectionTooltipRows = [];
        let lastInvPayload = null;

        function fmtMoney(n) {
          if (window.WebableCurrency && window.WebableCurrency.format) return window.WebableCurrency.format(n);
          return window.WebableCharts.fmtEUR(n);
        }
        function invYAxisTitle() {
          return (window.WebableCurrency && window.WebableCurrency.getCode) ? window.WebableCurrency.getCode() : 'EUR';
        }

        const baseOpts = window.WebableCharts.darkChartOptions();
        const chartOpts = Object.assign({}, baseOpts, {
          interaction: { mode: 'index', intersect: false },
          plugins: Object.assign({}, baseOpts.plugins, {
            legend: { labels: { color: '#cbd5e1', boxWidth: 12, padding: 10 } },
            tooltip: Object.assign({}, baseOpts.plugins.tooltip, {
              filter: function (item) { return item.datasetIndex === 0; },
              callbacks: {
                title: function (items) {
                  const i = items[0] && items[0].dataIndex;
                  const c = lastInvPayload && lastInvPayload.chart;
                  if (!c) return '';
                  return 'Month ' + (i + 1) + ' (' + c.months[i] + ')';
                },
                label: function (ctx) {
                  const i = ctx.dataIndex;
                  const c = lastInvPayload && lastInvPayload.chart;
                  if (!c) return [];
                  const lines = [
                    'Total contributed: ' + fmtMoney(c.cumulative_contributed[i]),
                    'Compound growth: ' + fmtMoney(c.compounded_profit[i]),
                    'Projected balance: ' + fmtMoney(c.investment_balance[i]),
                    'Total projected wealth: ' + fmtMoney(c.accumulated_wealth[i])
                  ];
                  const pt = projectionTooltipRows[i];
                  if (pt && pt.note) lines.push(pt.note);
                  else if (pt && pt.projected_savings != null) lines.push('Projected savings this month: ' + fmtMoney(pt.projected_savings));
                  return lines;
                }
              }
            })
          }),
          scales: {
            x: { ticks: { color: '#94a3b8', maxRotation: 45, minRotation: 0, maxTicksLimit: 18 } },
            y: {
              ticks: { color: '#94a3b8', callback: function (v) { return fmtMoney(v); } },
              title: { display: true, text: invYAxisTitle(), color: '#94a3b8', font: { size: 11 } }
            }
          }
        });

        function applySummary(sum, meta) {
          if (!sum) return;
          finalEl.textContent = fmtMoney(sum.final_investment_balance || 0);
          invInitialOut.textContent = fmtMoney(sum.initial_amount || 0);
          invTotalInvested.textContent = fmtMoney(sum.final_cumulative_contributed || 0);
          invProfit.textContent = fmtMoney(sum.final_compounded_profit || 0);
          if (meta) {
            invAssumptions.textContent = 'Assumptions: ' + meta.annual_rate_pct + '% effective annual return → monthly rate (1 + r)^(1/12) − 1 = ' +
              (meta.effective_monthly_rate * 100).toFixed(4) + '%; contributions at the ' + meta.contribution_timing + ' of each month; ' +
              meta.horizon_months + ' months. Estimates only — not guaranteed returns.';
          }
        }

        function applyInvTax(tax) {
          var line = document.getElementById('invTaxLine');
          if (!line) return;
          if (!tax || !(tax.rate_pct > 0)) { line.classList.add('hidden'); return; }
          line.classList.remove('hidden');
          document.getElementById('invTaxRate').textContent = tax.rate_pct + '% of gains';
          document.getElementById('invAfterTax').textContent = fmtMoney(tax.final_after_tax || 0);
          document.getElementById('invTaxAmt').textContent = fmtMoney(tax.tax || 0);
        }

        function drawFromPayload(payload) {
          lastInvPayload = payload;
          applyInvTax(payload.tax);
          projectionTooltipRows = payload.projection_tooltip || [];
          const c = payload.chart;
          applySummary(payload.summary, payload.meta);
          if (chart) chart.destroy();
          chart = new Chart(canvas, {
            type: 'line',
            data: {
              labels: c.months,
              datasets: [
                {
                  label: 'Total contributed',
                  data: c.cumulative_contributed,
                  borderColor: '#a78bfa',
                  backgroundColor: 'rgba(167,139,250,0.30)',
                  fill: 'origin',
                  borderWidth: 1.5,
                  tension: 0.25,
                  pointRadius: 0,
                  pointHoverRadius: 4
                },
                {
                  label: 'Projected balance (contributions + growth)',
                  data: c.investment_balance,
                  borderColor: '#34d399',
                  fill: { target: '-1', above: 'rgba(52,211,153,0.35)', below: 'rgba(248,113,113,0.35)' },
                  borderWidth: 2.4,
                  tension: 0.25,
                  pointRadius: 0,
                  pointHoverRadius: 5
                },
                {
                  label: 'Total projected wealth',
                  data: c.accumulated_wealth,
                  borderColor: '#60a5fa',
                  borderDash: [6, 4],
                  fill: false,
                  borderWidth: 1.6,
                  tension: 0.25,
                  pointRadius: 0,
                  pointHoverRadius: 4
                }
              ]
            },
            options: chartOpts
          });
          window.webableRefreshCharts = function () {
            if (!chart || !chart.options || !chart.options.scales || !chart.options.scales.y) return;
            chart.options.scales.y.ticks.callback = function (v) { return fmtMoney(v); };
            if (chart.options.scales.y.title) chart.options.scales.y.title.text = invYAxisTitle();
            chart.update();
          };
        }

        async function refreshChart() {
          if (abortCtl) abortCtl.abort();
          abortCtl = new AbortController();
          const q = new URLSearchParams({
            job_id: String(JOB_ID),
            invest_pct: String(invPct.value || 0),
            annual_rate: String(invAnnual.value || 0),
            horizon_years: String(invHorizon.value || 1),
            initial_amount: String(invInitial.value || 0),
            contribution_timing: invTiming.value
          });
          try {
            const res = await fetch('/instances/' + INSTANCE_ID + '/investment-simulation?' + q.toString(), {
              credentials: 'same-origin',
              signal: abortCtl.signal
            });
            if (!res.ok) throw new Error('simulation failed');
            const payload = await res.json();
            drawFromPayload(payload);
          } catch (e) {
            if (e.name === 'AbortError') return;
            finalEl.textContent = '—';
            invTotalInvested.textContent = '—';
            invProfit.textContent = '—';
          }
        }

        function scheduleRefresh() {
          clearTimeout(debTimer);
          debTimer = setTimeout(refreshChart, 280);
        }

        ['input', 'change'].forEach(function (ev) {
          invPct.addEventListener(ev, scheduleRefresh);
          invAnnual.addEventListener(ev, scheduleRefresh);
          invHorizon.addEventListener(ev, scheduleRefresh);
          invInitial.addEventListener(ev, scheduleRefresh);
          invTiming.addEventListener(ev, scheduleRefresh);
        });
        refreshChart();

        document.addEventListener('webable:currency', function () {
          if (lastInvPayload && lastInvPayload.summary) applySummary(lastInvPayload.summary, lastInvPayload.meta);
          if (typeof window.webableRefreshCharts === 'function') window.webableRefreshCharts();
          if (window.WebableCurrency && window.WebableCurrency.scanMoney) window.WebableCurrency.scanMoney(document);
        });

        const exportBtn = document.getElementById('exportProjectionPdf');
        if (exportBtn) {
          exportBtn.addEventListener('click', async function () {
            const fd = new FormData();
            fd.append('job_id', String(JOB_ID));
            fd.append('invest_pct', String(invPct.value || 0));
            fd.append('annual_rate', String(invAnnual.value || 0));
            fd.append('horizon_years', String(invHorizon.value || 1));
            fd.append('initial_amount', String(invInitial.value || 0));
            fd.append('contribution_timing', invTiming.value);
            if (window.WebableCurrency && typeof window.WebableCurrency.getCode === 'function') {
              fd.append('display_currency', window.WebableCurrency.getCode());
            }
            try {
              const res = await fetch('/instances/' + INSTANCE_ID + '/projection-report', {
                method: 'POST',
                body: fd,
                credentials: 'same-origin'
              });
              if (!res.ok) throw new Error('pdf failed');
              await window.WebableDownload.save(res, 'Webable_Long-Term-Projection.pdf');
            } catch (e) {
              alert('Could not generate PDF. Check that you are logged in and dependencies are installed on the server.');
            }
          });
        }
      })();
    
