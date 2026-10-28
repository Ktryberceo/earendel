// Native companion to Open WebUI v0.11.4's model selector. No model-store fork.
(function () {
  if (location.origin !== 'http://127.0.0.1:47321') return;
  const labels = {unknown: 'Disponibilità non verificata', absent: 'Da scaricare',
    downloading: 'Download in corso', interrupted: 'Interrotto · Riprendi',
    error: 'Errore · Riprova', installed: 'Installato', ready: 'Pronto in memoria'};
  let current = {state: 'unknown'}, pending = false;
  // A status dot beside the real selector, not a second selector (S4, 2026-10-28): green when
  // Heavy is ready in memory, grey when installed, hollow when it can be downloaded. Words appear
  // only while something needs attention (downloading, interrupted, error), and only states the
  // person can act on (absent, interrupted, error) link to the Heavy page.
  const dots = {ready: '#30d158', installed: '#8e8e93', absent: 'transparent', downloading: '#0a84ff',
    interrupted: '#ff9f0a', error: '#ff453a'};
  const short = {downloading: 'Download', interrupted: 'Interrotto', error: 'Errore'};
  const linked = new Set(['absent', 'interrupted', 'error']);
  function place() {
    document.querySelectorAll('button[id^="model-selector-"][id$="-button"]').forEach(selector => {
      // The selector's own wrapper is w-full inside a capped, overflow-hidden
      // model slot. A sibling there wraps underneath it. Use the composer
      // action row instead, alongside the model slot and voice controls.
      const row = selector.closest('.self-end.flex');
      if (!row) return;
      const slot = Array.from(row.children).find(child => child.contains(selector));
      if (!slot) return;
      const state = Object.prototype.hasOwnProperty.call(dots, current.state) ? current.state : 'unknown';
      let mark = row.querySelector('.earendel-heavy');
      const tag = linked.has(state) ? 'A' : 'SPAN';
      if (mark && (mark.tagName !== tag || state === 'unknown')) { mark.remove(); mark = null; }
      if (state === 'unknown') return;
      if (!mark) {
        mark = document.createElement(tag.toLowerCase());
        mark.className = 'earendel-heavy';
        if (tag === 'A') mark.href = '/earendel/open-heavy';
        mark.style.cssText = 'display:inline-flex;align-items:center;align-self:center;gap:6px;min-width:0;max-width:12rem;padding:0 4px;font:12px system-ui;line-height:1;white-space:nowrap;text-decoration:none;color:inherit;';
        const dot = document.createElement('span');
        dot.setAttribute('aria-hidden', 'true');
        const words = document.createElement('span');
        words.style.cssText = 'overflow:hidden;text-overflow:ellipsis;white-space:nowrap;opacity:.8;';
        mark.appendChild(dot);
        mark.appendChild(words);
        slot.insertAdjacentElement('afterend', mark);
      }
      const dot = mark.firstElementChild, words = mark.lastElementChild;
      dot.style.cssText = 'flex:none;width:8px;height:8px;border-radius:50%;box-sizing:border-box;background:' + dots[state] +
        ';border:' + (state === 'absent' ? '1.5px solid currentColor;opacity:.6' : '0');
      const progress = state === 'downloading' && typeof current.percent === 'number'
        ? ' · parte ' + Math.round(current.percent) + '%' : '';
      const full = 'Arc Heavy · ' + labels[state] + progress;
      const shown = !short[state] ? '' : 'Heavy · ' + (progress ? Math.round(current.percent) + '%' : short[state]);
      if (words.textContent !== shown) words.textContent = shown;
      words.hidden = !shown;
      mark.title = full;
      mark.setAttribute('aria-label', full);
      mark.setAttribute('role', tag === 'A' ? 'link' : 'status');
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
