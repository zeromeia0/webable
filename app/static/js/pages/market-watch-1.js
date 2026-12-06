/* Page script for templates/market_watch.html (moved out of the template). */
    (function () {
      var COLORS = { VWCE: '#38bdf8', BTC: '#f97316', ETH: '#a78bfa' };
      var SHORT = { VWCE: 'VWCE', BTC: 'Bitcoin', ETH: 'Ethereum' };
      var RANGE_TEXT = { '24h': 'past 24 hours', '7d': 'past 7 days', '1m': 'past month', '6m': 'past 6 months', ytd: 'year to date', '1y': 'past year', '5y': 'past 5 years', max: 'all time' };
      var state = { symbol: 'VWCE', range: '1y', compare: false };
      var spot = {};
      var bundles = {};
      var chart = null;
      var loadToken = 0;
      try { var saved = JSON.parse(localStorage.getItem('webable_mw') || '{}'); Object.assign(state, saved, { compare: !!saved.compare }); } catch (e) { /* ignore */ }

      function fmt(n) {
        if (n == null || isNaN(n)) return '—';
        if (window.WebableCurrency && window.WebableCurrency.format) return window.WebableCurrency.format(Number(n));
        return '€ ' + Number(n).toFixed(2);
      }
      function pct(n, digits) {
        if (n == null || isNaN(n)) return '—';
        return (n >= 0 ? '+' : '') + Number(n).toFixed(digits == null ? 2 : digits) + '%';
      }
      function tone(n) { return n == null ? 'text-slate-400' : n >= 0 ? 'text-emerald-400' : 'text-rose-400'; }
      function save() { try { localStorage.setItem('webable_mw', JSON.stringify(state)); } catch (e) { /* ignore */ } }
      function ago(iso) {
        if (!iso) return '';
        var s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
        if (s < 90) return 'just now';
        if (s < 3600) return Math.round(s / 60) + ' min ago';
        if (s < 86400) return Math.round(s / 3600) + ' h ago';
        return Math.round(s / 86400) + ' d ago';
      }
      function axisLabel(iso) {
        var d = new Date(iso);
        if (state.range === '24h') return d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
        if (state.range === '7d') return d.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric' });
        if (state.range === '5y' || state.range === 'max') return d.toLocaleDateString(undefined, { month: 'short', year: 'numeric' });
        return d.toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
      }
      function tooltipDate(iso) {
        var d = new Date(iso);
        var opts = { day: 'numeric', month: 'short', year: 'numeric' };
        if (state.range === '24h' || state.range === '7d') { opts.hour = '2-digit'; opts.minute = '2-digit'; }
        return d.toLocaleString(undefined, opts);
      }

      // ---- spot cards ---------------------------------------------------------------
      function renderCards() {
        var wrap = document.getElementById('mwCards');
        wrap.innerHTML = '';
        ['VWCE', 'BTC', 'ETH'].forEach(function (sym) {
          var it = spot[sym] || { symbol: sym, label: SHORT[sym] };
          var on = sym === state.symbol && !state.compare;
          var b = document.createElement('button');
          b.type = 'button';
          b.setAttribute('role', 'tab');
          b.setAttribute('aria-selected', on ? 'true' : 'false');
          b.className = 'text-left rounded-2xl border p-4 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400 ' +
            (on ? 'border-indigo-500/70 bg-indigo-500/10' : 'border-slate-800 bg-slate-900/80 hover:border-slate-600');
          var ser = ((bundles[state.range] || {}).series || {})[sym];
          var rp = ser ? rangePerf(ser.points) : null;
          b.innerHTML =
            '<div class="flex items-center justify-between gap-2"><p class="text-xs text-slate-400 truncate">' + (it.label || sym) + '</p>' +
            '<span class="h-2 w-2 rounded-full shrink-0" style="background:' + COLORS[sym] + '"></span></div>' +
            '<p class="text-2xl font-bold tabular-nums mt-1">' + fmt(it.price_eur) + '</p>' +
            '<p class="text-xs mt-1"><span class="' + tone(it.change_pct) + ' font-semibold">' + pct(it.change_pct) + '</span> <span class="text-slate-500">' +
            (it.change_basis === 'prior close' ? 'today' : '24h') + '</span>' +
            (rp ? ' · <span class="' + tone(rp.pct) + '">' + pct(rp.pct, 1) + '</span> <span class="text-slate-500">' + state.range.toUpperCase() + '</span>' : '') + '</p>' +
            (it.fetch_error && it.price_eur == null ? '<p class="text-[11px] text-amber-400/90 mt-1">Unavailable right now</p>' : '');
          b.addEventListener('click', function () {
            state.symbol = sym;
            state.compare = false;
            document.getElementById('mwCompare').checked = false;
            save();
            renderAll();
          });
          wrap.appendChild(b);
        });
      }

      function applySpot(data) {
        (data.items || []).forEach(function (it) { spot[it.symbol] = it; });
        var newest = (data.items || []).map(function (i) { return i.fetched_at; }).filter(Boolean).sort().pop();
        document.getElementById('mwUpdated').textContent = newest ? 'Prices updated ' + ago(newest) : '';
        var errs = (data.items || []).filter(function (i) { return i.price_eur == null; });
        var e = document.getElementById('mwSpotError');
        e.classList.toggle('hidden', !errs.length);
        e.textContent = errs.length ? 'Couldn’t load ' + errs.map(function (i) { return SHORT[i.symbol]; }).join(', ') + ' — showing the last saved data where available.' : '';
      }

      function loadSpot() {
        return fetch('/api/market', { credentials: 'same-origin' })
          .then(function (r) { return r.ok ? r.json() : Promise.reject(); })
          .then(function (d) { applySpot(d); renderAll(); })
          .catch(function () { /* keep last */ });
      }

      // ---- history -------------------------------------------------------------------
      function rangePerf(points) {
        if (!points || points.length < 2) return null;
        var first = points[0].v, last = points[points.length - 1].v;
        var hi = -Infinity, lo = Infinity;
        points.forEach(function (p) { if (p.v > hi) hi = p.v; if (p.v < lo) lo = p.v; });
        return { first: first, last: last, abs: last - first, pct: first ? (last - first) / first * 100 : null, hi: hi, lo: lo };
      }

      function loadRange(range) {
        if (bundles[range]) return Promise.resolve(bundles[range]);
        var token = ++loadToken;
        document.getElementById('mwChartLoading').classList.remove('hidden');
        return fetch('/api/market/history?range=' + encodeURIComponent(range), { credentials: 'same-origin' })
          .then(function (r) { return r.ok ? r.json() : Promise.reject(new Error('history')); })
          .then(function (b) { bundles[range] = b; return b; })
          .finally(function () { if (token === loadToken) document.getElementById('mwChartLoading').classList.add('hidden'); });
      }

      function renderDetail() {
        var it = spot[state.symbol] || {};
        var ser = ((bundles[state.range] || {}).series || {})[state.symbol] || {};
        var rp = rangePerf(ser.points);
        var title = document.getElementById('mwTitle');
        var priceEl = document.getElementById('mwPrice');
        var perf = document.getElementById('mwPerf');
        var note = document.getElementById('mwPerfNote');
        if (state.compare) {
          title.textContent = 'VWCE vs Bitcoin vs Ethereum';
          priceEl.textContent = 'Performance';
          var parts = ['VWCE', 'BTC', 'ETH'].map(function (s) {
            var r = rangePerf((((bundles[state.range] || {}).series || {})[s] || {}).points);
            return '<span style="color:' + COLORS[s] + '">' + SHORT[s] + '</span> <span class="' + tone(r && r.pct) + '">' + pct(r && r.pct, 1) + '</span>';
          });
          perf.innerHTML = parts.join(' <span class="text-slate-600">·</span> ');
          perf.className = 'text-base font-semibold tabular-nums';
          note.textContent = 'Change over the ' + RANGE_TEXT[state.range] + ', each starting at 0%.';
        } else {
          title.textContent = (it.name || it.label || SHORT[state.symbol]) + (it.exchange ? ' · ' + it.exchange : '');
          priceEl.textContent = fmt(it.price_eur != null ? it.price_eur : rp && rp.last);
          if (rp) {
            perf.textContent = (rp.abs >= 0 ? '+' : '−') + fmt(Math.abs(rp.abs)) + '  (' + pct(rp.pct) + ')';
            perf.className = 'text-base font-semibold tabular-nums ' + tone(rp.pct);
            note.textContent = 'Over the ' + RANGE_TEXT[state.range] + (ser.error ? ' · showing saved data (' + ser.error + ')' : '');
          } else {
            perf.textContent = '';
            note.textContent = ser.error ? 'Chart data unavailable: ' + ser.error : '';
          }
        }
        document.getElementById('mwHigh').textContent = rp && !state.compare ? fmt(rp.hi) : '—';
        document.getElementById('mwLow').textContent = rp && !state.compare ? fmt(rp.lo) : '—';
        var isEtf = state.symbol === 'VWCE' && !state.compare;
        document.getElementById('mwExtraLabel1').textContent = isEtf ? 'Today’s range' : '24h change';
        document.getElementById('mwExtra1').innerHTML = state.compare ? '—' : isEtf
          ? (it.day_low_eur ? fmt(it.day_low_eur) + ' – ' + fmt(it.day_high_eur) : '—')
          : '<span class="' + tone(it.change_pct) + '">' + pct(it.change_pct) + '</span>';
        var lo52 = it.low_52w_eur, hi52 = it.high_52w_eur;
        var dot = document.getElementById('mw52Dot');
        if (isEtf && lo52 && hi52 && it.price_eur) {
          document.getElementById('mw52Lo').textContent = fmt(lo52);
          document.getElementById('mw52Hi').textContent = fmt(hi52);
          dot.classList.remove('hidden');
          dot.style.left = Math.max(0, Math.min(100, (it.price_eur - lo52) / (hi52 - lo52) * 100)) + '%';
        } else {
          document.getElementById('mw52Lo').textContent = '—';
          document.getElementById('mw52Hi').textContent = '—';
          dot.classList.add('hidden');
        }
      }

      function renderChart() {
        var bundle = bundles[state.range];
        var err = document.getElementById('mwChartError');
        if (!bundle) return;
        var base = window.WebableCharts.darkChartOptions();
        var syms = state.compare ? ['VWCE', 'BTC', 'ETH'] : [state.symbol];
        var ref = ((bundle.series || {})[syms[0]] || {}).points || [];
        // Compare mode: align every series to the longest timeline by nearest earlier point.
        if (state.compare) {
          syms.forEach(function (s) { var p = ((bundle.series || {})[s] || {}).points || []; if (p.length > ref.length) ref = p; });
        }
        var labels = ref.map(function (p) { return p.t; });
        var datasets = syms.map(function (s) {
          var pts = ((bundle.series || {})[s] || {}).points || [];
          var data;
          if (state.compare) {
            var j = 0, first = null;
            data = labels.map(function (t) {
              while (j + 1 < pts.length && pts[j + 1].t <= t) j++;
              if (!pts.length || pts[0].t > t) return null;
              if (first == null) first = pts[j].v;
              return Math.round((pts[j].v / first - 1) * 10000) / 100;
            });
          } else {
            data = pts.map(function (p) { return p.v; });
          }
          var rp = rangePerf(pts);
          var col = state.compare ? COLORS[s] : (rp && rp.pct < 0 ? '#f87171' : '#34d399');
          return {
            label: SHORT[s], data: data, borderColor: col, borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, tension: 0.15, spanGaps: true,
            fill: !state.compare, backgroundColor: state.compare ? 'transparent' : (rp && rp.pct < 0 ? 'rgba(248,113,113,0.10)' : 'rgba(52,211,153,0.10)')
          };
        });
        var empty = !datasets.some(function (d) { return d.data.length; });
        err.classList.toggle('hidden', !empty);
        err.textContent = empty ? 'No chart data for this range right now — try again in a few minutes.' : '';
        var yTick = state.compare ? function (v) { return v + '%'; } : function (v) { return fmt(v); };
        var cfg = {
          type: 'line',
          data: { labels: labels, datasets: datasets },
          options: Object.assign({}, base, {
            animation: { duration: 250 },
            interaction: { mode: 'index', intersect: false },
            plugins: Object.assign({}, base.plugins, {
              legend: { display: state.compare, labels: { color: '#cbd5e1', boxWidth: 12 } },
              tooltip: Object.assign({}, base.plugins.tooltip, {
                callbacks: {
                  title: function (items) { return tooltipDate(labels[items[0].dataIndex]); },
                  label: function (ctx) {
                    if (ctx.parsed.y == null) return null;
                    return (state.compare ? ctx.dataset.label + ': ' + pct(ctx.parsed.y) : 'Price: ' + fmt(ctx.parsed.y));
                  }
                }
              })
            }),
            scales: {
              x: { ticks: { color: '#94a3b8', maxTicksLimit: 7, maxRotation: 0, autoSkip: true, callback: function (v, i) { return axisLabel(labels[i]); } }, grid: { display: false } },
              y: { position: 'right', ticks: { color: '#94a3b8', callback: yTick }, grid: { color: 'rgba(51,65,85,0.35)' } }
            }
          })
        };
        if (chart) chart.destroy();
        chart = new Chart(document.getElementById('mwChart'), cfg);
      }

      function renderAll() {
        document.querySelectorAll('.mw-range').forEach(function (b) {
          var on = b.getAttribute('data-range') === state.range;
          b.classList.toggle('bg-indigo-600', on);
          b.classList.toggle('border-indigo-500', on);
          b.classList.toggle('text-white', on);
        });
        renderCards();
        renderDetail();
        renderChart();
      }

      function selectRange(range) {
        state.range = range;
        save();
        renderAll();
        loadRange(range).then(renderAll).catch(function () {
          var e = document.getElementById('mwChartError');
          e.textContent = 'Couldn’t load chart history.';
          e.classList.remove('hidden');
        });
      }

      document.querySelectorAll('.mw-range').forEach(function (b) {
        b.addEventListener('click', function () { selectRange(b.getAttribute('data-range')); });
      });
      var cmp = document.getElementById('mwCompare');
      cmp.checked = state.compare;
      cmp.addEventListener('change', function () { state.compare = cmp.checked; save(); renderAll(); });
      document.addEventListener('webable:currency', renderAll);

      try { applySpot(JSON.parse(document.getElementById('mwInitial').textContent || '{}')); } catch (e) { /* ignore */ }
      if (['VWCE', 'BTC', 'ETH'].indexOf(state.symbol) < 0) state.symbol = 'VWCE';
      selectRange(state.range in RANGE_TEXT ? state.range : '1y');
      setInterval(loadSpot, 5 * 60 * 1000);
    })();
  
