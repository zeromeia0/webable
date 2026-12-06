/* Page script for templates/instance.html (moved out of the template). */
    function openDeleteModal(action, title, text) {
      document.getElementById('modalForm').action = action;
      document.getElementById('modalTitle').innerText = title;
      document.getElementById('modalText').innerText = text;
      const modal = document.getElementById('confirmModal');
      modal.classList.remove('hidden');
      modal.classList.add('flex');
    }
    function closeDeleteModal() {
      const modal = document.getElementById('confirmModal');
      modal.classList.add('hidden');
      modal.classList.remove('flex');
    }
    document.addEventListener('click', function (event) {
      const trigger = event.target.closest('.open-delete-modal');
      if (!trigger) return;
      openDeleteModal(trigger.dataset.action || '', trigger.dataset.title || 'Confirm deletion', trigger.dataset.text || 'This action cannot be undone.');
    });
    var EDIT_FIELDS = {
      income: ['nome', 'valor', 'recurrence', 'window', 'ended', 'taxes'],
      expense: ['nome', 'valor', 'category', 'expense_type', 'recurrence', 'window', 'ended'],
      oneoff: ['txn_type', 'data', 'nome', 'valor', 'category', 'expense_type', 'taxes'],
      savings: ['data', 'nome', 'valor']
    };
    var TAX_ASSIGN = wbData("wb-data-instance-2").tax_assignments;
    var EDIT_TITLES = { income: 'Edit income', expense: 'Edit expense', oneoff: 'Edit one-time transaction', savings: 'Edit savings deposit' };
    function openEditEntryModal(kind, entry) {
      var form = document.getElementById('editEntryForm');
      var shown = EDIT_FIELDS[kind] || [];
      form.reset();
      form.action = '/instances/' + wbData("wb-data-instance-2").instance_id + '/' + kind + '/' + entry.id + '/edit';
      document.getElementById('editEntryTitle').textContent = EDIT_TITLES[kind] || 'Edit entry';
      document.getElementById('editEntryError').classList.add('hidden');
      form.querySelectorAll('[data-f]').forEach(function (el) {
        var on = shown.indexOf(el.getAttribute('data-f')) >= 0;
        el.classList.toggle('hidden', !on);
        el.querySelectorAll('input,select').forEach(function (inp) { inp.disabled = !on; });
      });
      form.elements.nome.value = entry.name || '';
      form.elements.valor.value = entry.amount != null ? entry.amount : '';
      if (form.elements.data) form.elements.data.value = (entry.date || '').slice(0, 10);
      form.elements.category.value = entry.category || 'Other';
      form.elements.expense_type.value = entry.expense_type || '';
      form.elements.recurrence.value = entry.recurrence || 'monthly';
      form.elements.start_date.value = entry.start_date || '';
      form.elements.end_date.value = entry.end_date || '';
      form.elements.ended.checked = !!entry.ended;
      form.querySelectorAll('input[name=txn_type]').forEach(function (r) { r.checked = r.value === (entry.txn_type || 'expense'); });
      var assigned = TAX_ASSIGN[(kind === 'income' ? 'recurring' : kind) + ':' + entry.id] || [];
      form.querySelectorAll('input[name=tax_ids]').forEach(function (c) { c.checked = assigned.indexOf(Number(c.value)) >= 0; });
      form.elements.data.required = shown.indexOf('data') >= 0;
      form.elements.nome.required = kind !== 'savings';
      syncEditTxnType();
      var modal = document.getElementById('editEntryModal');
      modal.classList.remove('hidden');
      modal.classList.add('flex');
      form.elements.nome.focus();
    }
    function syncEditTxnType() {
      var form = document.getElementById('editEntryForm');
      var radio = form.querySelector('input[name=txn_type]:checked');
      var txnVisible = !form.querySelector('[data-f=txn_type]').classList.contains('hidden');
      if (!txnVisible || !radio) return;
      var isIncome = radio.value === 'income';
      ['category', 'expense_type'].forEach(function (f) {
        var el = form.querySelector('[data-f=' + f + ']');
        el.classList.toggle('opacity-50', isIncome);
        el.querySelectorAll('select').forEach(function (s) { s.disabled = isIncome; });
      });
      var taxEl = form.querySelector('[data-f=taxes]');
      if (taxEl) {
        taxEl.classList.toggle('hidden', !isIncome);
        taxEl.querySelectorAll('input').forEach(function (i) { i.disabled = !isIncome; });
      }
    }
    function closeEditEntryModal() {
      var modal = document.getElementById('editEntryModal');
      modal.classList.add('hidden');
      modal.classList.remove('flex');
    }
    document.getElementById('editEntryForm').addEventListener('change', function (e) {
      if (e.target && e.target.name === 'txn_type') syncEditTxnType();
    });
    document.getElementById('editEntryForm').addEventListener('submit', function (e) {
      var form = e.currentTarget;
      var err = document.getElementById('editEntryError');
      var amt = parseFloat(form.elements.valor.value);
      var msg = '';
      if (!(amt > 0)) msg = 'Amount must be greater than zero.';
      var s = form.elements.start_date, en = form.elements.end_date;
      if (!msg && !s.disabled && s.value && en.value && en.value < s.value) msg = 'End date must be on or after the start date.';
      if (msg) { e.preventDefault(); err.textContent = msg; err.classList.remove('hidden'); }
    });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape') { closeEditEntryModal(); closeDeleteModal(); } });
    document.addEventListener('click', function (event) {
      var trigger = event.target.closest('.open-edit-entry');
      if (!trigger) return;
      var entry = {};
      try { entry = JSON.parse(trigger.dataset.entry || '{}'); } catch (e) { return; }
      openEditEntryModal(trigger.dataset.kind, entry);
    });

    (function () {
      var INSTANCE_ID = wbData("wb-data-instance-2").instance_id;
      var txdeb;
      function fmtTx(n) {
        if (window.WebableCurrency && window.WebableCurrency.format) return window.WebableCurrency.format(n);
        return String(Number(n).toFixed(2));
      }
      function runTxSearch() {
        var el = document.getElementById('txresults');
        if (!el) return;
        var q = new URLSearchParams({
          q: document.getElementById('txq').value,
          category: document.getElementById('txcat').value,
          sort: document.getElementById('txsort').value
        });
        fetch('/instances/' + INSTANCE_ID + '/transactions/search?' + q.toString(), { credentials: 'same-origin' })
          .then(function (r) { return r.json(); })
          .then(function (data) {
            el.classList.remove('hidden');
            if (!data.items || !data.items.length) {
              el.innerHTML = '<p class="text-slate-500 p-2">No matching transactions.</p>';
              return;
            }
            el.innerHTML = '<ul class="space-y-1">' + data.items.map(function (t) {
              return '<li class="border-b border-slate-800 py-1">' + t.date + ' — ' + (t.name || '') + ' — ' + fmtTx(t.amount) + ' <span class="text-slate-500">' + (t.category || '') + '</span> <span class="text-slate-600 text-xs">' + (t.txn_type || '') + '</span></li>';
            }).join('') + '</ul>';
          })
          .catch(function () {
            el.classList.remove('hidden');
            el.textContent = 'Search failed.';
          });
      }
      var btn = document.getElementById('txsearch');
      var inp = document.getElementById('txq');
      if (btn) btn.addEventListener('click', runTxSearch);
      if (inp) inp.addEventListener('input', function () {
        clearTimeout(txdeb);
        txdeb = setTimeout(runTxSearch, 450);
      });
    })();

    (function () {
      var btn = document.getElementById('downloadResultsPdf');
      if (!btn) return;
      var jobId = wbData("wb-data-instance-2").job_id;
      var instanceId = wbData("wb-data-instance-2").instance_id;
      btn.addEventListener('click', async function () {
        var fd = new FormData();
        if (jobId) fd.append('job_id', String(jobId));
        if (window.WebableCurrency && typeof window.WebableCurrency.getCode === 'function') {
          fd.append('display_currency', window.WebableCurrency.getCode());
        }
        try {
          var res = await fetch('/instances/' + instanceId + '/results-report', {
            method: 'POST',
            body: fd,
            credentials: 'same-origin'
          });
          if (!res.ok) throw new Error('pdf failed');
          await window.WebableDownload.save(res, 'Webable_Results-Summary.pdf');
        } catch (e) {
          alert('Could not generate results PDF. Check that you are logged in and server dependencies are installed.');
        }
      });
    })();
  
