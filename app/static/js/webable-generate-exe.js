/**
 * Top bar "generate_exe" button (admins only). Queues a Windows installer build for the host-side
 * release helper (scripts/webable-release-watcher.sh -> scripts/windows/vm-build.sh --publish),
 * then shows its progress until the GitHub release is published or the build fails.
 * Publishing is public, so the first click only arms the button; a second click within 6 s starts it.
 */
(function () {
  var btn = document.getElementById('wbGenerateExeBtn');
  var msg = document.getElementById('wbGenerateExeMsg');
  if (!btn || btn._wbInit) return;
  btn._wbInit = true;

  var LABEL = '⧉ generate_exe';
  var POLL_MS = 5000;
  var armedUntil = 0;
  var polling = false;

  function say(text, tone, href) {
    msg.textContent = '';
    if (href) {
      var a = document.createElement('a');
      a.href = href;
      a.target = '_blank';
      a.rel = 'noopener';
      a.className = 'underline';
      a.textContent = text;
      msg.appendChild(a);
    } else {
      msg.textContent = text || '';
    }
    msg.title = text || '';
    msg.className = 'text-[11px] max-w-[26rem] truncate ' +
      ({ err: 'text-rose-300', ok: 'text-emerald-300', busy: 'text-sky-200' }[tone] || 'text-slate-400') +
      (text ? '' : ' hidden');
  }

  function setBusy(on) {
    btn.disabled = on;
    btn.textContent = on ? '⧉ Building…' : LABEL;
  }

  function getStatus() {
    return fetch('/api/release/status', { credentials: 'same-origin', cache: 'no-store' }).then(function (r) {
      if (!r.ok) throw new Error('status ' + r.status);
      return r.json();
    });
  }

  function show(st) {
    if (st.state === 'done') {
      setBusy(false);
      say(st.url ? 'Published: ' + st.message : (st.message || 'Done'), 'ok', st.url || null);
      return false;
    }
    if (st.state === 'failed') {
      setBusy(false);
      say('generate_exe failed: ' + (st.message || 'see data/.release-last.log'), 'err');
      return false;
    }
    if (st.busy || st.state === 'queued' || st.state === 'running') {
      setBusy(true);
      say(st.message || 'Working…', 'busy');
      return true;
    }
    setBusy(false);
    return false;
  }

  function poll() {
    if (polling) return;
    polling = true;
    (function tick() {
      getStatus().then(function (st) {
        if (show(st)) setTimeout(tick, POLL_MS);
        else polling = false;
      }).catch(function () { setTimeout(tick, POLL_MS * 2); });
    })();
  }

  btn.addEventListener('click', function () {
    if (Date.now() > armedUntil) {
      armedUntil = Date.now() + 6000;
      btn.textContent = '⧉ Click again to build & publish';
      say('This starts the Windows VM, builds the installer and publishes a public GitHub release.', 'busy');
      setTimeout(function () { if (!btn.disabled && Date.now() > armedUntil) { btn.textContent = LABEL; say(''); } }, 6100);
      return;
    }
    armedUntil = 0;
    setBusy(true);
    say('Queuing the build…', 'busy');
    fetch('/api/release/build', { method: 'POST', credentials: 'same-origin' }).then(function (r) {
      return r.json().then(function (body) { return { ok: r.ok, body: body }; });
    }).then(function (res) {
      if (!res.ok) {
        setBusy(false);
        say(res.body.detail || 'Could not start the build.', 'err');
        return;
      }
      if (!res.body.queued) say('A build is already running — showing its progress.', 'busy');
      poll();
    }).catch(function () {
      setBusy(false);
      say('Could not reach the server.', 'err');
    });
  });

  // Resume showing progress after a page reload while a build is running.
  getStatus().then(function (st) { if (st.busy) { show(st); poll(); } }).catch(function () {});
})();
