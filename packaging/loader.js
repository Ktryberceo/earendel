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
      "align-items:center",
      "margin:0 0 0 8px",
      "padding:4px 10px",
      "border:1px solid currentColor",
      "border-radius:999px",
      "font:600 13px/1 system-ui,sans-serif",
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
      title.style.cssText = "flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font:600 14px/1.3 system-ui,sans-serif";
      var close = document.createElement("button");
      close.type = "button";
      close.textContent = "Chiudi";
      close.style.cssText = "border:1px solid currentColor;background:transparent;color:inherit;border-radius:999px;padding:6px 12px;cursor:pointer;font:600 13px system-ui,sans-serif";
      close.addEventListener("click", function () {
        previewRequest += 1;
        pane.remove();
      });
      var body = document.createElement("div");
      body.id = "earendel-file-body";
      body.style.cssText = "flex:1;overflow:auto;padding:16px 18px;white-space:pre-wrap;font:15px/1.5 ui-monospace,monospace";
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
  var node = null;
  var headline = null;
  var details = null;
  var pollSequence = 0;
  var appliedSequence = 0;

  function show(text, detail) {
    if (!text) {
      if (node) node.remove();
      node = null;
      headline = details = null;
      return;
    }
    if (!document.body) return;
    if (!node) {
      node = document.createElement("div");
      node.id = "earendel-progress";
      node.style.cssText = [
        "position:fixed",
        "left:16px",
        "bottom:16px",
        "z-index:10001",
        "max-width:min(560px, calc(100vw - 32px))",
        "padding:10px 14px",
        "border-radius:12px",
        "background:#1c1c1e",
        "color:#f5f5f7",
        "font:500 13px/1.4 system-ui,sans-serif",
        "border:1px solid rgba(255,255,255,.14)",
      ].join(";");
      headline = document.createElement("div");
      headline.setAttribute("role", "status");
      details = document.createElement("div");
      // The changing clock stays readable without a live announcement every second.
      details.setAttribute("aria-live", "off");
      details.style.cssText = "font-weight:400;font-size:12px;opacity:.8;margin-top:4px";
      node.appendChild(headline);
      node.appendChild(details);
      document.body.appendChild(node);
    }
    if (headline.textContent !== text) headline.textContent = text;
    if (details.textContent !== (detail || "")) details.textContent = detail || "";
    details.hidden = !detail;
    anchor();
  }

  // Sit right above the message box, where the person is looking, not in a corner.
  function anchor() {
    if (!node) return;
    var input = document.getElementById("message-input-container");
    var rect = input && input.getBoundingClientRect();
    if (rect && rect.width > 0) {
      node.style.left = Math.max(16, rect.left) + "px";
      node.style.bottom = Math.max(16, window.innerHeight - rect.top + 8) + "px";
    } else {
      node.style.left = "16px";
      node.style.bottom = "16px";
    }
  }

  var routeNames = { develop: "progetto", file: "file", chat: "chat" };
  var routeSources = {
    model: "scelto dal modello",
    project: "modalità Progetto",
    unavailable: "il modello non ha scelto in tempo",
    project_unavailable: "modalità Progetto, il modello non ha risposto",
    clarification: "risposta alle domande del progetto",
  };
  function routeNote(live) {
    if (!Object.prototype.hasOwnProperty.call(routeNames, live.route)) return "";
    if (!Object.prototype.hasOwnProperty.call(routeSources, live.route_source)) return "";
    return "Percorso: " + routeNames[live.route] + " (" + routeSources[live.route_source] + ")";
  }

  function count(value, limit) {
    return Number.isInteger(value) && value >= 0 && value <= limit ? value : null;
  }

  function duration(ms) {
    var seconds = Math.floor(ms / 1000);
    return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
  }

  function status(live) {
    var elapsed = count(live.elapsed_ms, 3600000);
    var detail = elapsed === null ? "" : "Tempo trascorso " + duration(elapsed);
    var route = routeNote(live);
    if (route) detail += (detail ? " · " : "") + route;
    if (live.outcome || ["annullata", "fallita", "scaduta", "risposta"].indexOf(live.phase) >= 0) {
      return [live.notice || live.label || "", detail];
    }
    var progress = live.developer_progress;
    var phases = {
      preparing: "Progetto: preparo gli strumenti",
      generation: "Progetto: genero le modifiche",
      check: "Progetto: eseguo build e test",
      review: "Progetto: eseguo la review statica",
      export: "Progetto: verifico gli artefatti",
    };
    if (!progress || !Object.prototype.hasOwnProperty.call(phases, progress.phase)) {
      return [live.notice || live.label || "", detail];
    }
    var text = phases[progress.phase];
    var round = count(progress.round, 12);
    var limit = count(progress.round_limit, 12);
    if (round && limit && round <= limit) text += " · tentativo " + round + " di " + limit;
    var started = count(progress.checks_started, 1000000);
    var completed = count(progress.checks_completed, 1000000);
    var passed = count(progress.checks_passed, 1000000);
    var failed = count(progress.checks_failed, 1000000);
    if (started && completed !== null && completed <= started && passed !== null &&
        failed !== null && passed + failed === completed) {
      text += " · verifiche totali concluse " + completed + "/" + started +
        " (" + passed + " riuscite, " + failed + " fallite)";
    }
    var phaseElapsed = count(progress.phase_elapsed_ms, 3600000);
    if (phaseElapsed !== null) detail += (detail ? " · " : "") + "Fase " + duration(phaseElapsed);
    var output = count(progress.output_bytes, 67108864);
    var thinking = count(progress.thinking_bytes, 67108864);
    if (output !== null && thinking !== null && output + thinking > 0) {
      detail += (detail ? " · " : "") + "Dati ricevuti " + (output + thinking).toLocaleString("it-IT") + " B";
    }
    var age = count(progress.last_fragment_age_ms, 3600000);
    var waiting = progress.phase === "generation" || progress.phase === "review";
    if (waiting && progress.last_fragment_age_ms === null) {
      detail += (detail ? " · " : "") + "Attendo i primi dati dal modello";
    } else if (waiting && age !== null) {
      detail += (detail ? " · " : "") + "Ultimo dato dal modello " + Math.floor(age / 1000) + " s fa";
    }
    return [text, detail];
  }

  function tick() {
    var sequence = ++pollSequence;
    fetch("/earendel/task-loop", { credentials: "same-origin" })
      .then(function (response) {
        return response.json();
      })
      .then(function (data) {
        if (sequence <= appliedSequence) return;
        appliedSequence = sequence;
        var turns = data && Array.isArray(data.turns) ? data.turns : [];
        var live = turns[0];
        var value = live ? status(live) : ["", ""];
        var text = value[0];
        if (!text && data && data.notice) text = data.notice;
        show(text, value[1]);
      })
      .catch(function () {
        if (sequence > appliedSequence) {
          appliedSequence = sequence;
          show("");
        }
      });
  }

  setInterval(tick, 1000);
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
    row.style.cssText = "display:flex;align-items:center;gap:8px;padding:6px 10px 0;font:500 12px/1.3 system-ui,sans-serif";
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
      "border:1px solid " + (active ? "#0a84ff" : "currentColor"),
      "background:" + (active ? "#0a84ff" : "transparent"),
      "color:" + (active ? "#fff" : "inherit"),
      "border-radius:999px",
      "padding:3px 10px",
      "cursor:pointer",
      "font:600 12px/1.2 system-ui,sans-serif",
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
