/* Page script for templates/net_worth.html (moved out of the template). */
    (function () {
      const INSTANCE_ID = wbData("wb-data-net-worth-1").instance_id;
      const CAN_EDIT = wbData("wb-data-net-worth-1").can_edit;
      let DATA = {};
      try { DATA = JSON.parse(document.getElementById('nwJson').textContent || '{}'); } catch (e) { DATA = {}; }
      let editingId = null;
      let mixChart, histChart;

      function fmt(n) {
        if (window.WebableCurrency && window.WebableCurrency.format) return window.WebableCurrency.format(Number(n) || 0);
        return Number(n || 0).toFixed(2);
      }
      function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
          return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
        });
      }
      function categoryOptions(kind, selected) {
        const cats = ((DATA.categories || {})[kind]) || ['Other'];
        return cats.map(function (c) {
          return '<option value="' + esc(c) + '"' + (c === selected ? ' selected' : '') + '>' + esc(c) + '</option>';
        }).join('');
      }

      async function api(method, url, body) {
        const res = await fetch(url, {
          method: method,
          credentials: 'same-origin',
          headers: body ? { 'Content-Type': 'application/json' } : {},
          body: body ? JSON.stringify(body) : undefined
        });
        const data = await res.json().catch(function () { return {}; });
        if (!res.ok) throw new Error(data.detail || ('Request failed (' + res.status + ')'));
        return data;
      }

      function apply(summary) {
        DATA = summary;
        render();
        if (window.WebableBalances) window.WebableBalances.broadcast(INSTANCE_ID, summary);
      }

      function renderTotals() {
        const t = DATA.totals || {};
        const net = document.getElementById('nwNet');
        net.textContent = fmt(t.net_worth);
        net.className = 'text-3xl font-bold mt-2 tabular-nums ' + ((t.net_worth || 0) < 0 ? 'text-rose-300' : 'text-emerald-300');
        document.getElementById('nwAssets').textContent = fmt(t.assets);
        document.getElementById('nwLiab').textContent = fmt(t.liabilities);
        document.getElementById('nwRatio').textContent = t.debt_to_asset_pct == null ? '—' : (t.debt_to_asset_pct + '%');
      }

      function rowHtml(item) {
        if (editingId === item.id) {
          return '<tr class="border-b border-slate-800/80 bg-slate-800/40" data-id="' + item.id + '">' +
            '<td class="py-2 pr-2"><input data-f="name" maxlength="120" value="' + esc(item.name) + '" class="w-full rounded bg-slate-900 border border-slate-600 px-2 py-1 text-sm" /></td>' +
            '<td class="pr-2"><select data-f="category" class="rounded bg-slate-900 border border-slate-600 px-1 py-1 text-sm">' + categoryOptions(item.kind, item.category) + '</select></td>' +
            '<td class="text-right pr-2"><input data-f="amount" inputmode="decimal" value="' + Number(item.amount).toFixed(2) + '" class="w-28 text-right rounded bg-slate-900 border border-slate-600 px-2 py-1 text-sm tabular-nums" /></td>' +
            '<td class="text-right whitespace-nowrap space-x-2"><button type="button" data-act="save" class="text-emerald-300 hover:text-emerald-200 text-xs font-medium">Save</button>' +
            '<button type="button" data-act="cancel" class="text-slate-400 hover:text-slate-200 text-xs">Cancel</button></td></tr>';
        }
        const actions = CAN_EDIT
          ? '<button type="button" data-act="edit" class="text-indigo-300 hover:text-indigo-200 text-xs font-medium">Edit</button>' +
            '<button type="button" data-act="delete" class="text-rose-400 hover:text-rose-300 text-xs">Delete</button>'
          : '';
        return '<tr class="border-b border-slate-800/80" data-id="' + item.id + '">' +
          '<td class="py-2 pr-2"><div class="text-slate-100">' + esc(item.name) + '</div>' + (item.note ? '<div class="text-[11px] text-slate-500 truncate max-w-[16rem]">' + esc(item.note) + '</div>' : '') + '</td>' +
          '<td class="text-slate-400 pr-2">' + esc(item.category) + '</td>' +
          '<td class="text-right tabular-nums pr-2">' + fmt(item.amount) + '</td>' +
          '<td class="text-right whitespace-nowrap space-x-2">' + actions + '</td></tr>';
      }

      function renderTables() {
        const items = DATA.items || [];
        const t = DATA.totals || {};
        const builtIn =
          '<tr class="border-b border-slate-800/80 text-slate-300"><td class="py-2">Emergency fund</td><td class="text-slate-500">' + ((DATA.links || {}).emergency_fund ? 'Revolut 🔗' : 'Built-in') + '</td><td class="text-right tabular-nums pr-2">' + fmt(t.emergency_fund) + '</td><td class="text-right text-[11px] text-slate-500">' + ((DATA.links || {}).emergency_fund ? 'from statements' : 'edit above') + '</td></tr>' +
          '<tr class="border-b border-slate-800/80 text-slate-300"><td class="py-2">Invested</td><td class="text-slate-500">Built-in</td><td class="text-right tabular-nums pr-2">' + fmt(t.invested) + '</td><td class="text-right text-[11px] text-slate-500">edit above</td></tr>';
        const assets = items.filter(function (i) { return i.kind === 'asset'; });
        const liabs = items.filter(function (i) { return i.kind === 'liability'; });
        document.getElementById('nwAssetRows').innerHTML = builtIn + assets.map(rowHtml).join('') +
          '<tr class="font-semibold"><td class="py-2" colspan="2">Total</td><td class="text-right tabular-nums pr-2 text-emerald-300">' + fmt(t.assets) + '</td><td></td></tr>';
        document.getElementById('nwLiabRows').innerHTML = (liabs.length ? liabs.map(rowHtml).join('') :
          '<tr><td colspan="4" class="py-3 text-slate-500">No liabilities — nice. Add loans or card balances if you have any.</td></tr>') +
          '<tr class="font-semibold"><td class="py-2" colspan="2">Total</td><td class="text-right tabular-nums pr-2 text-rose-300">' + fmt(t.liabilities) + '</td><td></td></tr>';
      }

      function renderCharts() {
        const base = window.WebableCharts.darkChartOptions();
        const t = DATA.totals || {};
        const mix = {};
        if (t.emergency_fund > 0) mix['Emergency fund'] = t.emergency_fund;
        if (t.invested > 0) mix['Invested'] = t.invested;
        (DATA.items || []).forEach(function (i) {
          if (i.kind !== 'asset' || !(i.amount > 0)) return;
          mix[i.category] = (mix[i.category] || 0) + i.amount;
        });
        const labels = Object.keys(mix);
        const mixEmpty = document.getElementById('nwChartMixEmpty');
        if (mixChart) { mixChart.destroy(); mixChart = null; }
        if (labels.length) {
          mixEmpty.classList.add('hidden');
          mixChart = new Chart(document.getElementById('nwChartMix'), {
            type: 'doughnut',
            data: {
              labels: labels,
              datasets: [{ data: labels.map(function (k) { return mix[k]; }), borderColor: '#0f172a', borderWidth: 2,
                backgroundColor: ['#2dd4bf', '#818cf8', '#34d399', '#f59e0b', '#ec4899', '#38bdf8', '#a78bfa', '#f97316', '#94a3b8', '#facc15'] }]
            },
            options: {
              responsive: true,
              maintainAspectRatio: false,
              plugins: {
                legend: { position: 'right', labels: { color: '#cbd5e1', boxWidth: 12, padding: 10 } },
                tooltip: Object.assign({}, base.plugins.tooltip, {
                  callbacks: {
                    label: function (ctx) {
                      const total = labels.reduce(function (s, k) { return s + mix[k]; }, 0) || 1;
                      return ctx.label + ': ' + fmt(ctx.parsed) + ' (' + (ctx.parsed / total * 100).toFixed(1) + '%)';
                    }
                  }
                })
              }
            }
          });
        } else {
          mixEmpty.classList.remove('hidden');
        }

        const hist = DATA.history || [];
        const histEmpty = document.getElementById('nwChartHistEmpty');
        if (histChart) { histChart.destroy(); histChart = null; }
        if (hist.length) {
          histEmpty.classList.add('hidden');
          histChart = new Chart(document.getElementById('nwChartHist'), {
            type: 'line',
            data: {
              labels: hist.map(function (h) { return h.day; }),
              datasets: [
                { label: 'Net worth', data: hist.map(function (h) { return h.net_worth; }), borderColor: '#2dd4bf', backgroundColor: 'rgba(45,212,191,0.15)', fill: true, tension: 0.25, pointRadius: 3 },
                { label: 'Liabilities', data: hist.map(function (h) { return h.liabilities; }), borderColor: '#fb7185', backgroundColor: 'transparent', borderDash: [4, 4], tension: 0.25, pointRadius: 2 }
              ]
            },
            options: Object.assign({}, base, {
              scales: {
                x: Object.assign({}, base.scales.x),
                y: Object.assign({}, base.scales.y, { ticks: Object.assign({}, base.scales.y.ticks, { callback: function (v) { return fmt(v); } }) })
              },
              plugins: Object.assign({}, base.plugins, {
                tooltip: Object.assign({}, base.plugins.tooltip, {
                  callbacks: { label: function (ctx) { return ctx.dataset.label + ': ' + fmt(ctx.parsed.y); } }
                })
              })
            })
          });
        } else {
          histEmpty.classList.remove('hidden');
        }
      }

      function render() {
        renderTotals();
        renderTables();
        renderCharts();
      }

      function onTableClick(e) {
        const btn = e.target.closest('button[data-act]');
        if (!btn) return;
        const tr = btn.closest('tr[data-id]');
        const id = Number(tr.getAttribute('data-id'));
        const item = (DATA.items || []).find(function (i) { return i.id === id; });
        const act = btn.getAttribute('data-act');
        if (act === 'edit') { editingId = id; renderTables(); return; }
        if (act === 'cancel') { editingId = null; renderTables(); return; }
        if (act === 'delete') {
          if (!confirm('Delete "' + (item ? item.name : 'item') + '"?')) return;
          api('DELETE', '/instances/' + INSTANCE_ID + '/api/net-worth/items/' + id).then(apply).catch(function (err) { alert(err.message); });
          return;
        }
        if (act === 'save' && item) {
          const amount = window.WebableBalances ? window.WebableBalances.parseAmount(tr.querySelector('[data-f="amount"]').value) : Number(tr.querySelector('[data-f="amount"]').value);
          if (amount == null || Number.isNaN(amount)) { alert('Enter a positive amount.'); return; }
          api('POST', '/instances/' + INSTANCE_ID + '/api/net-worth/items/' + id, {
            kind: item.kind,
            name: tr.querySelector('[data-f="name"]').value,
            category: tr.querySelector('[data-f="category"]').value,
            amount: amount,
            note: item.note
          }).then(function (s) { editingId = null; apply(s); }).catch(function (err) { alert(err.message); });
        }
      }
      document.getElementById('nwAssetRows').addEventListener('click', onTableClick);
      document.getElementById('nwLiabRows').addEventListener('click', onTableClick);

      const addForm = document.getElementById('nwAddForm');
      if (addForm) {
        const kindSel = addForm.elements.kind;
        const catSel = addForm.elements.category;
        const fillCats = function () { catSel.innerHTML = categoryOptions(kindSel.value, null); };
        kindSel.addEventListener('change', fillCats);
        fillCats();
        addForm.addEventListener('submit', async function (e) {
          e.preventDefault();
          const msg = document.getElementById('nwAddMsg');
          const amount = window.WebableBalances ? window.WebableBalances.parseAmount(addForm.elements.amount.value) : Number(addForm.elements.amount.value);
          if (amount == null || Number.isNaN(amount)) {
            msg.className = 'text-xs mt-2 min-h-[1rem] text-rose-300';
            msg.textContent = 'Enter a positive amount.';
            return;
          }
          const btn = addForm.querySelector('button[type="submit"]');
          btn.disabled = true;
          try {
            const s = await api('POST', '/instances/' + INSTANCE_ID + '/api/net-worth/items', {
              kind: kindSel.value,
              name: addForm.elements.name.value,
              category: catSel.value,
              amount: amount,
              note: addForm.elements.note.value
            });
            addForm.elements.name.value = '';
            addForm.elements.amount.value = '';
            addForm.elements.note.value = '';
            msg.className = 'text-xs mt-2 min-h-[1rem] text-emerald-300';
            msg.textContent = 'Added.';
            apply(s);
          } catch (err) {
            msg.className = 'text-xs mt-2 min-h-[1rem] text-rose-300';
            msg.textContent = err.message;
          } finally {
            btn.disabled = false;
          }
        });
      }

      // Balances saved from the card on this page.
      document.addEventListener('webable:balances', function (e) {
        if (!e.detail || e.detail.instanceId !== INSTANCE_ID || e.detail.summary === DATA) return;
        DATA = e.detail.summary;
        render();
      });
      document.addEventListener('webable:currency', render);
      render();
    })();
  
