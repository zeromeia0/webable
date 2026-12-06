/* Page script for templates/reports.html (moved out of the template). */
    const INSTANCE_ID = wbData("wb-data-reports-1").instance_id;
    const DOC_CATS = (function () {
      var ids = JSON.parse(document.getElementById('docCatsJson').textContent || '[]');
      var names = JSON.parse(document.getElementById('docCatNamesJson').textContent || '[]');
      return ids.map(function (id, i) { return { id: id, name: names[i] }; });
    })();
    const BOOT = wbData("wb-data-reports-1").report_bootstrap;
    const base = window.WebableCharts.darkChartOptions();
    const DAY = 86400000;
    let charts = {};
    let deb;
    let activePreset = 'last_6_months';
    let currentReportParams = { preset: 'last_6_months', start: null, end: null };
    let lastReportData = null;
    let reportLoading = false;
    let reportLoadToken = 0;
    // Slider span; widened when a preset or typed date falls outside it.
    let span = { min: null, max: null };

    function parseISODate(s) {
      if (!s) return null;
      const d = new Date(String(s).slice(0, 10) + 'T12:00:00');
      return isNaN(d) ? null : d;
    }

    function dateToISO(d) {
      const y = d.getFullYear();
      const m = String(d.getMonth() + 1).padStart(2, '0');
      const day = String(d.getDate()).padStart(2, '0');
      return y + '-' + m + '-' + day;
    }

    function initSpan() {
      const today = parseISODate(dateToISO(new Date()));
      span.min = parseISODate(BOOT.date_bounds && BOOT.date_bounds.min) || new Date(today.getTime() - 365 * DAY);
      span.max = parseISODate(BOOT.date_bounds && BOOT.date_bounds.max) || today;
      if (span.max < today) span.max = today;
      if (span.max.getTime() - span.min.getTime() < DAY) span.min = new Date(span.max.getTime() - 365 * DAY);
    }

    function widenSpan(startIso, endIso) {
      const s = parseISODate(startIso);
      const e = parseISODate(endIso);
      if (s && s < span.min) span.min = s;
      if (e && e > span.max) span.max = e;
    }

    function ordToDate(o) {
      // span dates sit at local noon, so rounding to whole days never crosses midnight.
      const days = Math.round(((o / 1000) * (span.max.getTime() - span.min.getTime())) / DAY);
      return new Date(span.min.getTime() + days * DAY);
    }

    function dateIsoToOrd(iso) {
      const d = parseISODate(iso);
      const width = span.max.getTime() - span.min.getTime();
      if (!d || width <= 0) return 0;
      return Math.round(Math.max(0, Math.min(1000, ((d.getTime() - span.min.getTime()) / width) * 1000)));
    }

    function fmtEUR(n) {
      if (window.WebableCurrency && window.WebableCurrency.format) return window.WebableCurrency.format(n);
      return window.WebableCharts.fmtEUR(n);
    }

    function moneyTick(v) {
      return fmtEUR(v);
    }

    function esc(s) {
      return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
        return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
      });
    }

    function fetchReport(params) {
      const q = new URLSearchParams(params);
      return fetch('/instances/' + INSTANCE_ID + '/reports/data?' + q.toString(), { credentials: 'same-origin' }).then(function (r) {
        if (r.status === 401) throw new Error('Your session expired — please log in again.');
        if (!r.ok) throw new Error('Report request failed (' + r.status + ')');
        return r.json();
      });
    }

    function setReportLoading(on) {
      reportLoading = on;
      var btn = document.getElementById('exportReportsPdf');
      if (btn) btn.disabled = on;
      var ind = document.getElementById('reportLoading');
      if (ind) ind.classList.toggle('hidden', !on);
    }

    function showReportError(msg) {
      var el = document.getElementById('reportLoadErr');
      if (!el) return;
      el.textContent = msg || '';
      el.classList.toggle('hidden', !msg);
    }

    // Draw thumbs, fill and labels for the given ISO dates (no data fetch).
    function paintRange(startIso, endIso, opts) {
      opts = opts || {};
      const lo = document.getElementById('rangeLo');
      const hi = document.getElementById('rangeHi');
      if (!opts.fromSlider) {
        lo.value = String(dateIsoToOrd(startIso));
        hi.value = String(dateIsoToOrd(endIso));
      }
      const a = Math.min(+lo.value, +hi.value);
      const b = Math.max(+lo.value, +hi.value);
      const fill = document.getElementById('rangeFill');
      fill.style.left = (a / 10) + '%';
      fill.style.width = ((b - a) / 10) + '%';
      document.getElementById('boundLo').textContent = dateToISO(span.min);
      document.getElementById('boundHi').textContent = dateToISO(span.max);
      document.getElementById('rangeLabel').textContent = (startIso || '—') + ' → ' + (endIso || '—');
      const ds = document.getElementById('dateStart');
      const de = document.getElementById('dateEnd');
      if (document.activeElement !== ds) ds.value = startIso || '';
      if (document.activeElement !== de) de.value = endIso || '';
    }

    function markPreset(preset) {
      document.querySelectorAll('.preset').forEach(function (b) {
        const on = b.getAttribute('data-preset') === preset;
        b.classList.toggle('ring-2', on);
        b.classList.toggle('ring-indigo-400', on);
        b.classList.toggle('bg-indigo-600/30', on);
      });
    }

    function render(data) {
      lastReportData = data;
      const t = data.totals || {};
      const net = Number(t.net || 0);
      document.getElementById('totalsBox').innerHTML =
        '<div class="text-slate-400">Total income</div><div class="font-semibold text-emerald-300">' + fmtEUR(t.total_income != null ? t.total_income : (t.oneoff_income || 0)) + '</div>' +
        '<div class="text-slate-400">Total expenses</div><div class="font-semibold text-rose-300">' + fmtEUR(t.total_expenses != null ? t.total_expenses : (t.oneoff_expenses || 0)) + '</div>' +
        '<div class="text-slate-400">Net</div><div class="font-semibold ' + (net < 0 ? 'text-rose-300' : 'text-emerald-300') + '">' + fmtEUR(net) + '</div>' +
        '<div class="text-slate-400">One-off</div><div class="text-xs">' + fmtEUR(t.oneoff_expenses || 0) + ' exp · ' + fmtEUR(t.oneoff_income || 0) + ' inc</div>' +
        '<div class="text-slate-400">Recurring in range</div><div class="text-xs">' + fmtEUR(t.recurring_expenses_in_range || 0) + ' exp · ' + fmtEUR(t.recurring_income_in_range || 0) + ' inc</div>' +
        '<div class="text-slate-400">Txn counts</div><div>' + (t.transaction_count_expenses || 0) + ' exp · ' + (t.transaction_count_income || 0) + ' inc · ' + (t.months_in_range || 0) + ' mo</div>';

      function fillTable(id, rows) {
        const tb = document.querySelector('#' + id + ' tbody');
        tb.innerHTML = '';
        (rows || []).forEach(function (r) {
          const tr = document.createElement('tr');
          tr.className = 'border-b border-slate-800/80';
          tr.innerHTML = '<td class="py-2 pr-2">' + esc(r.key) + '</td><td>' + fmtEUR(r.total) + '</td><td>' + r.pct_of_total + '%</td><td>' + r.count + '</td><td>' + fmtEUR(r.average) + '</td>';
          tb.appendChild(tr);
        });
        if (!(rows || []).length) {
          tb.innerHTML = '<tr><td colspan="5" class="py-3 text-slate-500">No spending in this range.</td></tr>';
        }
      }
      fillTable('catTable', data.top_categories);
      fillTable('merchTable', data.top_merchants);

      const monthly = data.monthly || [];
      const months = monthly.map(function (m) { return m.month; });
      const spend = monthly.map(function (m) { return m.oneoff_expenses; });
      const recSpend = monthly.map(function (m) { return m.recurring_expenses || 0; });
      const totExp = monthly.map(function (m) { return m.total_expenses; });
      const totInc = monthly.map(function (m) { return m.total_income; });

      function ensureChart(id, cfg) {
        const el = document.getElementById(id);
        if (!el) return;
        if (charts[id]) charts[id].destroy();
        charts[id] = new Chart(el, cfg);
      }
      function dropChart(id) {
        if (charts[id]) { charts[id].destroy(); charts[id] = null; }
      }

      const catTotals = (data.charts && data.charts.category_totals) ? data.charts.category_totals : {};
      const labels = Object.keys(catTotals);
      const vals = labels.map(function (k) { return catTotals[k]; });
      const catEmpty = document.getElementById('chartCatEmpty');
      if (labels.length) {
        catEmpty.classList.add('hidden');
        const catSum = vals.reduce(function (s, v) { return s + Number(v || 0); }, 0) || 1;
        // Doughnuts have no x/y axes, so build options without base.scales.
        ensureChart('chartCat', {
          type: 'doughnut',
          data: {
            labels: labels,
            datasets: [{ data: vals, borderColor: '#0f172a', borderWidth: 2, backgroundColor: ['#6366f1','#8b5cf6','#ec4899','#f97316','#eab308','#22c55e','#14b8a6','#64748b'] }]
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
              legend: { position: 'right', labels: { color: '#cbd5e1', boxWidth: 12, padding: 10 } },
              tooltip: Object.assign({}, base.plugins.tooltip, {
                callbacks: {
                  label: function (ctx) {
                    const raw = Number(ctx.parsed) || 0;
                    return [ctx.label + ': ' + fmtEUR(raw), 'Share: ' + window.WebableCharts.fmtPct(raw / catSum * 100, 1)];
                  }
                }
              })
            }
          }
        });
      } else {
        dropChart('chartCat');
        catEmpty.classList.remove('hidden');
      }

      const topLabels = (data.charts && data.charts.top_category_labels) ? data.charts.top_category_labels : [];
      const topVals = (data.charts && data.charts.top_category_values) ? data.charts.top_category_values : [];
      const topRows = data.top_categories || [];
      ensureChart('chartTop', {
        type: 'bar',
        data: { labels: topLabels, datasets: [{ label: 'Spent', data: topVals, backgroundColor: '#6366f1', borderRadius: 4 }] },
        options: Object.assign({}, base, {
          plugins: Object.assign({}, base.plugins, {
            legend: { display: false },
            tooltip: Object.assign({}, base.plugins.tooltip, {
              callbacks: {
                label: function (ctx) {
                  const row = topRows[ctx.dataIndex];
                  const lines = ['Amount: ' + fmtEUR(ctx.parsed.y)];
                  if (row) {
                    lines.push('Share of spend: ' + window.WebableCharts.fmtPct(row.pct_of_total, 1));
                    lines.push('Entries: ' + (row.count != null ? row.count : '—'));
                    lines.push('Average: ' + fmtEUR(row.average || 0));
                  }
                  return lines;
                }
              }
            })
          }),
          scales: {
            x: Object.assign({}, base.scales.x),
            y: Object.assign({}, base.scales.y, { beginAtZero: true, ticks: Object.assign({}, base.scales.y.ticks, { callback: moneyTick }) })
          }
        })
      });

      var spendEmpty = document.getElementById('chartSpendTimeEmpty');
      var hasSpendSeries = months.length && totExp.some(function (v) { return Number(v) !== 0; });
      if (hasSpendSeries) {
        if (spendEmpty) spendEmpty.classList.add('hidden');
        ensureChart('chartSpendTime', {
          type: 'bar',
          data: {
            labels: months,
            datasets: [
              { label: 'Recurring', data: recSpend, backgroundColor: 'rgba(248,113,113,0.45)', stack: 's', borderRadius: 3 },
              { label: 'One-off', data: spend, backgroundColor: '#f87171', stack: 's', borderRadius: 3 }
            ]
          },
          options: Object.assign({}, base, {
            plugins: Object.assign({}, base.plugins, {
              tooltip: Object.assign({}, base.plugins.tooltip, {
                callbacks: {
                  title: function (items) { return 'Month: ' + (months[items[0].dataIndex] || ''); },
                  label: function (ctx) { return ctx.dataset.label + ': ' + fmtEUR(ctx.parsed.y); },
                  footer: function (items) {
                    const m = monthly[items[0].dataIndex];
                    return m ? 'Total: ' + fmtEUR(m.total_expenses || 0) : '';
                  }
                }
              })
            }),
            scales: {
              x: Object.assign({}, base.scales.x, { stacked: true }),
              y: Object.assign({}, base.scales.y, { stacked: true, beginAtZero: true, ticks: Object.assign({}, base.scales.y.ticks, { callback: moneyTick }) })
            }
          })
        });
      } else {
        dropChart('chartSpendTime');
        if (spendEmpty) spendEmpty.classList.remove('hidden');
      }

      ensureChart('chartIncExp', {
        type: 'bar',
        data: {
          labels: months,
          datasets: [
            { label: 'Total income', data: totInc, backgroundColor: '#34d399', borderRadius: 3 },
            { label: 'Total expenses', data: totExp, backgroundColor: '#f87171', borderRadius: 3 }
          ]
        },
        options: Object.assign({}, base, {
          scales: {
            x: Object.assign({}, base.scales.x),
            y: Object.assign({}, base.scales.y, { beginAtZero: true, ticks: Object.assign({}, base.scales.y.ticks, { callback: moneyTick }) })
          },
          plugins: Object.assign({}, base.plugins, {
            tooltip: Object.assign({}, base.plugins.tooltip, {
              callbacks: {
                title: function (items) { return 'Month: ' + (months[items[0].dataIndex] || ''); },
                label: function (ctx) { return ctx.dataset.label + ': ' + fmtEUR(ctx.parsed.y); },
                footer: function (items) {
                  const m = monthly[items[0].dataIndex];
                  return m ? 'Net: ' + fmtEUR(m.net != null ? m.net : (m.total_income - m.total_expenses)) : '';
                }
              }
            })
          })
        })
      });
      window.webableRefreshCharts = function () {
        Object.keys(charts).forEach(function (k) {
          var ch = charts[k];
          if (!ch || !ch.options || !ch.options.scales || !ch.options.scales.y) return;
          ch.options.scales.y.ticks.callback = moneyTick;
          ch.update();
        });
      };
      renderRangeChart(data);
      const r = data.range || {};
      if (r.start && r.end) {
        widenSpan(r.start, r.end);
        paintRange(r.start, r.end);
      }
    }

    // Chart inside the "Time range & export" box; updated in place so dragging feels live.
    function renderRangeChart(data) {
      const daily = data.daily || [];
      const useDaily = daily.length > 0;
      const rows = useDaily
        ? daily.map(function (d) { return { label: d.date, inc: d.income, exp: d.expenses }; })
        : (data.monthly || []).map(function (m) { return { label: m.month, inc: m.total_income, exp: m.total_expenses }; });
      const labels = rows.map(function (r) { return r.label; });
      const inc = rows.map(function (r) { return r.inc; });
      const exp = rows.map(function (r) { return r.exp; });
      let run = 0;
      const net = rows.map(function (r) { run += (r.inc || 0) - (r.exp || 0); return Math.round(run * 100) / 100; });
      const t = data.totals || {};
      document.getElementById('rangeGranularity').textContent = useDaily ? '· per day' : '· per month';
      document.getElementById('rangeSummary').textContent =
        'In ' + fmtEUR(t.total_income || 0) + ' · Out ' + fmtEUR(t.total_expenses || 0) + ' · Net ' + fmtEUR(t.net || 0);
      const empty = !rows.some(function (r) { return (r.inc || 0) !== 0 || (r.exp || 0) !== 0; });
      document.getElementById('chartRangeEmpty').classList.toggle('hidden', !empty);
      const ch = charts.chartRange;
      if (ch) {
        ch.data.labels = labels;
        ch.data.datasets[0].data = inc;
        ch.data.datasets[1].data = exp;
        ch.data.datasets[2].data = net;
        const pr = useDaily && labels.length > 45 ? 0 : 2;
        ch.data.datasets.forEach(function (ds) { ds.pointRadius = pr; });
        ch.update();
        return;
      }
      charts.chartRange = new Chart(document.getElementById('chartRange'), {
        type: 'line',
        data: {
          labels: labels,
          datasets: [
            { label: 'Income', data: inc, borderColor: '#34d399', backgroundColor: 'rgba(52,211,153,0.12)', fill: true, tension: 0.25, pointRadius: 2, borderWidth: 2 },
            { label: 'Expenses', data: exp, borderColor: '#f87171', backgroundColor: 'rgba(248,113,113,0.12)', fill: true, tension: 0.25, pointRadius: 2, borderWidth: 2 },
            { label: 'Running balance', data: net, borderColor: '#818cf8', backgroundColor: 'transparent', borderDash: [5, 4], tension: 0.25, pointRadius: 2, borderWidth: 2, yAxisID: 'y2' }
          ]
        },
        options: Object.assign({}, base, {
          animation: { duration: 250 },
          interaction: { mode: 'index', intersect: false },
          plugins: Object.assign({}, base.plugins, {
            tooltip: Object.assign({}, base.plugins.tooltip, {
              callbacks: { label: function (ctx) { return ctx.dataset.label + ': ' + fmtEUR(ctx.parsed.y); } }
            })
          }),
          scales: {
            x: Object.assign({}, base.scales.x, { ticks: Object.assign({}, base.scales.x.ticks, { maxTicksLimit: 12, autoSkip: true }) }),
            y: Object.assign({}, base.scales.y, { beginAtZero: true, ticks: Object.assign({}, base.scales.y.ticks, { callback: moneyTick }) }),
            y2: { position: 'right', grid: { drawOnChartArea: false }, ticks: { color: '#a5b4fc', callback: moneyTick } }
          }
        })
      });
    }

    function load(preset, start, end) {
      const params = {};
      if (preset) {
        params.preset = preset;
        currentReportParams = { preset: preset, start: null, end: null };
      } else if (start && end) {
        params.start_date = start;
        params.end_date = end;
        currentReportParams = { preset: null, start: start, end: end };
      } else {
        currentReportParams = { preset: null, start: null, end: null };
      }
      var token = ++reportLoadToken;
      setReportLoading(true);
      showReportError(null);
      fetchReport(params).then(function (data) {
        if (token !== reportLoadToken) return;
        render(data);
        setReportLoading(false);
      }).catch(function (err) {
        if (token !== reportLoadToken) return;
        setReportLoading(false);
        showReportError(err.message || 'Could not load report data.');
      });
    }

    function sliderDates() {
      const a = Math.min(+document.getElementById('rangeLo').value, +document.getElementById('rangeHi').value);
      const b = Math.max(+document.getElementById('rangeLo').value, +document.getElementById('rangeHi').value);
      return [dateToISO(ordToDate(a)), dateToISO(ordToDate(b))];
    }

    function onRangeSliderInput() {
      const d = sliderDates();
      paintRange(d[0], d[1], { fromSlider: true });
      activePreset = 'custom';
      markPreset(null);
      clearTimeout(deb);
      deb = setTimeout(function () {
        const dd = sliderDates();
        load(null, dd[0], dd[1]);
      }, 120);
    }

    document.querySelectorAll('.preset').forEach(function (btn) {
      btn.addEventListener('click', function () {
        activePreset = btn.getAttribute('data-preset');
        markPreset(activePreset);
        load(activePreset, null, null);
      });
    });
    document.getElementById('rangeLo').addEventListener('input', onRangeSliderInput);
    document.getElementById('rangeHi').addEventListener('input', onRangeSliderInput);

    function applyDateInputsToRange() {
      var ds = document.getElementById('dateStart');
      var de = document.getElementById('dateEnd');
      if (!ds.value || !de.value) return;
      let s = ds.value;
      let e = de.value;
      if (s > e) { const tmp = s; s = e; e = tmp; }
      widenSpan(s, e);
      paintRange(s, e);
      activePreset = 'custom';
      markPreset(null);
      load(null, s, e);
    }
    document.getElementById('dateStart').addEventListener('change', applyDateInputsToRange);
    document.getElementById('dateEnd').addEventListener('change', applyDateInputsToRange);

    document.getElementById('exportReportsPdf').addEventListener('click', async function () {
      if (reportLoading) {
        showReportError('Please wait until the report finishes loading.');
        return;
      }
      if (!lastReportData) {
        showReportError('Load a time range first, then export.');
        return;
      }
      const fd = new FormData();
      var range = lastReportData.range || {};
      var start = range.start || currentReportParams.start;
      var end = range.end || currentReportParams.end;
      if (start && end) {
        fd.append('start_date', start);
        fd.append('end_date', end);
      } else if (currentReportParams.preset) {
        fd.append('preset', currentReportParams.preset);
      }
      if (window.WebableCurrency && typeof window.WebableCurrency.getCode === 'function') {
        fd.append('display_currency', window.WebableCurrency.getCode());
      }
      var btn = document.getElementById('exportReportsPdf');
      btn.disabled = true;
      const prevText = btn.textContent;
      btn.textContent = 'Exporting…';
      showReportError(null);
      try {
        const res = await fetch('/instances/' + INSTANCE_ID + '/reports/pdf', { method: 'POST', body: fd, credentials: 'same-origin' });
        if (!res.ok) {
          var detail = 'PDF export failed (' + res.status + ')';
          try {
            var j = await res.json();
            if (j.detail) detail = String(j.detail);
          } catch (e2) { /* ignore */ }
          throw new Error(detail);
        }
        if (Number(res.headers.get('Content-Length') || 1000) < 100) throw new Error('PDF file was empty.');
        await window.WebableDownload.save(res, 'Webable_Spending-Report.pdf');
      } catch (e) {
        showReportError(e.message || 'Could not export PDF.');
      } finally {
        btn.textContent = prevText;
        btn.disabled = reportLoading;
      }
    });

    document.getElementById('stmtUploadForm').addEventListener('submit', async function (e) {
      e.preventDefault();
      var msg = document.getElementById('stmtUploadMsg');
      var btn = document.getElementById('stmtUploadBtn');
      msg.textContent = '';
      msg.className = 'text-xs text-amber-300/90 max-w-xs';
      var fd = new FormData(e.target);
      btn.disabled = true;
      try {
        var res = await fetch('/instances/' + INSTANCE_ID + '/bank-statements/upload', { method: 'POST', body: fd, credentials: 'same-origin' });
        var data = await res.json().catch(function () { return {}; });
        if (!res.ok) throw new Error((data.detail) || 'Upload failed');
        var det = data.detection || {};
        var MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
        var label = MONTHS[Number(String(data.statement_month).slice(5, 7)) - 1] + ' ' + String(data.statement_month).slice(0, 4);
        if (det.corrected) {
          msg.textContent = 'Saved as ' + label + ' — the PDF covers ' + det.period_start + ' to ' + det.period_end + ', not ' + det.typed_month + '.';
        } else if (det.detected) {
          msg.textContent = 'Saved as ' + label + ' (period ' + det.period_start + ' to ' + det.period_end + ', read from the PDF).';
        } else {
          msg.textContent = 'Saved as ' + label + '.';
        }
        msg.className = 'text-xs text-emerald-300 max-w-xs';
        e.target.reset();
        setTimeout(function () { location.reload(); }, det.detected ? 2500 : 600);
      } catch (err) {
        msg.textContent = err.message || 'Upload failed';
      } finally {
        btn.disabled = false;
      }
    });
    // Sort any document table (bank statements, each Other documents category). Default: newest month first.
    // The choice is remembered per table in this browser.
    (function () {
      function key(row, field) {
        if (field === 'name') { var c = row.querySelector('.rename-cell'); return (c ? c.textContent : '').trim().toLowerCase(); }
        return row.getAttribute('data-' + field) || '';
      }
      function sortBody(body, mode) {
        var parts = mode.split('-'), field = parts[0], dir = parts[1] === 'asc' ? 1 : -1;
        var rows = Array.prototype.slice.call(body.querySelectorAll('tr'));
        function cmp(x, y) { return x < y ? -1 : x > y ? 1 : 0; }
        rows.sort(function (a, b) {
          var ka = key(a, field), kb = key(b, field);
          if (!ka !== !kb) return ka ? -1 : 1;  // rows without a month/date always go last
          var c = field === 'name' ? ka.localeCompare(kb, undefined, { numeric: true, sensitivity: 'base' }) : cmp(ka, kb);
          if (c !== 0) return c * dir;
          return cmp(key(b, 'uploaded'), key(a, 'uploaded'));  // tie: newest upload first
        });
        rows.forEach(function (r) { body.appendChild(r); });
      }
      function store(k, v) { try { if (v) localStorage.setItem(k, v); else localStorage.removeItem(k); } catch (e) { /* ignore */ } }
      function load(k) { try { return localStorage.getItem(k) || ''; } catch (e) { return ''; } }
      document.querySelectorAll('[data-sort-body]').forEach(function (body) {
        var id = body.getAttribute('data-sort-body');
        var select = document.querySelector('.doc-sort[data-sort-key="' + id + '"]');
        var bankSel = document.querySelector('.bank-filter[data-filter-key="' + id + '"]');
        var storeKey = 'webable.docSort.' + INSTANCE_ID + '.' + id;
        var bankKey = 'webable.docBank.' + INSTANCE_ID + '.' + id;
        var mode = load(storeKey) || 'month-desc';
        if (select && !select.querySelector('option[value="' + mode + '"]')) mode = 'month-desc';
        // Bank filter: only rows of that bank, always newest to oldest.
        function apply() {
          var bank = bankSel ? bankSel.value : '';
          Array.prototype.forEach.call(body.querySelectorAll('tr'), function (r) {
            r.classList.toggle('hidden', !!bank && (r.getAttribute('data-bank') || '') !== bank);
          });
          if (select) { select.disabled = !!bank; select.title = bank ? 'Filtered by bank: newest first' : ''; }
          sortBody(body, bank ? 'month-desc' : mode);
        }
        if (bankSel) {
          var seen = {};
          Array.prototype.forEach.call(body.querySelectorAll('tr'), function (r) { seen[r.getAttribute('data-bank') || ''] = true; });
          var names = Object.keys(seen).filter(Boolean).sort(function (a, b) { return a.localeCompare(b); });
          names.forEach(function (n) { var o = document.createElement('option'); o.value = n; o.textContent = n; bankSel.appendChild(o); });
          if (names.length && Object.keys(seen).length > 1) bankSel.closest('.bank-filter-wrap').classList.remove('hidden');
          else bankSel = null;
        }
        if (bankSel) {
          var saved = load(bankKey);
          if (saved && bankSel.querySelector('option[value="' + CSS.escape(saved) + '"]')) bankSel.value = saved;
          bankSel.addEventListener('change', function () { store(bankKey, bankSel.value); apply(); });
        }
        if (select) {
          select.value = mode;
          select.addEventListener('change', function () { mode = select.value; store(storeKey, mode); apply(); });
        }
        apply();
      });
    })();

    // Bank picker: type a code or a name (accents/case ignored); "Other" keeps what was typed.
    (function () {
      var BANKS = wbData("wb-data-reports-1").bank_options;
      var input = document.getElementById('bankInput');
      var list = document.getElementById('bankList');
      var active = -1;
      function fold(s) { return String(s || '').normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/\s+/g, ' ').trim(); }
      function matches(q) {
        if (!q) return BANKS.slice();
        var words = q.split(' ');
        var hits = BANKS.filter(function (b) { return words.every(function (w) { return b.search.indexOf(w) !== -1; }); });
        // exact code first, then codes/names starting with the query
        return hits.sort(function (a, b) {
          function rank(x) { var c = fold(x.code), n = fold(x.name); return c === q ? 0 : (c.indexOf(q) === 0 ? 1 : (n.indexOf(q) === 0 ? 2 : 3)); }
          return rank(a) - rank(b);
        });
      }
      function close() { list.classList.add('hidden'); input.setAttribute('aria-expanded', 'false'); active = -1; }
      function choose(value) { input.value = value; close(); }
      function render() {
        var q = fold(input.value);
        var items = matches(q);
        list.innerHTML = '';
        items.forEach(function (b) {
          var li = document.createElement('li');
          li.setAttribute('role', 'option');
          li.className = 'px-3 py-1.5 cursor-pointer hover:bg-slate-800 flex items-center gap-2';
          li.innerHTML = '<span class="font-mono text-xs text-emerald-300 w-9 shrink-0"></span><span class="text-slate-200"></span><span class="ml-auto text-[10px] text-slate-500"></span>';
          li.children[0].textContent = b.code;
          li.children[1].textContent = b.name;
          li.children[2].textContent = b.country;
          li.dataset.value = b.label;
          list.appendChild(li);
        });
        var typed = input.value.trim();
        var exact = items.some(function (b) { return fold(b.code) === q || fold(b.name) === q || fold(b.label) === q; });
        var other = document.createElement('li');
        other.setAttribute('role', 'option');
        other.className = 'px-3 py-1.5 cursor-pointer hover:bg-slate-800 text-slate-400 border-t border-slate-800';
        if (typed && !exact) {
          other.textContent = 'Other: use “' + typed + '”';
          other.dataset.value = typed;
        } else {
          other.textContent = 'Other — not in the list? Just type its name';
          other.dataset.value = '';
          other.dataset.other = '1';
        }
        list.appendChild(other);
        active = -1;
        list.classList.remove('hidden');
        input.setAttribute('aria-expanded', 'true');
      }
      function highlight() {
        Array.prototype.forEach.call(list.children, function (li, i) { li.classList.toggle('bg-slate-800', i === active); });
        if (list.children[active]) list.children[active].scrollIntoView({ block: 'nearest' });
      }
      input.addEventListener('focus', render);
      input.addEventListener('input', render);
      input.addEventListener('keydown', function (e) {
        if (list.classList.contains('hidden')) return;
        var n = list.children.length;
        if (e.key === 'ArrowDown') { e.preventDefault(); active = (active + 1) % n; highlight(); }
        else if (e.key === 'ArrowUp') { e.preventDefault(); active = (active - 1 + n) % n; highlight(); }
        else if (e.key === 'Enter' && active >= 0) {
          e.preventDefault();
          var li = list.children[active];
          if (li.dataset.other) { input.focus(); close(); } else choose(li.dataset.value);
        } else if (e.key === 'Escape') close();
      });
      list.addEventListener('mousedown', function (e) {
        var li = e.target.closest('li');
        if (!li) return;
        e.preventDefault();
        if (li.dataset.other) { close(); input.focus(); } else choose(li.dataset.value);
      });
      input.addEventListener('blur', function () { setTimeout(close, 100); });
    })();

    // "Download all": a ZIP (plain link to the server) or every PDF saved into a new folder the
    // user picks (File System Access API — Chrome/Edge, on localhost or https).
    (function () {
      var canPickFolder = typeof window.showDirectoryPicker === 'function';
      document.addEventListener('click', function (e) {
        document.querySelectorAll('details.dl-all[open]').forEach(function (d) {
          if (!d.contains(e.target)) d.removeAttribute('open');
        });
      });
      document.querySelectorAll('details.dl-all').forEach(function (box) {
        var scope = box.closest('[data-dl-scope]');
        var msg = scope.querySelector('.dl-msg');
        var btn = box.querySelector('.dl-folder');
        box.querySelector('a[download]').addEventListener('click', function () { box.removeAttribute('open'); });
        if (!canPickFolder) {
          btn.disabled = true;
          btn.classList.add('opacity-50', 'cursor-not-allowed');
          btn.title = 'Your browser can\'t save into a folder (works in Chrome or Edge). Use the ZIP file instead.';
        }
        function say(text, ok) {
          msg.textContent = text;
          msg.className = 'dl-msg text-xs mb-2 ' + (ok ? 'text-emerald-300' : 'text-amber-300/90');
        }
        btn.addEventListener('click', async function () {
          box.removeAttribute('open');
          if (!canPickFolder) return;
          var links = Array.prototype.slice.call(scope.querySelectorAll('tbody a[download]'));
          var parent;
          try {
            parent = await window.showDirectoryPicker({ id: 'webable-download-all', mode: 'readwrite' });
          } catch (err) {
            return; // picker cancelled
          }
          var folder = (box.getAttribute('data-folder') || '').replace(/[<>:"\/\\|?*\x00-\x1f]/g, '_').trim() || 'documents';
          var saved = 0, kept = 0;
          try {
            var dir = await parent.getDirectoryHandle(folder, { create: true });
            for (var i = 0; i < links.length; i++) {
              var name = links[i].getAttribute('download');
              try { await dir.getFileHandle(name); kept++; continue; } catch (e) { /* not there yet */ }
              say('Saving ' + (i + 1) + ' of ' + links.length + '…', true);
              var res = await fetch(links[i].href, { credentials: 'same-origin' });
              if (!res.ok) throw new Error('Could not download ' + name + ' (' + res.status + ')');
              var fh = await dir.getFileHandle(name, { create: true });
              var w = await fh.createWritable();
              await w.write(await res.blob());
              await w.close();
              saved++;
            }
            say('Saved ' + saved + ' file' + (saved === 1 ? '' : 's') + ' to ' + parent.name + '/' + folder +
                (kept ? ' (' + kept + ' already there, left as they were)' : '') + '.', true);
          } catch (err) {
            say((err && err.message) || 'Could not save the files.', false);
          }
        });
      });
    })();

    // Other documents: click a category name to fold/unfold it; drag ⠿ or ↑ ↓ to reorder. Both saved on the server.
    (function () {
      var list = document.getElementById('docCatList');
      if (!list) return;
      function setCollapsed(card, on) {
        card.setAttribute('data-collapsed', on ? '1' : '0');
        card.querySelector('.doc-cat-body').classList.toggle('hidden', on);
        card.querySelector('.doc-cat-head').classList.toggle('mb-3', !on);
        card.querySelector('.doc-cat-chevron').classList.toggle('rotate-90', !on);
        card.querySelector('.doc-cat-toggle').setAttribute('aria-expanded', on ? 'false' : 'true');
      }
      list.querySelectorAll('.doc-cat-card').forEach(function (card) {
        var t = card.querySelector('.doc-cat-toggle');
        function toggle(e) {
          if (e.target.closest('input, button, select, a')) return;  // e.g. the rename box
          var on = card.getAttribute('data-collapsed') !== '1';
          setCollapsed(card, on);
          fetch('/instances/' + INSTANCE_ID + '/document-categories/' + card.getAttribute('data-doc-cat') + '/collapse', {
            method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ collapsed: on })
          });
        }
        t.addEventListener('click', toggle);
        t.addEventListener('keydown', function (e) { if ((e.key === 'Enter' || e.key === ' ') && e.target === t) { e.preventDefault(); toggle(e); } });
      });
      function cards() { return Array.prototype.slice.call(list.querySelectorAll(':scope > .doc-cat-card')); }
      function saveOrder() {
        fetch('/instances/' + INSTANCE_ID + '/document-categories/order', {
          method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ids: cards().map(function (c) { return Number(c.getAttribute('data-doc-cat')); }) })
        });
        if (typeof DOC_CATS !== 'undefined') {
          var order = cards().map(function (c) { return Number(c.getAttribute('data-doc-cat')); });
          DOC_CATS.sort(function (a, b) { return order.indexOf(a.id) - order.indexOf(b.id); });
        }
      }
      list.querySelectorAll('.doc-cat-move').forEach(function (b) {
        b.addEventListener('click', function () {
          var card = b.closest('.doc-cat-card');
          var all = cards(), i = all.indexOf(card), j = i + Number(b.getAttribute('data-dir'));
          if (j < 0 || j >= all.length) return;
          if (j < i) list.insertBefore(card, all[j]); else list.insertBefore(card, all[j].nextSibling);
          card.scrollIntoView({ block: 'nearest' });
          saveOrder();
        });
      });
      var dragging = null;
      list.querySelectorAll('.doc-cat-drag').forEach(function (h) {
        h.addEventListener('dragstart', function (e) {
          dragging = h.closest('.doc-cat-card');
          e.dataTransfer.effectAllowed = 'move';
          try { e.dataTransfer.setDragImage(dragging, 20, 20); } catch (err) { /* ignore */ }
          e.dataTransfer.setData('text/plain', dragging.getAttribute('data-doc-cat'));
          setTimeout(function () { dragging && dragging.classList.add('opacity-40'); }, 0);
        });
        h.addEventListener('dragend', function () {
          if (dragging) dragging.classList.remove('opacity-40');
          dragging = null;
          saveOrder();
        });
      });
      list.addEventListener('dragover', function (e) {
        if (!dragging) return;
        e.preventDefault();
        var over = e.target.closest('.doc-cat-card');
        if (!over || over === dragging) return;
        var r = over.getBoundingClientRect();
        list.insertBefore(dragging, e.clientY < r.top + r.height / 2 ? over : over.nextSibling);
      });
      list.addEventListener('drop', function (e) { if (dragging) e.preventDefault(); });
    })();
    // Statement action: report (PDF) built with the statement's bank, saved in the category picked in the popup.
    var reportCat = (function () {
      var modal = document.getElementById('reportCatModal');
      var list = document.getElementById('reportCatList');
      var newInput = document.getElementById('reportCatNew');
      var err = document.getElementById('reportCatErr');
      var resolve = null;
      function close(val) { modal.classList.add('hidden'); if (resolve) { var r = resolve; resolve = null; r(val); } }
      function chosen() {
        var r = modal.querySelector('input[name="reportCat"]:checked');
        if (!r) return null;
        if (r.value === '__new__') { var n = newInput.value.trim(); return n ? { new_category: n } : null; }
        return { category_id: Number(r.value) };
      }
      document.getElementById('reportCatCancel').addEventListener('click', function () { close(null); });
      modal.addEventListener('click', function (e) { if (e.target === modal) close(null); });
      document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !modal.classList.contains('hidden')) close(null); });
      newInput.addEventListener('focus', function () { modal.querySelector('input[value="__new__"]').checked = true; });
      document.getElementById('reportCatOk').addEventListener('click', function () {
        var c = chosen();
        if (!c) { err.textContent = 'Pick a category or type a name for a new one.'; return; }
        close(c);
      });
      return function open(defaultId) {
        list.innerHTML = '';
        err.textContent = '';
        newInput.value = '';
        DOC_CATS.forEach(function (c) {
          var lab = document.createElement('label');
          lab.className = 'flex items-center gap-2 text-sm text-slate-200 px-2 py-1 rounded hover:bg-slate-800 cursor-pointer';
          var r = document.createElement('input');
          r.type = 'radio'; r.name = 'reportCat'; r.value = String(c.id); r.className = 'accent-sky-500';
          if (String(c.id) === String(defaultId)) r.checked = true;
          var t = document.createElement('span'); t.textContent = c.name;
          lab.append(r, t);
          list.appendChild(lab);
        });
        if (!DOC_CATS.length) {
          var p = document.createElement('p'); p.className = 'text-xs text-slate-500'; p.textContent = 'No categories yet — name a new one below.';
          list.appendChild(p);
        }
        if (!modal.querySelector('input[name="reportCat"]:checked')) {
          var first = list.querySelector('input'); if (first) first.checked = true;
          else modal.querySelector('input[value="__new__"]').checked = true;
        }
        modal.classList.remove('hidden');
        (modal.querySelector('input[name="reportCat"]:checked') || newInput).focus();
        return new Promise(function (r) { resolve = r; });
      };
    })();
    document.querySelectorAll('.stmt-report').forEach(function (btn) {
      btn.addEventListener('click', async function () {
        var msg = document.getElementById('stmtReportMsg');
        var choice = await reportCat(btn.getAttribute('data-default-cat'));
        if (!choice) return;
        var prevText = btn.textContent;
        msg.className = 'hidden text-xs mt-2';
        btn.disabled = true;
        btn.textContent = 'Creating…';
        try {
          var res = await fetch('/instances/' + INSTANCE_ID + '/bank-statements/' + btn.getAttribute('data-id') + '/report', {
            method: 'POST', credentials: 'same-origin',
            headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(choice)
          });
          if (!res.ok) {
            var detail = 'Report failed (' + res.status + ')';
            try { var j = await res.json(); if (j.detail) detail = String(j.detail); } catch (e2) { /* ignore */ }
            throw new Error(detail);
          }
          var data = await res.json();
          msg.textContent = (data.created ? 'Saved ' : 'Already saved: ') + data.filename + ' → Other documents / ' + data.category + '.';
          msg.className = 'text-xs mt-2 text-emerald-300';
          if (data.created || choice.new_category) setTimeout(function () { location.reload(); }, 2000);
        } catch (err) {
          msg.textContent = err.message || 'Could not create the report.';
          msg.className = 'text-xs mt-2 text-amber-300/90';
        } finally {
          btn.textContent = prevText;
          btn.disabled = false;
        }
      });
    });
    (function () {
      var b = document.getElementById('revLinkBtn');
      if (!b) return;
      b.addEventListener('click', async function () {
        var m = document.getElementById('revLinkMsg');
        b.disabled = true;
        try {
          var res = await fetch('/instances/' + INSTANCE_ID + '/api/net-worth/link', {
            method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ bank: 'REV' })
          });
          var d = await res.json().catch(function () { return {}; });
          if (!res.ok) throw new Error(d.detail || 'Could not link.');
          m.textContent = 'Ligado. O net worth passa a seguir sempre o último extrato Revolut.';
          m.className = 'text-[11px] mt-1 text-emerald-300';
          setTimeout(function () { location.reload(); }, 1500);
        } catch (e) {
          m.textContent = e.message; m.className = 'text-[11px] mt-1 text-rose-300'; b.disabled = false;
        }
      });
    })();
    document.querySelectorAll('.stmt-del').forEach(function (btn) {
      btn.addEventListener('click', async function () {
        var id = btn.getAttribute('data-id');
        if (!confirm('Delete this statement?')) return;
        var res = await fetch('/instances/' + INSTANCE_ID + '/bank-statements/' + id, { method: 'DELETE', credentials: 'same-origin' });
        if (res.ok) location.reload();
      });
    });

    // Inline rename: only the file/category name changes, never the PDF itself.
    document.querySelectorAll('.rename-btn').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var holder = btn.closest('tr') || btn.closest('[data-doc-cat]');
        var cell = holder && holder.querySelector('.rename-cell');
        if (!cell || cell.querySelector('input')) return;
        var field = btn.getAttribute('data-field');
        var original = cell.textContent.trim();
        var isFile = field === 'filename';
        var startVal = isFile ? original.replace(/\.pdf$/i, '') : original;
        cell.classList.remove('truncate');
        cell.innerHTML = '';
        var wrap = document.createElement('div');
        wrap.className = 'flex flex-wrap items-center gap-1';
        var input = document.createElement('input');
        input.value = startVal;
        input.maxLength = isFile ? 176 : 80;
        input.className = 'rounded bg-slate-800 border border-slate-600 px-2 py-1 text-xs w-48';
        var suffix = document.createElement('span');
        suffix.className = 'text-xs text-slate-500';
        suffix.textContent = isFile ? '.pdf' : '';
        var origCat = btn.getAttribute('data-cat');
        var catSel = null;
        if (origCat && DOC_CATS.length > 1) {
          catSel = document.createElement('select');
          catSel.title = 'Category';
          catSel.className = 'rounded bg-slate-800 border border-slate-600 px-1 py-1 text-xs text-slate-200 max-w-[10rem]';
          DOC_CATS.forEach(function (c) {
            var o = document.createElement('option');
            o.value = String(c.id); o.textContent = c.name;
            if (String(c.id) === origCat) o.selected = true;
            catSel.appendChild(o);
          });
        }
        var save = document.createElement('button');
        save.type = 'button';
        save.textContent = 'Save';
        save.className = 'text-emerald-400 hover:text-emerald-300 text-xs font-medium';
        var cancel = document.createElement('button');
        cancel.type = 'button';
        cancel.textContent = 'Cancel';
        cancel.className = 'text-slate-400 hover:text-slate-300 text-xs';
        var err = document.createElement('span');
        err.className = 'text-xs text-rose-300 w-full';
        wrap.append(input, suffix);
        if (catSel) {
          var inLab = document.createElement('span');
          inLab.className = 'text-xs text-slate-500';
          inLab.textContent = 'in';
          wrap.append(inLab, catSel);
        }
        wrap.append(save, cancel, err);
        cell.appendChild(wrap);
        input.focus();
        input.select();
        function restore(text) {
          cell.textContent = text;
          cell.title = text;
          if (cell.tagName === 'TD') cell.classList.add('truncate');
        }
        async function submit() {
          var val = input.value.trim();
          if (!val) { err.textContent = 'Name cannot be empty.'; return; }
          save.disabled = true;
          err.textContent = '';
          try {
            var payload = {};
            payload[field] = val;
            var moved = catSel && catSel.value !== origCat;
            if (moved) payload.category_id = Number(catSel.value);
            var res = await fetch(btn.getAttribute('data-url'), {
              method: 'PATCH',
              credentials: 'same-origin',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify(payload)
            });
            var data = await res.json().catch(function () { return {}; });
            if (!res.ok) throw new Error(data.detail || 'Could not rename.');
            if (moved || !isFile) location.reload();
            else restore(data.filename || val);
          } catch (e) {
            err.textContent = e.message || 'Could not rename.';
            save.disabled = false;
          }
        }
        save.addEventListener('click', submit);
        cancel.addEventListener('click', function () { restore(original); });
        input.addEventListener('keydown', function (ev) {
          if (ev.key === 'Enter') { ev.preventDefault(); submit(); }
          else if (ev.key === 'Escape') { restore(original); }
        });
      });
    });

    document.getElementById('docCatForm').addEventListener('submit', async function (e) {
      e.preventDefault();
      var msg = document.getElementById('docCatMsg');
      var btn = document.getElementById('docCatBtn');
      msg.textContent = '';
      btn.disabled = true;
      try {
        var res = await fetch('/instances/' + INSTANCE_ID + '/document-categories', {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name: e.target.elements.name.value })
        });
        var data = await res.json().catch(function () { return {}; });
        if (!res.ok) throw new Error(data.detail || 'Could not create category.');
        location.reload();
      } catch (err) {
        msg.textContent = err.message || 'Could not create category.';
        btn.disabled = false;
      }
    });
    document.querySelectorAll('.doc-cat-del').forEach(function (btn) {
      btn.addEventListener('click', async function () {
        var n = Number(btn.getAttribute('data-count')) || 0;
        var q = 'Delete the category "' + btn.getAttribute('data-name') + '"' + (n ? ' and its ' + n + ' file(s)?' : '?');
        if (!confirm(q)) return;
        var res = await fetch('/instances/' + INSTANCE_ID + '/document-categories/' + btn.getAttribute('data-id'), { method: 'DELETE', credentials: 'same-origin' });
        if (res.ok) location.reload();
      });
    });
    document.querySelectorAll('.doc-upload-form').forEach(function (form) {
      form.addEventListener('submit', async function (e) {
        e.preventDefault();
        var msg = form.querySelector('.doc-upload-msg');
        var btn = form.querySelector('button[type=submit]');
        msg.textContent = '';
        msg.className = 'doc-upload-msg text-xs text-amber-300/90 max-w-xs';
        btn.disabled = true;
        try {
          var res = await fetch('/instances/' + INSTANCE_ID + '/document-categories/' + form.getAttribute('data-cat') + '/upload', { method: 'POST', body: new FormData(form), credentials: 'same-origin' });
          var data = await res.json().catch(function () { return {}; });
          if (!res.ok) throw new Error(data.detail || 'Upload failed');
          msg.textContent = 'Saved ' + data.filename + '.';
          msg.className = 'doc-upload-msg text-xs text-emerald-300 max-w-xs';
          form.reset();
          setTimeout(function () { location.reload(); }, 600);
        } catch (err) {
          msg.textContent = err.message || 'Upload failed';
        } finally {
          btn.disabled = false;
        }
      });
    });
    document.querySelectorAll('.doc-del').forEach(function (btn) {
      btn.addEventListener('click', async function () {
        if (!confirm('Delete this file?')) return;
        var res = await fetch('/instances/' + INSTANCE_ID + '/documents/' + btn.getAttribute('data-id'), { method: 'DELETE', credentials: 'same-origin' });
        if (res.ok) location.reload();
      });
    });

    document.addEventListener('webable:currency', function () {
      if (lastReportData) render(lastReportData);
    });

    initSpan();
    paintRange(dateToISO(span.min), dateToISO(span.max));
    markPreset(activePreset);
    load(activePreset, null, null);
  
