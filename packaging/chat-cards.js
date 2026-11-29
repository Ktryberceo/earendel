// Arc's questions and approvals as cards inside the chat (founder request 2026-11-05; ChatCards.swift).
// This script runs in its own JavaScript world (WKContentWorld "earendel-cards"): it sees the page
// but not the page's scripts, and only it can reach the app's handler. Each card is drawn in a closed
// shadow root, so nothing on the page can read or change its buttons. Only real clicks and keys
// (event.isTrusted) answer; the app checks the answer against the requests still pending and sends
// it to the host itself. The script never calls the host.
(function () {
  if (typeof window === 'undefined') return;

  // Which cards belong where: the chat on screen gets its own cards, and those with no chat (a
  // request the host could not place); the others are counted on the line above the composer.
  function model(payload, chat) {
    var cards = (payload && payload.cards) || [];
    var closed = (payload && payload.closed) || [];
    var titles = (payload && payload.titles) || {};
    var here = cards.filter(function (c) { return !c.chat || c.chat === chat; });
    var away = cards.filter(function (c) { return c.chat && c.chat !== chat; });
    var lines = chat ? closed.filter(function (l) { return l.chat === chat; }) : [];
    var elsewhere = null;
    if (away.length) {
      var first = away[0].chat;
      elsewhere = {chat: first, count: away.length, title: titles[first] || ''};
    }
    return {here: here, lines: lines, elsewhere: elsewhere};
  }

  // The banner's words: with the chat's title when known, and the count when more than one.
  function elsewhereText(words, elsewhere) {
    var text = elsewhere.title ? words.elsewhereTitled.split('{{title}}').join(elsewhere.title) : words.elsewhere;
    if (elsewhere.count > 1) text += ' ' + words.count.split('{{count}}').join(String(elsewhere.count));
    return text;
  }

  // A key pressed on a question's card: 1, 2, 3 choose that option (button 0 is «Decidi tu»).
  function keyChoice(card, key) {
    if (!card || card.kind !== 'question' || !/^[1-9]$/.test(key)) return null;
    var button = Number(key);
    return button < (card.buttons || []).length ? button : null;
  }

  // How a card's controls stand (audit 2026-11-29: no dead card, no blind timer). The app says the
  // truth in the payload: `state` "sending" while the answer travels, "confirming" while the app asks
  // again about a card gone from the host's list, "failed" with `error` when the
  // host did not settle it, and `ack`, the number of the click it took. A click the app has not
  // acknowledged yet keeps the controls off for at most CLICK_MS; past that the message never
  // reached the app, and the card says so and can be answered again.
  var CLICK_MS = 5000;
  function controls(card, click, now, words) {
    words = words || {};
    if (card.state === 'sending') return {disabled: true, text: words.sending || '', tone: ''};
    // Gone from the host's list while the answer was unsettled: the app asks again on its own and
    // no click could be taken, so the card is off with the app's words until the host settles it.
    if (card.state === 'confirming') return {disabled: true, text: words.confirming || words.sending || '', tone: ''};
    if (click && click.seq && card.ack !== click.seq) {
      if (now - click.at < CLICK_MS) return {disabled: true, text: words.sending || '', tone: ''};
      return {disabled: false, text: words.notTaken || '', tone: 'bad'};
    }
    if (card.state === 'failed') return {disabled: false, text: card.error || '', tone: 'bad'};
    return {disabled: false, text: '', tone: ''};
  }

  window.__earendelCardsModel = {model: model, elsewhereText: elsewhereText, keyChoice: keyChoice, controls: controls, CLICK_MS: CLICK_MS};
  if (typeof document === 'undefined' || !document.createElement) return;

  var CSS = [
    ':host{all:initial;display:block;margin:10px 0 14px;font:14px/1.45 -apple-system,BlinkMacSystemFont,"SF Pro Text","Helvetica Neue",sans-serif;',
    '--fg:#081321;--muted:#5b6b78;--line:rgba(8,19,33,.10);--card:#fff;--head:#f2f5f7;--accent:#1f5f7a;--onacc:#fff;--soft:rgba(31,95,122,.08);',
    '--ok:#166b2e;--okbg:rgba(26,127,55,.09);--bad:#b3261e;--badbg:rgba(179,38,30,.08);--warn:#8a5a00;--warnbg:rgba(173,110,0,.10);color:var(--fg)}',
    ':host([data-dark]){--fg:#f2f5f7;--muted:#9fb3c0;--line:rgba(199,230,243,.14);--card:#0f2236;--head:#0b1a2b;--accent:#c7e6f3;--onacc:#081321;',
    '--soft:rgba(199,230,243,.08);--ok:#7fd49a;--okbg:rgba(127,212,154,.10);--bad:#ff8a80;--badbg:rgba(255,138,128,.10);--warn:#f2c46b;--warnbg:rgba(255,196,0,.10)}',
    ':host([data-banner]){margin:0 0 8px}',
    '.card{border:1px solid color-mix(in srgb,var(--accent) 55%,transparent);border-radius:12px;background:var(--card);overflow:hidden;box-shadow:0 0 0 3px var(--soft);margin-bottom:10px}',
    '.head{display:flex;align-items:center;gap:8px;padding:9px 14px;background:var(--head);border-bottom:1px solid var(--line);font-size:12.5px}',
    '.head b{font-weight:600}.left{margin-left:auto;color:var(--muted);font-variant-numeric:tabular-nums}',
    '.dot{width:8px;height:8px;border-radius:50%;background:var(--accent);flex:none}',
    '.body{padding:12px 14px 14px}.q{font-size:15px;font-weight:500;margin-bottom:12px;white-space:pre-wrap;overflow-wrap:anywhere}',
    '.code{font:12.5px/1.5 ui-monospace,"SF Mono",Menlo,monospace;background:var(--head);border:1px solid var(--line);border-radius:8px;padding:9px 11px;margin:0 0 8px;white-space:pre-wrap;overflow-wrap:anywhere;max-height:220px;overflow:auto}',
    '.note{color:var(--muted);font-size:13px;margin-bottom:12px}',
    '.opts{display:flex;flex-direction:column;gap:6px}',
    'button{font:inherit;color:var(--fg);cursor:pointer}',
    '.opt{display:flex;align-items:center;gap:10px;width:100%;text-align:left;background:transparent;border:1px solid var(--line);border-radius:9px;padding:8px 12px}',
    '.opt:hover,.opt:focus-visible{border-color:var(--accent);background:var(--soft);outline:none}',
    '.k{font:500 11px/1 ui-monospace,"SF Mono",monospace;color:var(--muted);border:1px solid var(--line);border-radius:4px;padding:3px 5px}',
    '.free{display:flex;gap:6px;margin-top:10px}',
    '.free input{flex:1;font:inherit;color:var(--fg);background:transparent;border:1px solid var(--line);border-radius:9px;padding:8px 12px;outline:none}',
    '.free input:focus{border-color:var(--accent)}',
    '.btn{font:500 13px/1 -apple-system,sans-serif;border-radius:8px;padding:8px 13px;border:1px solid var(--line);background:transparent;white-space:nowrap}',
    '.btn.primary{background:var(--accent);color:var(--onacc);border-color:var(--accent)}',
    '.btn.safe{border-color:var(--accent);box-shadow:0 0 0 3px var(--soft)}',
    '.btn:focus-visible{outline:2px solid var(--accent);outline-offset:2px}',
    '.link{border:0;background:transparent;color:var(--accent);padding:4px}',
    '.foot{display:flex;align-items:center;gap:8px;margin-top:12px;color:var(--muted);font-size:12.5px}.sp{flex:1}',
    '.actions{display:flex;gap:8px;flex-wrap:wrap}',
    'button:disabled,input:disabled{opacity:.55;cursor:default}',
    '.status{margin-top:10px;font-size:12.5px;color:var(--muted);white-space:pre-wrap}.status:empty{display:none}.status.bad{color:var(--bad)}',
    '.line{display:flex;align-items:center;gap:8px;padding:8px 14px;font-size:13px;border:1px solid var(--line);border-radius:12px;background:var(--card);margin-bottom:8px}',
    '.line .text{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}',
    '.pill{font-size:12px;padding:2px 8px;border-radius:999px;white-space:nowrap}',
    '.ok{color:var(--ok);background:var(--okbg)}.bad{color:var(--bad);background:var(--badbg)}.warn{color:var(--warn);background:var(--warnbg)}',
    '.time{margin-left:auto;color:var(--muted);font-size:12px;white-space:nowrap}',
    '.banner{display:flex;align-items:center;gap:10px;padding:8px 12px;border-radius:10px;background:var(--soft);border:1px solid color-mix(in srgb,var(--accent) 35%,transparent);font-size:13px}',
    '.banner .open{margin-left:auto;color:var(--accent);font-weight:500;border:0;background:transparent;padding:2px 4px}'
  ].join('');

  var payload = {cards: [], closed: [], titles: {}, words: {}};
  var box = null;      // the cards under the last message: {host, root, list, lines}
  var banner = null;   // the line above the composer: {host, root, text, chat}
  var drawn = {};      // card id → {element, left, status, card, click: {seq, at}}
  var clicks = 0;      // the number of the last click sent to the app
  var linesKey = '';
  var shownChat = null;

  function chatId() {
    var match = /^\/c\/([A-Za-z0-9_-]+)/.exec(location.pathname || '');
    return match ? match[1] : null;
  }

  function post(message) {
    try { window.webkit.messageHandlers.earendelCard.postMessage(message); } catch (e) {}
  }

  function node(tag, className, text) {
    var element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined && text !== null) element.textContent = String(text);
    return element;
  }

  function shadowHost(id) {
    var host = document.createElement('div');
    host.id = id;
    var root = host.attachShadow({mode: 'closed'});
    root.appendChild(node('style', '', CSS));
    return {host: host, root: root};
  }

  function dark() { return document.documentElement.classList.contains('dark'); }
  function paintTheme(host) {
    if (dark()) host.setAttribute('data-dark', '');
    else host.removeAttribute('data-dark');
  }

  // The controls follow controls(): off while the answer travels, back with the app's word on what
  // went wrong; the app's payload closes the card when the host took the answer.
  function paintControls(entry) {
    var now = controls(entry.card, entry.click, Date.now(), payload.words);
    entry.element.querySelectorAll('button,input').forEach(function (c) { c.disabled = now.disabled; });
    entry.status.textContent = now.text;
    entry.status.className = 'status' + (now.tone ? ' ' + now.tone : '');
  }

  function answer(entry, message) {
    if (controls(entry.card, entry.click, Date.now(), payload.words).disabled) return;
    clicks += 1;
    entry.click = {seq: clicks, at: Date.now()};
    message.id = entry.card.id;
    message.seq = clicks;
    paintControls(entry);
    post(message);
  }

  function trusted(event) { return event && event.isTrusted === true; }

  function build(card) {
    var entry = {card: card, click: null};
    var element = node('div', 'card');
    element.setAttribute('role', 'group');
    element.setAttribute('aria-label', card.title);
    var head = node('div', 'head');
    head.appendChild(node('span', 'dot'));
    head.appendChild(node('b', '', card.title));
    entry.left = node('span', 'left', card.left || '');
    head.appendChild(entry.left);
    element.appendChild(head);
    var body = node('div', 'body');
    var buttons = card.buttons || [];
    if (card.kind === 'question') {
      body.appendChild(node('div', 'q', card.body));
      var opts = node('div', 'opts');
      buttons.slice(1).forEach(function (label, i) {
        var option = node('button', 'opt');
        option.type = 'button';
        option.setAttribute('aria-label', label);  // read as the option, not «1 option»
        option.appendChild(node('span', 'k', String(i + 1)));
        option.appendChild(node('span', '', label));
        option.addEventListener('click', function (event) { if (trusted(event)) answer(entry, {button: i + 1}); });
        opts.appendChild(option);
      });
      body.appendChild(opts);
      if (card.free) {
        var free = node('div', 'free');
        var input = node('input');
        input.type = 'text';
        input.maxLength = 500;
        input.placeholder = payload.words.placeholder || '';
        input.setAttribute('aria-label', payload.words.placeholder || '');
        var send = node('button', 'btn', payload.words.send || '');
        send.type = 'button';
        var submit = function (event) {
          if (!trusted(event) || !input.value.trim()) return;
          answer(entry, {text: input.value.trim()});
        };
        send.addEventListener('click', submit);
        input.addEventListener('keydown', function (event) {
          event.stopPropagation();  // the chat's own shortcuts stay out of the field
          if (event.key === 'Enter' && !event.isComposing) { event.preventDefault(); submit(event); }
        });
        free.appendChild(input);
        free.appendChild(send);
        body.appendChild(free);
      }
      var foot = node('div', 'foot');
      foot.appendChild(node('span', '', card.note));
      foot.appendChild(node('span', 'sp'));
      var arc = node('button', 'link', buttons[0]);
      arc.type = 'button';
      arc.addEventListener('click', function (event) { if (trusted(event)) answer(entry, {button: 0}); });
      foot.appendChild(arc);
      body.appendChild(foot);
      element.addEventListener('keydown', function (event) {
        if (!trusted(event) || (event.target && event.target.tagName === 'INPUT')) return;
        var button = keyChoice(card, event.key);
        if (button !== null) { event.preventDefault(); answer(entry, {button: button}); }
      });
    } else {
      body.appendChild(node('div', 'code', card.body));
      body.appendChild(node('div', 'note', card.note));
      var actions = node('div', 'actions');
      buttons.forEach(function (label, i) {
        var b = node('button', 'btn' + (i === 0 ? ' safe' : i === 1 ? ' primary' : ''), label);
        b.type = 'button';
        b.addEventListener('click', function (event) { if (trusted(event)) answer(entry, {button: i}); });
        actions.appendChild(b);
      });
      body.appendChild(actions);
    }
    entry.status = node('div', 'status');
    entry.status.setAttribute('role', 'status');
    body.appendChild(entry.status);
    element.appendChild(body);
    entry.element = element;
    return entry;
  }

  function line(row) {
    var element = node('div', 'line');
    element.appendChild(node('span', 'pill ' + (row.tone === 'bad' ? 'bad' : row.tone === 'ok' ? 'ok' : 'warn'), row.badge));
    var text = node('span', 'text', row.text);
    text.title = row.text || '';
    element.appendChild(text);
    element.appendChild(node('span', 'time', row.time || ''));
    return element;
  }

  // Where the cards go: right after the chat's last message, else above the composer.
  function place(host) {
    // Open WebUI's messages are "message-<id>"; the composer's "message-input-container" is not one.
    var messages = Array.prototype.filter.call(document.querySelectorAll('[id^="message-"]'), function (m) {
      return /^message-[\w-]+$/.test(m.id) && m.id !== 'message-input-container' && !m.closest('#message-input-container');
    });
    var last = messages[messages.length - 1];
    if (last && last.parentElement) {
      if (host.previousElementSibling !== last || host.parentElement !== last.parentElement) last.parentElement.insertBefore(host, last.nextSibling);
      return true;
    }
    var composer = document.getElementById('message-input-container');
    if (composer && composer.parentElement) {
      if (host.nextElementSibling !== composer) composer.parentElement.insertBefore(host, composer);
      return true;
    }
    return false;
  }

  function render() {
    var chat = chatId();
    if (chat !== shownChat) {
      shownChat = chat;
      drawn = {};
      linesKey = '';
      if (box) box.host.remove();
      box = null;
    }
    var m = model(payload, chat);
    if (!box) {
      var made = shadowHost('earendel-cards');
      box = {host: made.host, root: made.root, lines: node('div'), list: node('div')};
      box.root.appendChild(box.lines);
      box.root.appendChild(box.list);
    }
    paintTheme(box.host);
    // Closed lines, redrawn only when they change.
    var key = JSON.stringify(m.lines);
    if (key !== linesKey) {
      linesKey = key;
      box.lines.textContent = '';
      m.lines.forEach(function (row) { box.lines.appendChild(line(row)); });
    }
    // Pending cards: built once each (a typed answer and the focus survive), their time updated.
    var ids = {};
    var fresh = [];
    m.here.forEach(function (card) {
      ids[card.id] = true;
      var entry = drawn[card.id];
      if (!entry) {
        entry = drawn[card.id] = build(card);
        fresh.push(entry);
      }
      entry.left.textContent = card.left || '';
      entry.card = card;
      paintControls(entry);
      if (entry.element.parentNode !== box.list) box.list.appendChild(entry.element);
    });
    Object.keys(drawn).forEach(function (id) {
      if (!ids[id]) { drawn[id].element.remove(); delete drawn[id]; }
    });
    var any = m.here.length || m.lines.length;
    if (any) {
      if (place(box.host) && fresh.length) {
        box.host.scrollIntoView({block: 'nearest', behavior: 'smooth'});
        // A new approval takes the focus on Nega, unless the person is typing somewhere.
        var active = document.activeElement;
        var idle = !active || active === document.body || active === document.documentElement;
        var approval = fresh.filter(function (e) { return e.card.kind !== 'question'; })[0];
        if (idle && approval) {
          var safe = approval.element.querySelector('.btn.safe');
          if (safe) safe.focus({preventScroll: true});
        }
      }
    } else if (box.host.parentElement) {
      box.host.remove();
    }
    renderBanner(m.elsewhere);
  }

  function renderBanner(elsewhere) {
    if (!elsewhere) {
      if (banner) banner.host.remove();
      return;
    }
    if (!banner) {
      var made = shadowHost('earendel-cards-elsewhere');
      made.host.setAttribute('data-banner', '');
      var row = node('div', 'banner');
      row.appendChild(node('span', 'dot'));
      var text = node('span', '');
      row.appendChild(text);
      var open = node('button', 'open', payload.words.open || '');
      open.type = 'button';
      open.addEventListener('click', function (event) {
        if (trusted(event) && banner && banner.chat) post({open: banner.chat});
      });
      row.appendChild(open);
      made.root.appendChild(row);
      banner = {host: made.host, root: made.root, text: text, chat: null, open: open};
    }
    paintTheme(banner.host);
    banner.chat = elsewhere.chat;
    banner.text.textContent = elsewhereText(payload.words, elsewhere);
    banner.open.textContent = payload.words.open || '';
    var composer = document.getElementById('message-input-container');
    if (composer && composer.parentElement && banner.host.nextElementSibling !== composer) composer.parentElement.insertBefore(banner.host, composer);
  }

  window.__earendelCards = function (next) {
    if (!next || typeof next !== 'object') return;
    payload = {cards: next.cards || [], closed: next.closed || [], titles: next.titles || {}, words: next.words || {}};
    render();
  };

  // Open WebUI redraws its message list: put the cards back where they belong.
  setInterval(render, 700);
})();
