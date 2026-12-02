// Alternate composer presentations for the local review app.
(() => {
  if (window.earendelComposerLayout) return;
  let layout = 'B', project = '', ownedPrefix = '', path = location.pathname;
  const en = () => window.__earendelEnglish?.() ?? !document.documentElement.lang.startsWith('it');
  const label = (it, english) => en() ? english : it;
  const style = document.createElement('style');
  style.textContent = `
    #message-input-container[data-composer-layout]{position:relative;overflow:visible!important;margin-top:0;border-radius:20px!important}
    form:has([data-composer-layout]){overflow:visible!important}
    #message-input-container[data-composer-layout] #chat-input{min-height:44px}
    .ec-model-heading .line-clamp-1{display:none!important}
    .ec-model-heading::after{content:"Earendel";font:500 27px/1.2 -apple-system,system-ui,sans-serif;letter-spacing:-.7px}
    .ec-context{display:flex;align-items:center;gap:12px;min-width:0;font:500 13px/1.3 -apple-system,system-ui,sans-serif}
    .ec-context button{display:inline-flex;align-items:center;gap:7px;min-width:0;max-width:100%;padding:5px 8px;border-radius:7px;color:inherit;text-align:left}
    .ec-context button:hover{background:color-mix(in srgb,currentColor 8%,transparent)}
    .ec-context svg{flex:none;width:15px;height:15px}
    .ec-context button svg:last-child{width:12px;height:12px;stroke-width:2}
    #earendel-thinking .trigger>span:last-child{font-size:0;width:12px;height:12px;display:grid;place-items:center}
    #earendel-thinking .trigger>span:last-child::after{content:"";width:12px;height:12px;background:currentColor;mask:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath d='m6 9 6 6 6-6' fill='none' stroke='black' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E") center/contain no-repeat}
    #earendel-thinking-menu.ec-anchored{top:var(--ec-menu-top)!important;max-height:var(--ec-menu-height)!important;overflow-y:auto!important;box-sizing:border-box}
    :root{--ec-fg:#1d1d1f;--ec-muted:rgba(60,60,67,.72);--ec-line:rgba(0,0,0,.12);--ec-surface:#fff;--ec-accent:#1f5f7a;--ec-hover:rgba(0,0,0,.05)}
    html.dark{--ec-fg:#f2f2f7;--ec-muted:rgba(235,235,245,.7);--ec-line:rgba(255,255,255,.14);--ec-surface:#1c1c1e;--ec-accent:#c7e6f3;--ec-hover:rgba(255,255,255,.08)}
    .ec-project-list{position:fixed;inset:auto;margin:0;width:min(290px,calc(100vw - 16px));overflow:auto}
    :is(.ec-project-list,.ec-popup,.model-selector-child-menu,.earendel-tool-detail){
      background-color:var(--ec-surface)!important;color:var(--ec-fg)!important;border:1px solid var(--ec-line)!important;border-radius:12px!important;
      box-shadow:0 12px 36px rgba(0,0,0,.28)!important;font:14px/1.3 system-ui,sans-serif;backdrop-filter:none!important}
    :is(.ec-project-list,.ec-popup.app-dropdown-menu,.model-selector-child-menu){padding:6px!important}
    .ec-popup:has(#model-search-input){padding-block:6px!important;padding-right:6px!important}
    .ec-popup .earendel-rail{border-right-color:var(--ec-line)}
    .ec-popup #model-search-input{color:var(--ec-fg);font:inherit}
    .ec-popup #model-search-input::placeholder{color:var(--ec-muted)}
    :is(.ec-project-list,.ec-popup,.model-selector-child-menu) :is([role="option"],[role^="menuitem"],button:not(.switch)){
      border-radius:8px!important;color:inherit}
    .ec-popup [role="option"]{background:transparent!important;font-size:14px;color:var(--ec-fg)!important}
    :is(.ec-popup,.model-selector-child-menu,.ec-project-list) :is(button,[role="option"],[role^="menuitem"]):is(:hover,:focus-visible,[data-highlighted],[data-arrow-selected="true"]){background-color:var(--ec-hover)!important}
    .ec-popup [role="option"][aria-selected="true"]>svg:last-child{color:var(--ec-accent)}
    :is(.ec-project-list,.ec-popup,.model-selector-child-menu) hr{border-color:var(--ec-line)}
    .ec-project-list button,.ec-project-list small{display:block;width:100%;padding:7px 8px;text-align:left;overflow-wrap:anywhere}
    .ec-project-list small{color:var(--ec-muted);font-size:12px}
    [data-composer-layout] #integration-menu-button{position:absolute!important;left:8px;bottom:8px;width:1px!important;height:1px!important;padding:0!important;overflow:hidden;opacity:0;pointer-events:none}
    [data-composer-layout] [data-earendel-tool-groups]{display:none!important}
    .ec-memory-indicator[hidden]{display:none}
    .ec-memory-indicator svg,.ec-memory-row svg{width:1rem;height:1rem;stroke-width:1.75}
    .ec-memory-row{display:flex;width:100%;gap:8px;align-items:center;padding:7px 10px;text-align:left}
    .ec-memory-row[aria-checked=true]::after{content:"✓";margin-inline-start:auto;color:var(--ec-accent)}
    .ec-context span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    .ec-device{display:flex;gap:7px;align-items:center;color:inherit}
    form:has([data-composer-layout="A"])>.ec-context{margin:0 12px -9px;padding:7px 12px 14px;background:color-mix(in srgb,currentColor 7%,transparent);border-radius:14px 14px 0 0}
    form:has([data-composer-layout="B"])>.ec-context{height:36px;padding:2px 6px}
    form:has([data-composer-layout="B"]) .ec-device{display:none}
    [data-composer-layout="B"]>div:last-child>.self-end:last-child>div:first-child{position:absolute;top:calc(100% + 4px);right:88px;max-width:min(45%,240px);height:28px;z-index:2}
    [data-composer-layout="B"] #earendel-thinking{position:absolute!important;top:calc(100% + 4px);right:4px;height:28px;z-index:3}
    [data-composer-layout="B"]~.ec-context button{max-width:40%}
    [data-composer-layout] #input-menu-button{width:30px;height:30px}
    [data-composer-layout] .self-end>div[class*="w-[0.0625rem]"]{display:none}
    .ec-feature-row{display:flex;width:100%;gap:8px;align-items:center;padding:7px 10px;text-align:left}
    .ec-feature-row:is([aria-checked=true],[aria-haspopup])::after{margin-inline-start:auto}
    .ec-feature-row[aria-checked=true]::after{content:"✓";color:var(--ec-accent)}
    .ec-feature-row[aria-haspopup]::after{content:"›"}
    @media(max-width:500px){[data-composer-layout="B"]>div:last-child>.self-end:last-child>div:first-child{right:60px;max-width:34%}.ec-context{gap:4px;font-size:12px}.ec-context button{padding-inline:4px}}
  `;
  document.head.append(style);
  const icon = d => '<svg fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" viewBox="0 0 24 24" aria-hidden="true">'+d+'</svg>';
  const folder = icon('<path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>');
  const laptop = icon('<rect x="4" y="4" width="16" height="13" rx="2"/><path d="M2 20h20"/>');
  let context, title, device;
  const memoryIcon = icon('<path d="M5 6a2 2 0 0 1 2-2h12v16H7a2 2 0 0 1-2-2V6Zm0 12a2 2 0 0 1 2-2h12M11 4v6l2-1.5 2 1.5V4"/>');
  const memoryKey = 'earendel-personal-memory:';
  const chatFromUrl = () => /^\/c\/([A-Za-z0-9-]+)\/?$/.exec(location.pathname)?.[1] || '';
  const savedMemory = new Map();
  function memoryChoice(id) {
    const value = (id ? localStorage : sessionStorage).getItem(memoryKey + (id || 'draft'));
    return value === 'off' ? false : value === 'on' ? true : null;
  }
  function memoryEnabled(id = chatFromUrl()) {
    return memoryChoice(id) ?? (id ? savedMemory.get(id) : true);
  }
  function saveMemory(id, choice) {
    const store = id ? localStorage : sessionStorage;
    const key = memoryKey + (id || 'draft');
    if (choice == null) store.removeItem(key); else store.setItem(key, choice ? 'on' : 'off');
  }
  window.earendelChatMemoryEnabled = memoryEnabled;
  window.addEventListener('storage', event => {
    if (event.key === null || event.key.startsWith(memoryKey)) {
      savedMemory.delete(chatFromUrl());
      schedule();
    }
  });
  const originalFetch = window.fetch;
  let memorySupported = false, probe, pendingDraft;
  function checkMemoryCapability() {
    if (memorySupported) return Promise.resolve(true);
    if (!probe) {
      probe = originalFetch.call(window,'/earendel/memory/chat-capability',{
        credentials:'same-origin', headers:{Authorization:'Bearer ' + (localStorage.getItem('token') || '')},
        signal:AbortSignal.timeout(3000)
      }).then(response => response.ok ? response.json() : null).then(result => {
        memorySupported = result?.per_chat === true;
        return memorySupported;
      }).catch(() => false).finally(() => {probe = null; schedule();});
    }
    return probe;
  }
  const loadingChoices = new Set();
  function readSavedMemory(id, retry=false) {
    if (!id || !memorySupported || memoryChoice(id) !== null || loadingChoices.has(id)) return;
    if (savedMemory.has(id) && (!retry || typeof savedMemory.get(id) === 'boolean')) return;
    const before = savedMemory.get(id);
    const received = value => {
      if (savedMemory.get(id) === before) savedMemory.set(id,value);
    };
    loadingChoices.add(id);
    originalFetch.call(window,'/earendel/memory/chat-capability?chat='+encodeURIComponent(id),{
      credentials:'same-origin', headers:{Authorization:'Bearer ' + (localStorage.getItem('token') || '')},
      signal:AbortSignal.timeout(3000)
    }).then(response => response.ok ? response.json() : null).then(result => {
      received(typeof result?.enabled === 'boolean' ? result.enabled : null);
    }).catch(() => received(null)).finally(() => { loadingChoices.delete(id);schedule(); });
  }
  // The backend can allocate a chat before the first send, in its JSON reply,
  // or while the streamed draft is still rendering and its URL is replaced.
  function adoptDraft(draft,id) {
    if (!draft || !/^[a-zA-Z0-9-]{1,64}$/.test(id)) return;
    if (!draft.adopted && draft.choice !== null) {
      savedMemory.set(id, draft.choice);
      if (memoryChoice(id) === null || memoryChoice(id) === draft.choice) {
        saveMemory(id,draft.choice ? null : false);
      }
    }
    draft.adopted = true;
    if (pendingDraft === draft) {
      pendingDraft = null;
      if (memoryChoice('') === draft.choice) saveMemory('',null);
    }
  }
  const replaceHistory = history.replaceState;
  history.replaceState = function(data,title,url) {
    const draft = location.pathname === '/' ? pendingDraft : null;
    const result = replaceHistory.apply(this, arguments);
    const id = chatFromUrl();
    if (draft && id) adoptDraft(draft,id);
    return result;
  };
  checkMemoryCapability();
  window.fetch = async function(input, init) {
    const request = input instanceof Request ? input : null;
    const url = new URL(request ? request.url : input, location.href);
    if (url.origin !== location.origin || url.pathname !== '/api/chat/completions' ||
        (init?.method || request?.method || 'GET').toUpperCase() !== 'POST') {
      return originalFetch.apply(this, arguments);
    }
    const source = typeof init?.body === 'string' ? init.body : await new Request(request ? request.clone() : url,init).text();
    let body;
    try { body = JSON.parse(source); } catch { return originalFetch.apply(this,arguments); }
    if (!body || typeof body !== 'object' || Array.isArray(body)) return originalFetch.apply(this,arguments);
    const first = !chatFromUrl() && (!body.chat_id || body.parent_id == null || body.user_message?.parentId === null);
    const id = body.chat_id || chatFromUrl();
    const choice = memoryChoice(first ? '' : id);
    if (!await checkMemoryCapability()) {
      if (choice === false) throw new Error(label('Questo motore non può disattivare la memoria personale.','This engine cannot turn off personal memory.'));
      return originalFetch.apply(this,arguments);
    }
    const draft = first ? {choice,adopted:false} : null;
    if (draft) pendingDraft = draft;
    // With no explicit choice, preserve the account's host-side preference.
    if (choice !== null) body.earendel_personal_memory = choice;
    let response;
    try { response = await originalFetch.call(this,input,{...init,body:JSON.stringify(body)}); }
    catch (error) { if (pendingDraft === draft) pendingDraft = null; throw error; }
    if (draft && response.ok) {
      if (id) adoptDraft(draft,id);
      else if (response.headers.get('content-type')?.includes('application/json')) {
        const result = await response.clone().json().catch(() => null);
        if (result?.chat_id) adoptDraft(draft,result.chat_id);
      }
    } else if (id && response.ok && choice !== null) {
      savedMemory.set(id,choice);
      if (choice && memoryChoice(id) === choice) saveMemory(id,null);
    } else if (draft === pendingDraft) pendingDraft = null;
    return response;
  };
  function setMemory(enabled) {
    saveMemory(chatFromUrl(), enabled);
    refresh();
  }
  function memoryIndicator(plus) {
    let indicator = plus.parentElement.closest('[aria-haspopup]')?.nextElementSibling;
    if (!indicator?.classList.contains('ec-memory-indicator')) {
      indicator = document.createElement('button');
      indicator.type = 'button'; indicator.className = 'ec-memory-indicator group p-[0.375rem] flex shrink-0 items-center text-sm rounded-full transition-colors duration-300 max-w-full overflow-hidden text-sky-500 dark:text-sky-300 bg-sky-50 hover:bg-sky-100 dark:bg-sky-400/10 dark:hover:bg-sky-600/10 border border-sky-200/40 dark:border-sky-500/20'; indicator.innerHTML = memoryIcon;
      indicator.title = label('Memoria personale attiva · Disattiva per questa chat','Personal memory on · Turn off for this chat');
      indicator.setAttribute('aria-label',indicator.title);
      indicator.onclick = () => { setMemory(false); plus.focus(); };
      plus.closest('[aria-haspopup]')?.after(indicator);
    }
    readSavedMemory(chatFromUrl());
    indicator.hidden = !memorySupported || memoryEnabled() !== true;
  }
  function memoryMenuRow(menu) {
    let row = menu.querySelector('.ec-memory-row');
    if (!row) {
      row = document.createElement('button'); row.type = 'button'; row.className = 'ec-memory-row';
      row.setAttribute('role','menuitemcheckbox');
      row.innerHTML = memoryIcon;
      row.append(document.createTextNode(label('Memoria personale','Personal memory')));
      row.title = label('Usa e aggiorna la memoria personale in questa chat','Use and update personal memory in this chat');
      row.onclick = () => setMemory(!memoryEnabled());
      menu.append(row);
    }
    const enabled = memoryEnabled();
    row.disabled = !memorySupported || typeof enabled !== 'boolean';
    row.title = !memorySupported
      ? label('Questo motore non supporta la scelta per chat','This engine does not support per-chat memory')
      : typeof enabled !== 'boolean'
        ? label('Stato della memoria non disponibile. Riapri per riprovare.','Memory status unavailable. Reopen to retry.')
        : label('Usa e aggiorna la memoria personale in questa chat','Use and update personal memory in this chat');
    row.setAttribute('aria-checked',row.disabled ? 'mixed' : String(enabled));
  }
  let projectMenu;
  function showProjectMenu(button) {
    if (projectMenu?.matches(':popover-open')) { projectMenu.hidePopover(); return; }
    const menu = document.createElement('div');
    projectMenu = menu;
    menu.className = 'ec-project-list';
    menu.id = 'earendel-composer-projects';
    menu.setAttribute('role','dialog');
    menu.setAttribute('aria-label',label('Progetti','Projects'));
    menu.popover = 'auto';
    function option(id, name) {
      const row = document.createElement('button');
      row.type = 'button';
      row.textContent = name;
      row.onclick = () => { menu.hidePopover(); window.earendelComposerProjectSelection(id, name); };
      menu.append(row);
    }
    option('', label('Auto · Lascia decidere ad Arc','Auto · Let Arc choose'));
    const status = document.createElement('small');
    status.textContent = label('Caricamento progetti…','Loading projects…');
    menu.append(status);
    document.body.append(menu);
    menu.showPopover();
    const rect = button.getBoundingClientRect();
    const below = innerHeight - rect.bottom - 12;
    const down = below >= Math.min(220, rect.top);
    menu.style.left = Math.max(8, Math.min(rect.left, innerWidth - menu.offsetWidth - 8)) + 'px';
    menu.style[down ? 'top' : 'bottom'] = (down ? rect.bottom + 5 : innerHeight - rect.top + 5) + 'px';
    menu.style.maxHeight = Math.max(60, down ? below : rect.top - 12) + 'px';
    button.setAttribute('aria-expanded','true');
    menu.querySelector('button').focus({preventScroll:true});
    menu.addEventListener('keydown', event => {
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        menu.hidePopover();
        button.focus({preventScroll:true});
      }
    });
    menu.addEventListener('toggle', () => {
      if (!menu.matches(':popover-open')) { button.setAttribute('aria-expanded','false'); menu.remove(); }
    });
    const timer = setTimeout(() => { status.textContent = label('Elenco non disponibile. Riapri per riprovare.','List unavailable. Reopen to retry.'); },16000);
    const showRows = rows => {
      clearTimeout(timer);
      if (!menu.isConnected) return;
      if (rows.length) status.remove();
      else status.textContent = label('Nessun progetto disponibile','No projects available');
      rows.forEach(row => option(row.id,row.name));
    };
    window.webkit.messageHandlers.earendelComposerProject.postMessage({open:true}).then(showRows, () => {
      clearTimeout(timer);
      status.textContent = label('Elenco non disponibile. Riapri per riprovare.','List unavailable. Reopen to retry.');
    });
  }
  function anchorReasoningMenu() {
    const menu = document.getElementById('earendel-thinking-menu');
    const trigger = document.querySelector('#earendel-thinking .trigger');
    if (!trigger || !menu || menu.hidden) return;
    const rect = trigger.getBoundingClientRect();
    const below = Math.max(0, innerHeight - rect.bottom - 16);
    const above = Math.max(0, rect.top - 16);
    const height = menu.scrollHeight + menu.offsetHeight - menu.clientHeight;
    const down = height <= below || below >= above;
    const available = down ? below : above;
    const top = down ? rect.bottom + 8 : rect.top - 8 - Math.min(height, available);
    menu.style.setProperty('--ec-menu-top', top + 'px');
    menu.style.setProperty('--ec-menu-height', available + 'px');
    menu.classList.add('ec-anchored');
  }
  window.addEventListener('resize', schedule);
  document.addEventListener('scroll', schedule, true);
  document.addEventListener('click', schedule, true);
  function refresh() {
    anchorReasoningMenu();
    if (location.pathname !== path) { project = ownedPrefix = ''; path = location.pathname; }
    const box = document.getElementById('message-input-container');
    const form = box?.closest('form');
    if (!form) return;
    document.querySelector('#model-search-input')?.closest('div.z-40')?.classList.add('ec-popup');
    if (box.querySelector('[aria-expanded="true"]:is(#input-menu-button,#integration-menu-button),[aria-expanded="true"]:has(:is(#input-menu-button,#integration-menu-button))')) {
      for (const popup of document.querySelectorAll('[role="menu"] .app-dropdown-menu')) popup.classList.add('ec-popup');
    }

    if (!context) {
      context = document.createElement('div'); context.className = 'ec-context';
      device = document.createElement('div'); device.className = 'ec-device'; device.innerHTML = laptop + '<span></span>';
      const button = document.createElement('button'); button.type = 'button'; button.innerHTML = folder + '<span></span>' + icon('<path d="m6 9 6 6 6-6"/>');
      title = button.querySelector('span');
      button.setAttribute('aria-haspopup','dialog');
      button.setAttribute('aria-expanded','false');
      button.setAttribute('aria-controls','earendel-composer-projects');
      button.onclick = () => showProjectMenu(button);
      context.append(device,button);
    }
    const text = project || label('Auto · Progetto','Auto · Project');
    if (title.textContent !== text) title.textContent = text;
    title.parentNode.title = label('Auto lascia scegliere Arc. Scegli un progetto per usarlo nella richiesta.','Auto lets Arc choose. Select a project to use it in your request.');
    const deviceLabel = label('Questo Mac','This Mac');
    if (device.lastChild.textContent !== deviceLabel) device.lastChild.textContent = deviceLabel;
    if (box.dataset.composerLayout !== layout) box.dataset.composerLayout = layout;
    if (layout === 'A' && box.previousElementSibling !== context) box.before(context);
    if (layout === 'B' && box.nextElementSibling !== context) box.after(context);
    const hero = form.closest('.translate-y-6')?.querySelector('.w-fit.px-5.max-w-xl:has(.line-clamp-1)');
    if (hero) hero.classList.add('ec-model-heading');
    const plus = box.querySelector('#input-menu-button');
    if (!plus) return;
    memoryIndicator(plus);
    const expanded = plus.closest('[aria-haspopup]')?.getAttribute('aria-expanded') === 'true';
    if (!expanded) return;
    const popup = [...document.querySelectorAll('[role="menu"] .app-dropdown-menu.w-70')].find(m => m.offsetWidth);
    const menu = popup?.querySelector(':scope > .overflow-y-auto');
    if (!menu) return;
    if (!menu.classList.contains('ec-flat-list')) {
      menu.classList.add('ec-flat-list');checkMemoryCapability();readSavedMemory(chatFromUrl(),true);
    }
    memoryMenuRow(menu);
    const integration = box.querySelector('#integration-menu-button');
    const features = integration?.earendelFeatures;
    if (!features) return;
    function feature(key,caption,active,action) {
      let row = menu.querySelector('[data-ec-feature="'+key+'"]');
      if (active == null) { row?.remove(); return; }
      if (!row) {
        row = document.createElement('button'); row.type = 'button'; row.className = 'ec-feature-row';
        row.dataset.ecFeature=key; row.textContent=caption; row.setAttribute('aria-label',caption); menu.append(row);
      }
      if (typeof active === 'boolean') {
        row.setAttribute('role','menuitemcheckbox');row.setAttribute('aria-checked',String(active));
        row.onclick = () => { action(); schedule(); };
      } else {
        row.setAttribute('role','menuitem');row.setAttribute('aria-haspopup','menu');
        row.onclick = () => { plus.closest('[aria-haspopup]').click(); requestAnimationFrame(action); };
      }
    }
    feature('web',label('Ricerca web','Web Search'),features.web,()=>features.toggleWeb());
    feature('code',label('Interprete di codice','Code Interpreter'),features.code,()=>features.toggleCode());
    feature('image',label('Generazione immagini','Image generation'),features.image,()=>features.toggleImage());
    feature('tools',label('Strumenti','Tools'),features.tools ? 'menu' : null,()=>features.open('tools'));
    feature('skills',label('Skill','Skills'),features.skills ? 'menu' : null,()=>features.open('skills'));
    feature('filters',label('Altre integrazioni','Other integrations'),features.filters ? 'menu' : null,()=>features.open(''));
  }
  window.earendelComposerLayout = value => { layout = value === 'A' ? 'A':'B'; refresh(); };
  window.earendelComposerLabel = value => { project = value || ''; refresh(); };
  window.earendelComposerProjectSelection = (id,name) => {
    const input = document.getElementById('chat-input');
    if (!input) return;
    const prefix = id ? label('Nel progetto ','In project ') + id + ': ' : '';
    input.focus();
    if (input.isContentEditable) {
      const first = document.createTreeWalker(input,NodeFilter.SHOW_TEXT).nextNode();
      const range = document.createRange();
      if (first) { range.setStart(first,0); range.setEnd(first,ownedPrefix && first.data.startsWith(ownedPrefix) ? ownedPrefix.length:0); }
      else {range.selectNodeContents(input.firstElementChild || input);range.collapse(true);}
      const selection = getSelection(); selection.removeAllRanges();selection.addRange(range);
      if (prefix) document.execCommand('insertText',false,prefix);
      else if (!range.collapsed) document.execCommand('delete');
      selection.collapseToEnd();
    } else if (typeof input.value === 'string') {
      input.setRangeText(prefix,0,ownedPrefix && input.value.startsWith(ownedPrefix) ? ownedPrefix.length : 0,'end');
      input.dispatchEvent(new Event('input',{bubbles:true}));
    } else return;
    project = id ? name || id : ''; ownedPrefix = prefix;refresh();
  };
  function checkDraft() {
    if (!ownedPrefix) return;
    const draft = document.getElementById('chat-input');
    if (draft && !(draft.value ?? draft.textContent).startsWith(ownedPrefix)) {project=ownedPrefix='';}
  }
  let pending=false;
  function schedule(){if(pending)return;pending=true;requestAnimationFrame(()=>{pending=false;checkDraft();refresh();});}
  new MutationObserver(schedule).observe(document.body,{childList:true,subtree:true,characterData:true});
  document.addEventListener('input',schedule);
  refresh();
})();
