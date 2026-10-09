// Native companion to Open WebUI v0.11.4's model selector. No model-store fork.
(function () {
  if (location.origin !== 'http://127.0.0.1:47321') return;
  const labels = {unknown: 'Disponibilità non verificata', absent: 'Da scaricare',
    downloading: 'Download in corso', interrupted: 'Interrotto · Riprendi',
    error: 'Errore · Riprova', installed: 'Installato', ready: 'Pronto in memoria'};
  let current = {state: 'unknown'}, pending = false;
  function place() {
    document.querySelectorAll('button[id^="model-selector-"][id$="-button"]').forEach(selector => {
      // The selector's own wrapper is w-full inside a capped, overflow-hidden
      // model slot. A sibling there wraps underneath it. Use the composer
      // action row instead, alongside the model slot and voice controls.
      const row = selector.closest('.self-end.flex');
      if (!row) return;
      const slot = Array.from(row.children).find(child => child.contains(selector));
      if (!slot) return;
      let link = row.querySelector('.earendel-heavy');
      if (!link) {
        link = document.createElement('a');
        link.className = 'earendel-heavy';
        link.href = '/earendel/open-heavy';
        link.style.cssText = 'display:inline-flex;align-items:center;align-self:center;min-width:0;max-width:12rem;height:30px;padding:0 8px;border:1px solid currentColor;border-radius:8px;font:12px system-ui;line-height:1;white-space:nowrap;box-sizing:border-box;';
        const label = document.createElement('span');
        label.style.cssText = 'overflow:hidden;text-overflow:ellipsis;white-space:nowrap;';
        link.appendChild(label);
        slot.insertAdjacentElement('afterend', link);
      }
      const progress = current.state === 'downloading' && typeof current.percent === 'number'
        ? ' · parte ' + Math.round(current.percent) + '%' : '';
      const text = 'Arc Heavy · ' + (labels[current.state] || labels.unknown) + progress;
      if (link.firstElementChild.textContent !== text) link.firstElementChild.textContent = text;
      link.title = text;
      link.setAttribute('aria-label', text);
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
