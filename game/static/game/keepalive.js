(() => {
  const INTERVAL = 120_000;
  let timer = null;
  let workspace = null;
  let generation = 0;

  function stop() {
    clearTimeout(timer);
    timer = null;
    generation++;
  }

  function sync(force = false) {
    const node = document.getElementById('workspace');
    if (node === workspace && !force) return;
    stop();
    workspace = node;
    const url = node?.dataset.keepaliveUrl;
    const until = Number(node?.dataset.keepaliveUntil) * 1000;
    if (!url || !Number.isFinite(until) || Date.now() >= until) return;
    const token = generation;

    function schedule() {
      if (token !== generation || Date.now() + INTERVAL >= until) return;
      timer = setTimeout(ping, INTERVAL);
    }

    async function ping() {
      if (token !== generation || Date.now() >= until) return;
      try {
        const response = await fetch(url, {
          method: 'GET', credentials: 'same-origin', cache: 'no-store',
          redirect: 'manual', signal: AbortSignal.timeout(15000)
        });
        if (token !== generation) return;
        // 204 = still in the original window. Stop on logout, deletion or final results.
        if (response.status !== 204 && response.status < 500) return;
      } catch (_) {
        // Brief connectivity failures are retried, but never beyond the deadline.
      }
      schedule();
    }
    schedule();
  }
  document.addEventListener('DOMContentLoaded', () => sync());
  document.addEventListener('htmx:afterSettle', () => sync());
  window.addEventListener('pagehide', () => { stop(); workspace = null; });
  window.addEventListener('pageshow', event => { if (event.persisted) sync(true); });
})();
