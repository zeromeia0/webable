/* Page script for templates/taxes.html (moved out of the template). */
    (function () {
      const INSTANCE_ID = wbData("wb-data-taxes-1").instance_id;
      const CAN_EDIT = wbData("wb-data-taxes-1").can_edit;
      let DATA = {};
      try { DATA = JSON.parse(document.getElementById('txJson').textContent || '{}'); } catch (e) { DATA = {}; }
      let editingId = null;
      let tryChecked = null;

      function fmt(n) {
        if (window.WebableCurrency && window.WebableCurrency.format) return window.WebableCurrency.format(Number(n) || 0);
        return Number(n || 0).toFixed(2);
      }
      function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
          return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
        });
      }
      function num(v) {
        const n = Number(String(v == null ? '' : v).trim().replace(/\s/g, '').replace(',', '.'));
        return Number.isFinite(n) ? n : 0;
      }
      function rateText(r) {
        const parts = [];
        if (r.rate_pct) parts.push(r.rate_pct + '%');
        if (r.fixed_monthly) parts.push(fmt(r.fixed_monthly));
        return parts.join(' + ');
      }

      // Same rule as tax_service.tax_on_amount: Σ(rate% × amount + fixed), never more than the amount.
      function taxOn(amount, rules) {
        let total = 0;
        const lines = rules.map(function (r) {
          let amt = amount * r.rate_pct / 100 + r.fixed_monthly;
          amt = Math.min(amt, Math.max(0, amount - total));
          total += amt;
          return { name: r.name, amount: Math.round(amt * 100) / 100 };
        });
        return { total: Math.round(total * 100) / 100, lines: lines };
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

      function renderSummary() {
        const c = DATA.current_month || {};
        const tx = c.taxes || {};
        document.getElementById('txPre').textContent = fmt(c.income_pre_tax);
        document.getElementById('txTax').textContent = fmt(tx.total_tax || 0);
        document.getElementById('txRate').textContent = (tx.effective_rate_pct || 0) + '% effective · ' + (c.month || '');
        document.getElementById('txPost').textContent = fmt(c.income_after_tax);
        const sav = document.getElementById('txSav');
        sav.innerHTML = '<span class="text-slate-300">' + fmt(c.savings_pre_tax) + '</span> <span class="text-slate-600">→</span> <span class="' + ((c.savings_after_tax || 0) < 0 ? 'text-rose-300' : 'text-emerald-300') + '">' + fmt(c.savings_after_tax) + '</span>';
      }

      function thisMonth(rule) {
        if (!rule.active) return '<span class="text-slate-500 text-xs">off</span>';
        const lines = ((DATA.current_month || {}).taxes || {}).lines || [];
        const hit = lines.find(function (l) { return l.name === rule.name; });
        return fmt(hit ? hit.amount : 0);
      }

      function appliedTo(rule) {
        const tags = (rule.incomes || []).map(function (i) {
          return '<span class="inline-block rounded bg-slate-800 border border-slate-700 px-1.5 py-0.5 text-[11px] text-slate-200 mr-1 mb-1">' + esc(i.name) + (i.kind === 'oneoff' ? ' <span class="text-slate-500">one-time</span>' : '') + '</span>';
        });
        if (rule.on_investments) tags.push('<span class="inline-block rounded bg-amber-500/10 border border-amber-500/30 px-1.5 py-0.5 text-[11px] text-amber-200 mr-1 mb-1">investment gains</span>');
        return tags.join('') || '<span class="text-xs text-slate-500">Not assigned — tick it on an income</span>';
      }

      function rowHtml(r) {
        if (editingId === r.id) {
          return '<tr class="border-b border-slate-800/80 bg-slate-800/40 align-top" data-id="' + r.id + '">' +
            '<td class="py-2 pr-2"><input data-f="name" maxlength="120" value="' + esc(r.name) + '" class="w-full rounded bg-slate-900 border border-slate-600 px-2 py-1 text-sm" /></td>' +
            '<td class="text-right pr-2 py-2"><input data-f="rate_pct" inputmode="decimal" value="' + r.rate_pct + '" class="w-20 text-right rounded bg-slate-900 border border-slate-600 px-2 py-1 text-sm" /></td>' +
            '<td class="text-right pr-2 py-2"><input data-f="fixed_monthly" inputmode="decimal" value="' + r.fixed_monthly + '" class="w-24 text-right rounded bg-slate-900 border border-slate-600 px-2 py-1 text-sm" /></td>' +
            '<td class="pl-4 py-2"><label class="inline-flex items-center gap-1.5 text-xs text-slate-300"><input data-f="on_investments" type="checkbox"' + (r.on_investments ? ' checked' : '') + ' class="accent-amber-500" /> also investment gains</label></td>' +
            '<td></td>' +
            '<td class="text-right whitespace-nowrap space-x-2 py-2"><button type="button" data-act="save" class="text-emerald-300 hover:text-emerald-200 text-xs font-medium">Save</button>' +
            '<button type="button" data-act="cancel" class="text-slate-400 hover:text-slate-200 text-xs">Cancel</button></td></tr>';
        }
        const actions = CAN_EDIT
          ? '<button type="button" data-act="toggle" class="text-slate-300 hover:text-white text-xs">' + (r.active ? 'Turn off' : 'Turn on') + '</button>' +
            '<button type="button" data-act="edit" class="text-indigo-300 hover:text-indigo-200 text-xs font-medium">Edit</button>' +
            '<button type="button" data-act="delete" class="text-rose-400 hover:text-rose-300 text-xs">Delete</button>'
          : '';
        return '<tr class="border-b border-slate-800/80 align-top' + (r.active ? '' : ' opacity-50') + '" data-id="' + r.id + '">' +
          '<td class="py-2 pr-2 text-slate-100">' + esc(r.name) + '</td>' +
          '<td class="text-right tabular-nums pr-2 py-2">' + (r.rate_pct ? r.rate_pct + '%' : '—') + '</td>' +
          '<td class="text-right tabular-nums pr-2 py-2">' + (r.fixed_monthly ? fmt(r.fixed_monthly) : '—') + '</td>' +
          '<td class="pl-4 py-2">' + appliedTo(r) + '</td>' +
          '<td class="text-right tabular-nums pr-2 py-2 text-rose-300">' + thisMonth(r) + '</td>' +
          '<td class="text-right whitespace-nowrap space-x-2 py-2">' + actions + '</td></tr>';
      }

      function renderRows() {
        const rules = DATA.rules || [];
        document.getElementById('txRows').innerHTML = rules.length
          ? rules.map(rowHtml).join('')
          : '<tr><td colspan="6" class="py-4 text-slate-500">No taxes yet. Until you create and assign one, incomes are treated as already after tax.</td></tr>';
      }

      function renderAddIncomes() {
        const box = document.querySelector('#txAddIncomes [data-income-list]');
        if (!box) return;
        const incomes = DATA.incomes || [];
        box.innerHTML = incomes.length ? incomes.map(function (i) {
          return '<label class="inline-flex items-center gap-1.5 text-xs text-slate-200 cursor-pointer"><input type="checkbox" name="income_ids" value="' + i.id + '" class="accent-indigo-500" /> ' +
            esc(i.name) + ' <span class="text-slate-500">' + fmt(i.amount) + '</span></label>';
        }).join('') : '<span class="text-xs text-slate-500">No recurring incomes yet.</span>';
      }

      function renderTry() {
        const box = document.getElementById('txTryTaxes');
        const rules = (DATA.rules || []).filter(function (r) { return r.active; });
        if (tryChecked === null) tryChecked = rules.map(function (r) { return r.id; });
        box.innerHTML = rules.length ? rules.map(function (r) {
          return '<label class="inline-flex items-center gap-1.5 text-xs text-slate-200 cursor-pointer"><input type="checkbox" data-try value="' + r.id + '"' +
            (tryChecked.indexOf(r.id) >= 0 ? ' checked' : '') + ' class="accent-rose-500" /> ' + esc(r.name) + ' <span class="text-slate-500">' + rateText(r) + '</span></label>';
        }).join('') : '<span class="text-xs text-slate-500">Create a tax first.</span>';
        computeTry();
      }

      function computeTry() {
        const amount = Math.max(0, num(document.getElementById('txTryAmount').value));
        const rules = (DATA.rules || []).filter(function (r) { return r.active && tryChecked.indexOf(r.id) >= 0; });
        const r = taxOn(amount, rules);
        document.getElementById('txTryPre').textContent = fmt(amount);
        document.getElementById('txTryTax').textContent = fmt(r.total);
        document.getElementById('txTryPost').textContent = fmt(amount - r.total);
        document.getElementById('txTryLines').innerHTML = r.lines.map(function (l) {
          return '<li>' + esc(l.name) + ': ' + fmt(l.amount) + '</li>';
        }).join('') || '<li>No taxes ticked.</li>';
      }

      // ---- Portugal salary calculator (maths lives in app/services/pt_tax.py) ----
      const PT_KEY = 'webable:pt-calc:' + INSTANCE_ID;
      const ptForm = document.getElementById('ptForm');
      let ptExtrasChecked = [];
      let ptTimer = null;
      let ptSeq = 0;

      (function restorePt() {
        let saved = null;
        try { saved = JSON.parse(localStorage.getItem(PT_KEY) || 'null'); } catch (e) { saved = null; }
        if (!saved) return;
        ['gross_annual', 'age', 'irs_jovem_year', 'year', 'category', 'payments_per_year', 'collection_deductions'].forEach(function (k) {
          if (saved[k] != null && ptForm.elements[k]) ptForm.elements[k].value = saved[k];
        });
        ptForm.elements.ss_exempt.checked = !!saved.ss_exempt;
        ptExtrasChecked = saved.extra_ids || [];
      })();

      function ptBody() {
        const f = ptForm.elements;
        const rules = (DATA.rules || []).filter(function (r) { return r.active && ptExtrasChecked.indexOf(r.id) >= 0; });
        return {
          gross_annual: f.gross_annual.value,
          age: f.age.value,
          irs_jovem_year: f.irs_jovem_year.value,
          year: f.year.value,
          category: f.category.value,
          payments_per_year: f.payments_per_year.value,
          collection_deductions: f.collection_deductions.value,
          ss_exempt: f.ss_exempt.checked,
          extra_taxes: rules.map(function (r) { return { name: r.name, rate_pct: r.rate_pct, fixed_monthly: r.fixed_monthly }; })
        };
      }

      function renderPtExtras() {
        const rules = (DATA.rules || []).filter(function (r) { return r.active; });
        document.getElementById('ptExtras').innerHTML = rules.length ? rules.map(function (r) {
          return '<label class="inline-flex items-center gap-1.5 text-xs text-slate-200 cursor-pointer"><input type="checkbox" data-pt-extra value="' + r.id + '"' +
            (ptExtrasChecked.indexOf(r.id) >= 0 ? ' checked' : '') + ' class="accent-rose-500" /> ' + esc(r.name) + ' <span class="text-slate-500">' + rateText(r) + '</span></label>';
        }).join('') : '<span class="text-xs text-slate-500">None yet — create one below if you pay something else.</span>';
      }

      function ptRow(label, value, cls) {
        return '<tr class="border-b border-slate-800/60"><td class="py-1.5 pr-2 text-slate-400">' + label + '</td><td class="py-1.5 text-right tabular-nums ' + (cls || '') + '">' + value + '</td></tr>';
      }

      function renderPt(r) {
        document.getElementById('ptNet').textContent = fmt(r.net_annual);
        document.getElementById('ptNetMonth').textContent = fmt(r.net_monthly);
        document.getElementById('ptNetMonthNote').textContent = r.payments_per_year === 14
          ? '× 14 payments · ' + fmt(r.net_monthly_12) + ' if spread over 12 months'
          : '× 12 payments';
        document.getElementById('ptTax').textContent = fmt(r.total_tax);
        document.getElementById('ptRate').textContent = r.effective_rate_pct + '% of gross' + (r.marginal_irs_rate_pct ? ' · IRS bracket ' + r.marginal_irs_rate_pct + '%' : '');
        document.getElementById('ptGross').textContent = fmt(r.gross_annual);
        document.getElementById('ptGrossMonth').textContent = fmt(r.gross_monthly) + ' × ' + r.payments_per_year;
        document.getElementById('ptLines').innerHTML =
          ptRow('Gross', fmt(r.gross_annual), 'text-sky-200') +
          r.lines.map(function (l) {
            return ptRow(esc(l.name) + ' <span class="text-slate-600 text-xs">' + esc(l.detail) + '</span>', '− ' + fmt(l.amount), 'text-rose-300');
          }).join('') +
          ptRow('<strong class="text-slate-200">After tax</strong>', '<strong>' + fmt(r.net_annual) + '</strong>', 'text-emerald-300');
        const s = r.steps;
        document.getElementById('ptSteps').innerHTML =
          (s.irs_jovem_pct ? ptRow('IRS Jovem: ' + s.irs_jovem_pct + '% exempt (cap ' + fmt(s.irs_jovem_cap) + ')', '− ' + fmt(s.irs_jovem_exempt)) : '') +
          ptRow('Income that pays IRS', fmt(s.taxable_gross)) +
          ptRow(r.category === 'A' ? 'Specific deduction' : 'Simplified regime (25% off)', '− ' + fmt(s.specific_deduction)) +
          ptRow('Taxable income (coletável)', fmt(s.collectable)) +
          ptRow('Average rate' + (s.irs_jovem_exempt ? ' (exempt income counts for the rate)' : ''), s.average_rate_pct.toFixed(2) + '%') +
          ptRow('Tax before deductions', fmt(s.irs_before_deductions)) +
          ptRow('Deductions off the tax', '− ' + fmt(s.collection_deductions)) +
          ptRow('<strong class="text-slate-200">IRS</strong>', '<strong>' + fmt(s.irs) + '</strong>', 'text-rose-300') +
          (s.solidarity ? ptRow('Solidarity surcharge', fmt(s.solidarity), 'text-rose-300') : '');
        document.getElementById('ptNotes').innerHTML = (r.notes || []).map(function (n) { return '<li>' + esc(n) + '</li>'; }).join('');
      }

      function ptCalc() {
        const body = ptBody();
        document.getElementById('ptSsExemptWrap').classList.toggle('hidden', body.category !== 'B');
        const saved = Object.assign({}, body, { extra_ids: ptExtrasChecked });
        delete saved.extra_taxes;
        try { localStorage.setItem(PT_KEY, JSON.stringify(saved)); } catch (e) { /* storage full / disabled */ }
        const seq = ++ptSeq;
        const err = document.getElementById('ptErr');
        api('POST', '/instances/' + INSTANCE_ID + '/api/taxes/pt-calculator', body).then(function (r) {
          if (seq !== ptSeq) return;
          err.textContent = '';
          renderPt(r);
        }).catch(function (e) {
          if (seq !== ptSeq) return;
          err.textContent = e.message;
        });
      }

      function ptSchedule() { clearTimeout(ptTimer); ptTimer = setTimeout(ptCalc, 200); }
      ptForm.addEventListener('input', ptSchedule);
      ptForm.addEventListener('change', function (e) {
        if (e.target.hasAttribute('data-pt-extra')) {
          ptExtrasChecked = Array.prototype.map.call(ptForm.querySelectorAll('[data-pt-extra]:checked'), function (c) { return Number(c.value); });
        }
        ptSchedule();
      });

      function render() {
        renderSummary();
        renderRows();
        renderAddIncomes();
        renderTry();
        renderPtExtras();
        ptSchedule();
      }

      function apply(d) { DATA = d; render(); }

      document.getElementById('txTryTaxes').addEventListener('change', function () {
        tryChecked = Array.prototype.map.call(document.querySelectorAll('[data-try]:checked'), function (c) { return Number(c.value); });
        computeTry();
      });
      document.getElementById('txTryAmount').addEventListener('input', computeTry);

      document.getElementById('txRows').addEventListener('click', function (e) {
        const btn = e.target.closest('button[data-act]');
        if (!btn) return;
        const tr = btn.closest('tr[data-id]');
        const id = Number(tr.getAttribute('data-id'));
        const rule = (DATA.rules || []).find(function (r) { return r.id === id; });
        const act = btn.getAttribute('data-act');
        const url = '/instances/' + INSTANCE_ID + '/api/taxes/' + id;
        if (act === 'edit') { editingId = id; renderRows(); return; }
        if (act === 'cancel') { editingId = null; renderRows(); return; }
        if (act === 'toggle') { api('POST', url, { active: !rule.active }).then(apply).catch(function (err) { alert(err.message); }); return; }
        if (act === 'delete') {
          if (!confirm('Delete the tax "' + rule.name + '"? It will be removed from every income it is assigned to.')) return;
          api('DELETE', url).then(apply).catch(function (err) { alert(err.message); });
          return;
        }
        if (act === 'save') {
          api('POST', url, {
            name: tr.querySelector('[data-f="name"]').value,
            rate_pct: tr.querySelector('[data-f="rate_pct"]').value,
            fixed_monthly: tr.querySelector('[data-f="fixed_monthly"]').value,
            on_investments: tr.querySelector('[data-f="on_investments"]').checked,
            note: rule.note,
            active: rule.active
          }).then(function (d) { editingId = null; apply(d); }).catch(function (err) { alert(err.message); });
        }
      });

      const addForm = document.getElementById('txAddForm');
      if (addForm) {
        addForm.addEventListener('submit', async function (e) {
          e.preventDefault();
          const msg = document.getElementById('txAddMsg');
          const btn = addForm.querySelector('button[type="submit"]');
          const incomeIds = Array.prototype.map.call(addForm.querySelectorAll('input[name=income_ids]:checked'), function (c) { return Number(c.value); });
          btn.disabled = true;
          try {
            const d = await api('POST', '/instances/' + INSTANCE_ID + '/api/taxes', {
              name: addForm.elements.name.value,
              rate_pct: addForm.elements.rate_pct.value,
              fixed_monthly: addForm.elements.fixed_monthly.value,
              on_investments: addForm.elements.on_investments.checked,
              income_ids: incomeIds
            });
            addForm.reset();
            msg.className = 'text-xs mt-2 min-h-[1rem] text-emerald-300';
            msg.textContent = incomeIds.length
              ? 'Tax created and assigned to ' + incomeIds.length + ' income' + (incomeIds.length > 1 ? 's' : '') + '.'
              : 'Tax created — tick it on an income (Add / Edit income) to apply it.';
            tryChecked = null;
            apply(d);
          } catch (err) {
            msg.className = 'text-xs mt-2 min-h-[1rem] text-rose-300';
            msg.textContent = err.message;
          } finally {
            btn.disabled = false;
          }
        });
      }

      document.addEventListener('webable:currency', render);
      render();
    })();
  
