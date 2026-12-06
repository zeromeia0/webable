/* Page script for templates/savings_calculator.html (moved out of the template). */
    const INSTANCE_ID = wbData("wb-data-savings-calculator-1").instance_id;
    let chart;
    let dataMode = 'manual';
    let savedLoaded = false;
    let calcDebounce;
    const FIELD_IDS = ['f_housing','f_food','f_transport','f_utilities','f_subscriptions','f_insurance','f_debt','f_other'];
    function fmt(n) {
      if (window.WebableCurrency && window.WebableCurrency.format) return window.WebableCurrency.format(n);
      return '€ ' + Number(n).toFixed(2);
    }
    function payload() {
      var other = parseFloat(document.getElementById('f_other').value) || 0;
      if (dataMode === 'saved') {
        other += parseFloat(document.getElementById('f_additional').value) || 0;
      }
      return {
        housing: parseFloat(document.getElementById('f_housing').value) || 0,
        food: parseFloat(document.getElementById('f_food').value) || 0,
        transport: parseFloat(document.getElementById('f_transport').value) || 0,
        utilities: parseFloat(document.getElementById('f_utilities').value) || 0,
        subscriptions: parseFloat(document.getElementById('f_subscriptions').value) || 0,
        insurance: parseFloat(document.getElementById('f_insurance').value) || 0,
        debt: parseFloat(document.getElementById('f_debt').value) || 0,
        other: other,
        buffer_pct: parseFloat(document.getElementById('f_buffer').value) || 0,
        current_savings: parseFloat(document.getElementById('f_savings').value) || 0,
        monthly_save_willing: parseFloat(document.getElementById('f_monthly_save').value) || 0
      };
    }
    function setMode(mode) {
      dataMode = mode;
      var manualBtn = document.getElementById('srcManual');
      var savedBtn = document.getElementById('srcSaved');
      var status = document.getElementById('savedStatus');
      var wrapAdd = document.getElementById('wrapAdditional');
      if (mode === 'manual') {
        manualBtn.className = 'px-3 py-1.5 rounded-md bg-indigo-600 text-white font-medium';
        savedBtn.className = 'px-3 py-1.5 rounded-md text-slate-300 hover:text-white';
        status.classList.add('hidden');
        wrapAdd.classList.add('hidden');
      } else {
        savedBtn.className = 'px-3 py-1.5 rounded-md bg-indigo-600 text-white font-medium';
        manualBtn.className = 'px-3 py-1.5 rounded-md text-slate-300 hover:text-white';
        wrapAdd.classList.remove('hidden');
        loadSavedExpenses();
      }
    }
    function applyCategories(cats) {
      var map = { housing: 'f_housing', food: 'f_food', transport: 'f_transport', utilities: 'f_utilities',
        subscriptions: 'f_subscriptions', insurance: 'f_insurance', debt: 'f_debt', other: 'f_other' };
      Object.keys(map).forEach(function (k) {
        var el = document.getElementById(map[k]);
        if (el) el.value = cats && cats[k] != null ? Number(cats[k]).toFixed(2) : '0';
      });
      document.getElementById('f_additional').value = '0';
    }
    async function loadSavedExpenses() {
      var status = document.getElementById('savedStatus');
      status.classList.remove('hidden');
      status.textContent = 'Loading saved expenses…';
      status.className = status.className.replace('border-rose-500/40 text-rose-200', 'border-slate-700 text-slate-300');
      try {
        var res = await fetch('/instances/' + INSTANCE_ID + '/api/savings/saved-expenses-summary', { credentials: 'same-origin' });
        var data = await res.json();
        if (!res.ok) throw new Error(data.error || 'failed');
        savedLoaded = true;
        applyCategories(data.categories || {});
        if (!data.has_data) {
          status.textContent = 'No saved expenses found for ' + (data.month || 'this month') + '. Enter amounts manually or add expenses in your workspace.';
          return;
        }
        var who = '';
        if (data.shared && data.members && data.members.length) {
          who = ' Combined from: ' + data.members.map(function (m) {
            return m.username + ' ' + fmt(m.monthly_total);
          }).join(', ') + '.';
        }
        status.textContent = 'Loaded recurring + one-time expenses for ' + (data.month || '') +
          ' (total ' + fmt(data.monthly_total) + ').' + who + ' You can edit values, add extra below, or switch to manual entry.';
        scheduleCalc();
      } catch (e) {
        status.textContent = 'Could not load saved expenses. You can still enter amounts manually.';
        status.className += ' border-rose-500/40 text-rose-200';
      }
    }
    function scheduleCalc() {
      clearTimeout(calcDebounce);
      calcDebounce = setTimeout(function () {
        if (dataMode === 'saved') runCalc();
      }, 400);
    }
    async function runCalc() {
      document.getElementById('calcMsg').textContent = '';
      var res = await fetch('/instances/' + INSTANCE_ID + '/savings-calculator/calculate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify(payload())
      });
      var data = await res.json();
      if (!res.ok) { document.getElementById('calcMsg').textContent = 'Could not calculate'; return; }
      document.getElementById('results').classList.remove('hidden');
      document.getElementById('outMonthly').textContent = fmt(data.monthly_with_buffer);
      document.getElementById('outSavings').textContent = fmt(data.current_savings);
      var tc = document.getElementById('targetCards');
      tc.innerHTML = '';
      var proj = data.save_projection_months || {};
      var monthlySave = parseFloat(data.monthly_save_willing) || 0;
      var projWrap = document.getElementById('saveProjectionWrap');
      var projList = document.getElementById('saveProjectionList');
      projList.innerHTML = '';
      var showProj = monthlySave > 0;
      projWrap.classList.toggle('hidden', !showProj);
      [3, 6, 9].forEach(function (m) {
        var p = data.progress[String(m)];
        var div = document.createElement('div');
        div.className = 'rounded-xl border border-indigo-500/30 bg-indigo-950/30 p-4 min-w-0';
        var pct = Math.min(100, p.progress_pct || 0);
        var fulfilled = pct >= 99.5;
        var needClass = fulfilled ? 'text-emerald-300' : 'text-amber-200';
        var barColor = fulfilled ? 'bg-emerald-500' : 'bg-indigo-500';
        var monthsTxt = '';
        if (showProj) {
          var mo = proj[String(m)];
          if (fulfilled || mo === 0) monthsTxt = '<p class="text-xs mt-2 text-emerald-300">At ' + fmt(monthlySave) + '/mo: goal already met</p>';
          else if (mo == null) monthsTxt = '<p class="text-xs mt-2 text-slate-500">Enter a monthly savings amount to see timeline</p>';
          else monthsTxt = '<p class="text-xs mt-2 text-cyan-200">At ' + fmt(monthlySave) + '/mo: <strong>' + mo + ' month' + (mo === 1 ? '' : 's') + '</strong> to reach target</p>';
        }
        div.innerHTML = '<p class="text-xs text-indigo-200/80">' + m + '-month target</p>' +
          '<p class="text-xl font-bold text-indigo-100 mt-1">' + fmt(p.target) + '</p>' +
          '<p class="text-xs mt-2 ' + needClass + '">' + (fulfilled ? 'Goal met for this horizon' : 'Still need: ' + fmt(p.still_needed)) + '</p>' +
          monthsTxt +
          '<div class="mt-3 h-2 rounded bg-slate-800"><div class="h-2 rounded ' + barColor + '" style="width:' + pct + '%"></div></div>' +
          '<p class="text-[10px] text-slate-500 mt-1">' + pct.toFixed(0) + '% funded</p>';
        tc.appendChild(div);
        if (showProj && !fulfilled && proj[String(m)] != null && proj[String(m)] > 0) {
          var li = document.createElement('li');
          li.textContent = m + '-month fund (' + fmt(p.target) + '): ' + proj[String(m)] + ' full month' + (proj[String(m)] === 1 ? '' : 's');
          projList.appendChild(li);
        } else if (showProj && fulfilled) {
          var li2 = document.createElement('li');
          li2.textContent = m + '-month fund: already funded';
          projList.appendChild(li2);
        }
      });
      var base = window.WebableCharts.darkChartOptions();
      if (chart) chart.destroy();
      chart = new Chart(document.getElementById('savChart'), {
        type: 'bar',
        data: {
          labels: ['3 mo', '6 mo', '9 mo'],
          datasets: [
            { label: 'Target', data: [data.targets[3], data.targets[6], data.targets[9]], backgroundColor: '#6366f1' },
            { label: 'Saved', data: [data.current_savings, data.current_savings, data.current_savings], backgroundColor: '#34d399' }
          ]
        },
        options: Object.assign({}, base, { plugins: { legend: { labels: { color: '#cbd5e1' } } } })
      });
    }
    document.getElementById('btnCalc').addEventListener('click', runCalc);
    document.getElementById('f_monthly_save').addEventListener('input', function () {
      if (!document.getElementById('results').classList.contains('hidden')) runCalc();
    });
    document.getElementById('srcManual').addEventListener('click', function () { setMode('manual'); });
    document.getElementById('srcSaved').addEventListener('click', function () { setMode('saved'); });
    FIELD_IDS.concat(['f_additional', 'f_buffer', 'f_savings', 'f_monthly_save']).forEach(function (id) {
      var el = document.getElementById(id);
      if (el) el.addEventListener('input', function () { if (dataMode === 'saved') scheduleCalc(); });
    });
    document.getElementById('btnPdf').addEventListener('click', async function () {
      var body = payload();
      if (window.WebableCurrency && window.WebableCurrency.getCode) body.display_currency = window.WebableCurrency.getCode();
      var res = await fetch('/instances/' + INSTANCE_ID + '/savings-calculator/pdf', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify(body)
      });
      if (!res.ok) { alert('PDF export failed'); return; }
      await window.WebableDownload.save(res, 'Webable_Emergency-Fund.pdf');
    });
    document.addEventListener('webable:currency', function () { if (!document.getElementById('results').classList.contains('hidden')) runCalc(); });
  
