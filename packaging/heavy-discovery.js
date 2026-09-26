// Native companion to Open WebUI v0.11.4's model selector. No model-store fork.
(function () {
  if (location.origin !== 'http://127.0.0.1:47321') return;
  const labels = {unknown: 'Disponibilità non verificata', absent: 'Da scaricare',
    downloading: 'Download in corso', interrupted: 'Interrotto · Riprendi',
    error: 'Errore · Riprova', installed: 'Installato', ready: 'Pronto in memoria'};
  let current = {state: 'unknown'}, pending = false;
  function place() {
    document.querySelectorAll('button[id^="model-selector-"][id$="-button"]').forEach(selector => {
      let link = selector.parentElement.querySelector('.earendel-heavy');
      if (!link) {
        link = document.createElement('a');
        link.className = 'earendel-heavy';
        link.href = '/earendel/open-heavy';
        link.style.cssText = 'display:inline-flex;align-items:center;padding:5px 9px;margin-left:6px;border:1px solid #555;border-radius:8px;font:12px system-ui;white-space:normal;max-width:240px;';
        selector.insertAdjacentElement('afterend', link);
      }
      const progress = current.state === 'downloading' && typeof current.percent === 'number'
        ? ' · parte ' + Math.round(current.percent) + '%' : '';
      const text = 'Arc Heavy · ' + (labels[current.state] || labels.unknown) + progress;
      if (link.textContent !== text) link.textContent = text;
    });
  }
  async function refresh() {
    if (pending) return;
    pending = true;
    try {
      const response = await fetch('/earendel/models/heavy', {headers: {
        Authorization: 'Bearer ' + (localStorage.getItem('token') || '')
      }});
      if (!response.ok) throw new Error();
      current = await response.json();
    } catch (_) { current = {state: 'unknown'}; }
    finally { pending = false; place(); }
  }
  // An old pinned link can survive inventory changes. Never select missing Heavy.
  document.addEventListener('click', async event => {
    const link = event.target.closest('a');
    if (!link || link.classList.contains('earendel-heavy')) return;
    const url = new URL(link.href, location.href);
    if (url.origin !== location.origin || url.searchParams.get('model') !== 'qwen3.6:35b-coding') return;
    event.preventDefault(); event.stopImmediatePropagation();
    await refresh();
    location.href = current.installed === true ? link.href : '/earendel/open-heavy';
  }, true);
  new MutationObserver(place).observe(document.documentElement, {childList: true, subtree: true});
  window.addEventListener('focus', refresh);
  setInterval(refresh, 3000);
  refresh();
})();
