// Puts Scarica next to a file in the chat. Open WebUI loads this file.
(function () {
  var cache = { id: "", files: [], at: 0 };
  var previewRequest = 0;

  function chatId() {
    var match = location.pathname.match(/\/c\/([^/]+)/);
    return match ? match[1] : "";
  }

  function filesOf(chat) {
    var messages = (((chat || {}).chat || {}).history || {}).messages || {};
    var found = [];
    Object.keys(messages).forEach(function (key) {
      var files = messages[key] && messages[key].files;
      if (!files) return;
      files.forEach(function (file) {
        if (file && file.type === "file" && file.id && file.name) {
          found.push(Object.assign({}, file, { messageId: key }));
        }
      });
    });
    return found;
  }

  function loadFiles() {
    var id = chatId();
    if (!id) return Promise.resolve([]);
    var now = Date.now();
    // A completed attachment must be discoverable on the next UI refresh.
    // Keeping an empty result for 30 s hid verified files after processing.
    if (cache.id === id && now - cache.at < 4000) return Promise.resolve(cache.files);
    return fetch("/api/v1/chats/" + id, { credentials: "include" })
      .then(function (response) {
        if (!response.ok) return [];
        return response.json();
      })
      .then(function (chat) {
        var files = filesOf(chat);
        cache = { id: id, files: files, at: Date.now() };
        return files;
      })
      .catch(function () {
        return [];
      });
  }

  function scarica(file) {
    var link = document.createElement("a");
    link.className = "earendel-scarica";
    link.dataset.fileId = file.id;
    link.href = "/api/v1/files/" + file.id + "/content?attachment=true";
    link.setAttribute("download", file.name);
    link.textContent = "Scarica";
    link.title = "Scarica " + file.name;
    link.style.cssText = [
      "display:inline-flex",
      // In a flex column (the attachment above a person's message) a link is stretched to the
      // whole width: rc1 trial row 31 showed a full-width "Scarica" bar. It keeps its own size.
      "align-self:flex-start",
      "width:max-content",
      "align-items:center",
      "margin:0 0 0 8px",
      "padding:4px 10px",
      "border:1px solid currentColor",
      "border-radius:999px",
      "font:600 14px/1 system-ui,sans-serif",
      "text-decoration:none",
      "white-space:nowrap",
      "cursor:pointer",
    ].join(";");
    link.addEventListener("click", function (event) {
      event.stopPropagation();
    });
    return link;
  }

  function place(node, file) {
    // Equal names in different turns/branches are different artifacts. Bind
    // the control to the saved message, never to filename alone.
    var message = node.closest('[id^="message-"]');
    if (!message || message.id !== "message-" + file.messageId) return;
    var text = node.textContent || "";
    if (!text.includes(file.name) || text.length > file.name.length + 48) return;
    if (node.classList.contains("earendel-scarica")) return;
    if (node.tagName === "BUTTON" && /\.txt$/i.test(file.name)) {
      // The pinned upstream opens a text card from indexed data.content, which
      // is absent for an owned writer attachment. Read its real bytes instead.
      node.dataset.earendelPreviewId = file.id;
      node.dataset.earendelPreviewName = file.name;
    }
    var host = node.tagName === "BUTTON" && node.parentElement ? node.parentElement : node;
    var next = host.nextElementSibling;
    if (next && next.classList.contains("earendel-scarica") && next.dataset.fileId === file.id) return;
    host.insertAdjacentElement("afterend", scarica(file));
  }

  function attach(files) {
    if (!files.length) return;
    var nodes = document.querySelectorAll("button, a[href='#']");
    files.forEach(function (file) {
      nodes.forEach(function (node) {
        place(node, file);
      });
    });
  }

  var timer = 0;
  function start() {
    if (!document.body) return;
    refresh();
    timer = setInterval(refresh, 5000);
    document.addEventListener("click", openInstead, true);
  }
  function refresh() {
    loadFiles().then(attach);
  }

  function fileTarget(node) {
    if (!node || !node.closest) return null;
    var card = node.closest("button[data-earendel-preview-id]");
    if (card) return {
      url: "/api/v1/files/" + encodeURIComponent(card.dataset.earendelPreviewId) + "/content",
      name: card.dataset.earendelPreviewName,
    };
    var link = node.closest("a");
    if (!link || link.classList.contains("earendel-scarica")) return null;
    var href = link.getAttribute("href") || "";
    if (href.indexOf("/api/v1/files/") === -1 || href.indexOf("/content") === -1) return null;
    if (href.indexOf("attachment=true") !== -1 || link.hasAttribute("download")) return null;
    return { url: link.href, name: (link.textContent || "File").trim() };
  }

  function openInstead(event) {
    var target = fileTarget(event.target);
    if (!target) return;
    event.preventDefault();
    event.stopPropagation();
    showFile(target.url, target.name);
  }

  function showFile(url, name) {
    var pane = document.getElementById("earendel-file");
    if (!pane) {
      pane = document.createElement("aside");
      pane.id = "earendel-file";
      pane.style.cssText = [
        "position:fixed",
        "top:0",
        "right:0",
        "bottom:0",
        "width:min(440px,42vw)",
        "z-index:10000",
        "display:flex",
        "flex-direction:column",
        "background:#1c1c1e",
        "color:#f5f5f7",
        "border-left:1px solid rgba(255,255,255,.14)",
      ].join(";");
      var bar = document.createElement("div");
      bar.style.cssText = "display:flex;align-items:center;gap:12px;padding:12px 14px;border-bottom:1px solid rgba(255,255,255,.08)";
      var title = document.createElement("div");
      title.id = "earendel-file-name";
      title.style.cssText = "flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font:600 15px/1.3 system-ui,sans-serif";
      var close = document.createElement("button");
      close.type = "button";
      close.textContent = "Chiudi";
      close.style.cssText = "border:1px solid currentColor;background:transparent;color:inherit;border-radius:999px;padding:6px 12px;cursor:pointer;font:600 14px system-ui,sans-serif";
      close.addEventListener("click", function () {
        previewRequest += 1;
        pane.remove();
      });
      var body = document.createElement("div");
      body.id = "earendel-file-body";
      body.style.cssText = "flex:1;overflow:auto;padding:16px 18px;white-space:pre-wrap;font:16px/1.5 ui-monospace,monospace";
      bar.appendChild(title);
      bar.appendChild(close);
      pane.appendChild(bar);
      pane.appendChild(body);
      document.body.appendChild(pane);
    }
    document.getElementById("earendel-file-name").textContent = name || "File";
    var body = document.getElementById("earendel-file-body");
    var request = ++previewRequest;
    function current() {
      return request === previewRequest && document.getElementById("earendel-file-body") === body;
    }
    body.textContent = "";
    fetch(url, { credentials: "include" })
      .then(function (response) {
        if (!current()) return;
        if (!response.ok) throw new Error("file");
        var type = response.headers.get("content-type") || "";
        if (type.indexOf("image/") === 0) {
          return response.blob().then(function (blob) {
            if (!current()) return;
            var image = document.createElement("img");
            image.alt = name || "";
            image.src = URL.createObjectURL(blob);
            image.style.maxWidth = "100%";
            body.appendChild(image);
          });
        }
        return response.text().then(function (text) {
          if (current()) body.textContent = text;
        });
      })
      .catch(function () {
        if (current()) body.textContent = "Non sono riuscito ad aprire il file.";
      });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();

(function () {
  fetch("/earendel/task-loop", { credentials: "same-origin" })
    .then(function (response) {
      if (!response.ok) clicker();
    })
    .catch(function () {
      clicker();
    });

  function clicker() {
  var counts = {};
  var lastClick = 0;
  var limit = 6;

  function prose(container) {
    var text = "";
    var blocks = container.querySelectorAll(".markdown-prose");
    for (var i = 0; i < blocks.length; i++) {
      if (blocks[i].closest("details")) continue;
      text += " " + (blocks[i].innerText || "");
    }
    return text.replace(/\s+/g, " ").trim();
  }

  function questionKey() {
    var bubbles = document.querySelectorAll(".chat-user");
    var last = bubbles[bubbles.length - 1];
    var text = last ? (last.innerText || "").replace(/\s+/g, " ").trim() : location.pathname;
    return location.pathname + "|" + text.slice(0, 180);
  }

  setInterval(function () {
    var button = document.getElementById("continue-response-button");
    if (!button) return;
    var boxes = document.querySelectorAll("#response-content-container");
    var last = boxes[boxes.length - 1];
    if (!last) return;
    var raw = (last.innerText || "").replace(/\s+/g, " ");
    if (raw.indexOf("search_web") === -1 && raw.indexOf("write_file") === -1) return;
    if (prose(last).length > 24) return;
    var key = questionKey();
    var used = counts[key] || 0;
    if (used >= limit) return;
    var now = Date.now();
    if (now - lastClick < 4000) return;
    counts[key] = used + 1;
    lastClick = now;
    button.click();
  }, 1200);
  }
})();

// "Progetto" mode: the next messages go to the developer job, with no interpretation.
// The choice is the person's; the task module reads it from X-Earendel-Project.
(function () {
  var KEY = "earendel-project-mode";
  function on() {
    try { return localStorage.getItem(KEY) === "1"; } catch (error) { return false; }
  }
  function set(value) {
    try { localStorage.setItem(KEY, value ? "1" : "0"); } catch (error) { /* stays off */ }
    paint();
  }

  var original = window.fetch;
  window.fetch = function (input, init) {
    if (on()) {
      var url = new URL(input instanceof Request ? input.url : input, location.href);
      var method = String((init && init.method) || (input instanceof Request ? input.method : "GET")).toUpperCase();
      if (url.origin === location.origin && method === "POST" && /\/chat\/completions$/.test(url.pathname)) {
        var request = new Request(input, init);
        var headers = new Headers(request.headers);
        headers.set("X-Earendel-Project", "1");
        return original.call(this, new Request(request, { headers: headers }));
      }
    }
    return original.apply(this, arguments);
  };

  var row = null;
  var button = null;
  var hint = null;
  function build() {
    row = document.createElement("div");
    row.id = "earendel-project-row";
    row.style.cssText = "display:flex;align-items:center;gap:8px;padding:6px 10px 0;font:500 13px/1.3 system-ui,sans-serif";
    button = document.createElement("button");
    button.type = "button";
    button.id = "earendel-project-toggle";
    button.textContent = "Progetto";
    button.addEventListener("click", function (event) {
      event.preventDefault();
      event.stopPropagation();
      set(!on());
    });
    hint = document.createElement("span");
    hint.style.cssText = "opacity:.75";
    row.appendChild(button);
    row.appendChild(hint);
  }
  function paint() {
    if (!button) return;
    var active = on();
    button.setAttribute("aria-pressed", active ? "true" : "false");
    button.title = active ? "Disattiva: Arc torna a scegliere il percorso" : "Attiva: i messaggi avviano il lavoro sul progetto";
    button.style.cssText = [
      "border:1px solid " + (active ? "#1f5f7a" : "currentColor"),
      "background:" + (active ? "#1f5f7a" : "transparent"),
      "color:" + (active ? "#fff" : "inherit"),
      "border-radius:999px",
      "padding:3px 10px",
      "cursor:pointer",
      "font:600 13px/1.2 system-ui,sans-serif",
      "opacity:" + (active ? "1" : ".8"),
    ].join(";");
    hint.textContent = active
      ? "Attivo: il messaggio va al lavoro sul progetto (build e test)."
      : "";
  }
  function ensure() {
    var container = document.getElementById("message-input-container");
    if (!container) return;
    if (!row) build();
    if (row.parentElement !== container) {
      container.insertBefore(row, container.firstChild);
      paint();
    }
  }
  setInterval(ensure, 1000);
  if (document.readyState !== "loading") ensure();
  else document.addEventListener("DOMContentLoaded", ensure);
})();

// Status stack above the composer (design docs/design/journal-and-workspace-ui.md §3.3): only while
// this chat's turn runs, docked in the page flow (never floating), with the goal, the requirements
// ticked by the host's checks, and the current step. The host computes it all
// (/earendel/sessions/<chat>/stack); this only draws. A thin ridge folds it; the choice is per chat.
// Also: a long reasoning or step block scrolls inside itself (S4 defect 4).
(function () {
  var FOLD = "earendel-stack-folded:";
  var box = null;
  var shown = "";
  var pending = false;

  function chatId() {
    var match = String(location.pathname || "").match(/^\/c\/([A-Za-z0-9-]{1,64})/);
    return match ? match[1] : "";
  }
  function stored(key) {
    try { return localStorage.getItem(key); } catch (error) { return null; }
  }
  function folded(id) { return stored(FOLD + id) === "1"; }
  function advanced() { return stored("earendel-view-mode") === "advanced"; }

  function style() {
    if (!document.head && !document.documentElement) return;
    if (document.getElementById("earendel-stack-style")) return;
    var css = document.createElement("style");
    css.id = "earendel-stack-style";
    css.textContent = [
      "[id^='message-'] button[aria-expanded='true'] + div{max-height:min(45vh,32rem);overflow-y:auto;overscroll-behavior:contain}",
      "#earendel-stack{--fg:#1d1d1f;--muted:rgba(60,60,67,.62);--line:rgba(0,0,0,.09);--surface:rgba(246,246,248,.92);--ok:#248a3d;--bad:#d70015;--accent:#1f5f7a;",
      "margin:0 6px;border:1px solid var(--line);border-radius:14px;background:var(--surface);color:var(--fg);font:14px/1.4 system-ui,sans-serif;overflow:hidden}",
      "html.dark #earendel-stack{--fg:#f2f2f7;--muted:rgba(235,235,245,.6);--line:rgba(255,255,255,.1);--surface:rgba(28,28,30,.92);--ok:#30d158;--bad:#ff453a;--accent:#c7e6f3}",
      "#earendel-stack .ridge{display:block;width:100%;height:12px;border:0;padding:0;background:transparent;cursor:pointer}",
      "#earendel-stack .ridge::after{content:'';display:block;width:36px;height:3px;margin:4px auto 0;border-radius:2px;background:var(--line)}",
      "#earendel-stack .section{padding:2px 14px 8px}",
      "#earendel-stack .label{font:600 11px/1.6 system-ui,sans-serif;letter-spacing:.12em;color:var(--muted)}",
      "#earendel-stack .goal{font-weight:500}",
      "#earendel-stack ul{list-style:none;margin:2px 0 0;padding:0;max-height:24vh;overflow-y:auto}",
      "#earendel-stack li{display:flex;gap:8px;align-items:flex-start;padding:2px 0}",
      "#earendel-stack li svg{flex:none;margin-top:3px}",
      "#earendel-stack .now{display:flex;gap:8px;align-items:baseline}",
      "#earendel-stack .agents{margin-left:auto;color:var(--accent);font-weight:500;text-decoration:none;white-space:nowrap}",
      "#earendel-stack .agents:hover,#earendel-stack .agents:focus-visible{text-decoration:underline}",
      "#earendel-stack .detail{color:var(--muted);font-size:13px}",
    ].join("\n");
    var parent = document.head || document.documentElement;
    if (parent) parent.appendChild(css);
  }

  // Marks drawn as shapes, not characters: pending ring, ok tick, failed cross, plain bullet.
  function mark(state) {
    var ns = "http://www.w3.org/2000/svg";
    var svg = document.createElementNS(ns, "svg");
    svg.setAttribute("width", "12");
    svg.setAttribute("height", "12");
    svg.setAttribute("viewBox", "0 0 12 12");
    svg.setAttribute("aria-hidden", "true");
    function add(tag, attributes) {
      var shape = document.createElementNS(ns, tag);
      Object.keys(attributes).forEach(function (key) { shape.setAttribute(key, attributes[key]); });
      svg.appendChild(shape);
    }
    if (state === "ok") {
      add("circle", { cx: 6, cy: 6, r: 6, fill: "var(--ok)" });
      add("path", { d: "M3.2 6.2l1.9 1.9 3.7-4", stroke: "#fff", "stroke-width": 1.6, fill: "none", "stroke-linecap": "round" });
    } else if (state === "failed") {
      add("circle", { cx: 6, cy: 6, r: 6, fill: "var(--bad)" });
      add("path", { d: "M4 4l4 4M8 4l-4 4", stroke: "#fff", "stroke-width": 1.6, "stroke-linecap": "round" });
    } else if (state === "none") {
      add("circle", { cx: 6, cy: 6, r: 2, fill: "var(--muted)" });
    } else {
      add("circle", { cx: 6, cy: 6, r: 5, stroke: "var(--muted)", "stroke-width": 1.4, fill: "none" });
    }
    return svg;
  }

  function element(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  var WORDS = { ok: "verificato", failed: "non verificato", pending: "da verificare", none: "" };

  function build(id, data) {
    var root = element("div");
    root.id = "earendel-stack";
    root.setAttribute("role", "status");
    root.setAttribute("aria-label", "Lavoro in corso");
    var ridge = element("button", "ridge");
    ridge.type = "button";
    ridge.title = folded(id) ? "Mostra il lavoro in corso" : "Riduci";
    ridge.setAttribute("aria-label", ridge.title);
    ridge.addEventListener("click", function (event) {
      event.preventDefault();
      try { localStorage.setItem(FOLD + id, folded(id) ? "0" : "1"); } catch (error) { /* stays */ }
      shown = "";
      tick();
    });
    root.appendChild(ridge);
    var now = element("div", "section now");
    now.appendChild(element("span", "label", "ADESSO"));
    now.appendChild(element("span", "", data.step || "Arc sta lavorando"));
    if (folded(id)) {
      root.appendChild(now);
      return root;
    }
    if (data.goal) {
      var goal = element("div", "section");
      goal.appendChild(element("div", "label", "OBIETTIVO"));
      goal.appendChild(element("div", "goal", data.goal));
      root.appendChild(goal);
    }
    var requirements = data.requirements || [];
    if (requirements.length) {
      var section = element("div", "section");
      section.appendChild(element("div", "label", "REQUISITI"));
      var list = element("ul");
      requirements.forEach(function (row) {
        var item = element("li");
        item.appendChild(mark(row.state));
        var text = element("span", "", row.text || "");
        if (WORDS[row.state]) item.title = WORDS[row.state];
        item.setAttribute("aria-label", (row.text || "") + (WORDS[row.state] ? ", " + WORDS[row.state] : ""));
        item.appendChild(text);
        list.appendChild(item);
      });
      section.appendChild(list);
      root.appendChild(section);
    }
    // The native Agenti panel (EarendelWindow intercepts this path; nothing loads). Folded, the
    // stack stays one line.
    var agents = element("a", "agents", "Agenti");
    agents.href = "/earendel/open-agents";
    agents.title = "Arc e i suoi aiuti, con Ferma per ognuno";
    now.appendChild(agents);
    root.appendChild(now);
    if (advanced()) {
      var parts = [];
      if (data.detail) parts.push(data.detail);
      if (data.checks) parts.push("Verifiche: " + data.checks.passed + " riuscite, " + data.checks.failed + " fallite");
      if (parts.length) root.appendChild(element("div", "section detail", parts.join(" · ")));
    }
    return root;
  }

  function remove() {
    if (box) box.remove();
    box = null;
    shown = "";
  }

  function render(id, data) {
    var composer = document.getElementById("message-input-container");
    if (!composer || !composer.parentElement || !data || !data.active) return remove();
    var key = JSON.stringify([id, data, folded(id), advanced()]);
    if (key !== shown || !box || !box.isConnected) {
      var next = build(id, data);
      if (box && box.parentElement) box.replaceWith(next);
      box = next;
      shown = key;
    }
    if (box.nextElementSibling !== composer) composer.parentElement.insertBefore(box, composer);
  }

  function tick() {
    style();
    var id = chatId();
    if (!id) return remove();
    if (pending) return;
    pending = true;
    var token = stored("token") || "";
    fetch("/earendel/sessions/" + id + "/stack", { headers: { Authorization: "Bearer " + token }, credentials: "same-origin" })
      .then(function (response) { return response.ok ? response.json() : null; })
      .then(function (data) { if (chatId() === id) render(id, data); })
      .catch(function () { remove(); })
      .then(function () { pending = false; });
  }

  setInterval(tick, 1000);
  if (document.readyState !== "loading") tick();
  else document.addEventListener("DOMContentLoaded", tick);
})();
