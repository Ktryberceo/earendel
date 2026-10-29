// Native companion to Open WebUI v0.11.4's model selector. No model-store fork.
// What is loaded, loading or downloading is shown only by the app's status bar ("Arc pronto ·
// Heavy", design docs/design/journal-and-workspace-ui.md §3.6): a second mark beside the selector
// read as a second selector (S4 defect 3, 2026-10-28). This file keeps one job: an old pinned
// link must never select a Heavy that is not installed.
(function () {
  if (location.origin !== 'http://127.0.0.1:47321') return;
  let current = {state: 'unknown'};
  async function refresh() {
    try {
      const response = await fetch('/earendel/models/heavy', {headers: {
        Authorization: 'Bearer ' + (localStorage.getItem('token') || '')
      }});
      if (!response.ok) throw new Error();
      current = await response.json();
    } catch (_) { current = {state: 'unknown'}; }
  }
  document.addEventListener('click', async event => {
    const link = event.target.closest('a');
    if (!link) return;
    const url = new URL(link.href, location.href);
    if (url.origin !== location.origin || url.searchParams.get('model') !== 'qwen3.6:35b-coding') return;
    event.preventDefault(); event.stopImmediatePropagation();
    await refresh();
    location.href = current.installed === true ? link.href : '/earendel/open-heavy';
  }, true);
})();
