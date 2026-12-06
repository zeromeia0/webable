/* Page script for templates/dashboard.html (moved out of the template). */
    (function () {
      var card = document.getElementById('wbSavingsReservedCard');
      var editBtn = document.getElementById('wbSavingsReservedEdit');
      if (!card || !editBtn) return;
      var form = document.getElementById('wbSavingsReservedForm');
      var view = document.getElementById('wbSavingsReservedView');
      var msg = document.getElementById('wbSavingsReservedMsg');
      var defaultMsg = msg.textContent;
      function toggle(editing) {
        form.classList.toggle('hidden', !editing);
        view.classList.toggle('hidden', editing);
        editBtn.textContent = editing ? 'Cancel' : 'Edit';
        msg.className = 'text-[11px] text-slate-500 mt-1';
        msg.textContent = defaultMsg;
        if (editing) { form.elements.emergency_fund.focus(); form.elements.emergency_fund.select(); }
      }
      editBtn.addEventListener('click', function () { toggle(form.classList.contains('hidden')); });
      form.addEventListener('submit', function (e) {
        e.preventDefault();
        var raw = String(form.elements.emergency_fund.value || '').trim().replace(/\s/g, '');
        if (raw.indexOf(',') >= 0 && raw.indexOf('.') >= 0) raw = raw.lastIndexOf('.') > raw.lastIndexOf(',') ? raw.replace(/,/g, '') : raw.replace(/\./g, '').replace(',', '.');
        else raw = raw.replace(',', '.');
        var v = Number(raw);
        if (!raw || !Number.isFinite(v) || v < 0) {
          msg.className = 'text-[11px] text-rose-300 mt-1';
          msg.textContent = 'Enter a positive amount.';
          return;
        }
        fetch('/instances/' + card.getAttribute('data-instance-id') + '/api/balances', {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ emergency_fund: v })
        }).then(function (r) {
          return r.json().catch(function () { return {}; }).then(function (d) {
            if (!r.ok) throw new Error(d.detail || 'Save failed');
            return d;
          });
        }).then(function (d) {
          var amt = d.balances.emergency_fund;
          var span = view.querySelector('[data-eur]');
          span.setAttribute('data-eur', String(amt));
          span.textContent = window.WebableCurrency ? window.WebableCurrency.format(amt) : amt.toFixed(2);
          var em = d.emergency || {};
          defaultMsg = 'Emergency fund' + (em.months_covered != null ? ' · ' + em.months_covered + ' mo of expenses' : '');
          toggle(false);
        }).catch(function (err) {
          msg.className = 'text-[11px] text-rose-300 mt-1';
          msg.textContent = err.message;
        });
      });
    })();
  
