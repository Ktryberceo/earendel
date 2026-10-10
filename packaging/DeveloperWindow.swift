import Cocoa
import WebKit
import Darwin

/// Native project controls are kept separate from the untrusted project preview.
final class DeveloperWindow: NSObject, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, URLSessionTaskDelegate {
    private struct Project {
        let id: String
        let name: String
        let files: Int
        let excluded: Int

        init?(_ value: [String: Any]) {
            guard let id = value["project_id"] as? String,
                  id.range(of: "^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$", options: .regularExpression) != nil,
                  let name = value["name"] as? String,
                  let files = value["file_count"] as? Int,
                  let excluded = value["excluded_count"] as? Int,
                  files >= 0, excluded >= 0 else { return nil }
            self.id = id; self.name = name; self.files = files; self.excluded = excluded
        }
    }

    private let panel = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 1020, height: 760),
                                styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
    private let projectsMenu = NSPopUpButton(frame: .zero, pullsDown: false)
    private let importButton = NSButton(title: "Importa cartella…", target: nil, action: nil)
    private let refreshButton = NSButton(title: "Aggiorna", target: nil, action: nil)
    private let copyButton = NSButton(title: "Copia nome per la chat", target: nil, action: nil)
    private let previewButton = NSButton(title: "Avvia anteprima", target: nil, action: nil)
    private let stopButton = NSButton(title: "Stop anteprima", target: nil, action: nil)
    private let status = NSTextField(wrappingLabelWithString: "Seleziona una cartella per creare una copia di lavoro locale.")
    private let projectDetails = NSTextField(wrappingLabelWithString: "Nessun progetto selezionato.")
    private let activity = NSProgressIndicator()
    private let preview: WKWebView
    private var projects: [Project] = []
    private var token = ""
    private var windowID = ""
    private var busy = false
    private var pickerOpen = false
    private var folderPicker: NSOpenPanel?
    private var previewActive = false
    private var apiConnected = false
    private var previewOrigin: URL?
    private var stopRequested = false
    private var closeRequested = false
    private var stopCompletions: [() -> Void] = []
    private lazy var session: URLSession = {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.httpCookieStorage = nil
        configuration.httpShouldSetCookies = false
        configuration.urlCache = nil
        return URLSession(configuration: configuration, delegate: self, delegateQueue: nil)
    }()

    override init() {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        configuration.userContentController = WKUserContentController()
        configuration.preferences.javaScriptCanOpenWindowsAutomatically = false
        preview = WKWebView(frame: .zero, configuration: configuration)
        super.init()
        panel.title = "Progetti · Earendel"
        panel.isReleasedWhenClosed = false
        panel.minSize = NSSize(width: 760, height: 600)
        panel.delegate = self
        preview.navigationDelegate = self
        preview.uiDelegate = self
        preview.setAccessibilityLabel("Anteprima isolata del progetto")
        activity.style = .spinning; activity.isDisplayedWhenStopped = false
        projectsMenu.setAccessibilityLabel("Progetto di lavoro")
        projectsMenu.target = self; projectsMenu.action = #selector(selectProject)
        projectDetails.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
        let introduction = NSTextField(wrappingLabelWithString: "Earendel lavora su una copia: la cartella originale resta invariata. La chat modifica il progetto usando il suo nome; l’anteprima mostra il frontend.")
        let projectRow = NSStackView(views: [projectsMenu, refreshButton, importButton])
        projectRow.orientation = .horizontal; projectRow.spacing = 10
        let actionRow = NSStackView(views: [copyButton, previewButton, stopButton, activity])
        actionRow.orientation = .horizontal; actionRow.spacing = 10
        let stack = NSStackView(views: [introduction, projectRow, projectDetails, actionRow, status, preview])
        stack.orientation = .vertical; stack.alignment = .leading; stack.spacing = 14
        stack.translatesAutoresizingMaskIntoConstraints = false
        panel.contentView!.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: panel.contentView!.leadingAnchor, constant: 22),
            stack.trailingAnchor.constraint(equalTo: panel.contentView!.trailingAnchor, constant: -22),
            stack.topAnchor.constraint(equalTo: panel.contentView!.topAnchor, constant: 22),
            stack.bottomAnchor.constraint(equalTo: panel.contentView!.bottomAnchor, constant: -22),
            introduction.widthAnchor.constraint(equalTo: stack.widthAnchor),
            projectRow.widthAnchor.constraint(equalTo: stack.widthAnchor),
            projectDetails.widthAnchor.constraint(equalTo: stack.widthAnchor),
            status.widthAnchor.constraint(equalTo: stack.widthAnchor),
            preview.widthAnchor.constraint(equalTo: stack.widthAnchor),
            preview.heightAnchor.constraint(greaterThanOrEqualToConstant: 300),
            projectsMenu.widthAnchor.constraint(greaterThanOrEqualToConstant: 320)
        ])
        projectsMenu.setContentHuggingPriority(.defaultLow, for: .horizontal)
        for button in [importButton, refreshButton, copyButton, previewButton, stopButton] { button.target = self }
        importButton.action = #selector(importProject)
        refreshButton.action = #selector(refreshProjects)
        copyButton.action = #selector(copyProjectName)
        previewButton.action = #selector(startPreview)
        stopButton.action = #selector(stopPreview)
        renderSelection(); updateControls(); panel.center()
    }

    func show(token: String, windowID: String) {
        panel.makeKeyAndOrderFront(nil)
        // Do not change ownership while a request or an owned preview is alive.
        guard !busy, !previewActive, !pickerOpen else { return }
        self.token = token; self.windowID = windowID
        refreshProjects()
    }

    /// Clears the renderer immediately; serializes backend Stop after any pending start/import.
    /// Completion means the request finished; status still reports an unacknowledged Stop honestly.
    func stop(completion: (() -> Void)? = nil) {
        if let completion = completion { stopCompletions.append(completion) }
        folderPicker?.cancel(nil)
        clearPreview()
        stopRequested = true
        status.stringValue = "Arresto dell’anteprima locale…"
        updateControls()
        if !busy { performStop() }
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        closeRequested = true
        stop()
        return false
    }

    private var selectedProject: Project? {
        let index = projectsMenu.indexOfSelectedItem
        return projects.indices.contains(index) ? projects[index] : nil
    }

    private func updateControls() {
        let available = !busy && !pickerOpen && !stopRequested
        importButton.isEnabled = available && !previewActive
        refreshButton.isEnabled = available
        projectsMenu.isEnabled = available && !previewActive
        copyButton.isEnabled = available && selectedProject != nil
        previewButton.isEnabled = available && selectedProject != nil && !previewActive
        stopButton.isEnabled = !stopRequested && (previewActive || busy)
        if busy || stopRequested { activity.startAnimation(nil) } else { activity.stopAnimation(nil) }
    }

    private func renderSelection() {
        if let project = selectedProject {
            projectDetails.stringValue = "\(project.id) · \(project.files) file copiati · \(project.excluded) esclusi\nIn chat: Modifica il frontend Node del progetto chiamato \(project.id) …"
        } else { projectDetails.stringValue = "Nessun progetto selezionato. Importa una cartella frontend locale." }
    }

    @objc private func selectProject() { renderSelection(); updateControls() }

    @objc private func copyProjectName() {
        guard !busy, let project = selectedProject else { return }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(project.id, forType: .string)
        status.stringValue = "Nome copiato: \(project.id). Incollalo nella richiesta in chat."
    }

    @objc private func refreshProjects() {
        guard !busy, !pickerOpen, !stopRequested else { return }
        let previous = selectedProject?.id
        begin("Caricamento dei progetti locali…")
        request("", method: "GET") { [weak self] code, value in
            guard let self = self else { return }
            if code == 200, let values = value["projects"] as? [[String: Any]] {
                let parsed = values.compactMap(Project.init)
                if parsed.count == values.count {
                    self.replaceProjects(parsed, selectedID: previous)
                    self.status.stringValue = parsed.isEmpty ? "Nessuna copia di lavoro. Importa una cartella frontend." : "Progetti locali aggiornati."
                } else { self.status.stringValue = "Elenco progetti non valido. Riprova." }
            } else { self.status.stringValue = self.failure(code, value) }
            self.endAction()
        }
    }

    @objc private func importProject() {
        guard !busy, !pickerOpen, !previewActive, !stopRequested else { return }
        let picker = NSOpenPanel()
        picker.title = "Crea una copia del progetto frontend"
        picker.message = "Scegli una sola cartella. Earendel copia i sorgenti ammessi nella propria area di lavoro, escludendo dipendenze, segreti e file non ammessi. L’originale resta invariato."
        picker.prompt = "Crea copia"
        picker.canChooseDirectories = true; picker.canChooseFiles = false
        picker.allowsMultipleSelection = false; picker.canCreateDirectories = false
        folderPicker = picker
        pickerOpen = true; updateControls()
        picker.beginSheetModal(for: panel) { [weak self] result in
            guard let self = self else { return }
            self.folderPicker = nil
            self.pickerOpen = false
            guard result == .OK, let folder = picker.url, folder.isFileURL,
                  !self.closeRequested, !self.stopRequested else { self.updateControls(); return }
            self.begin("Creazione della copia di lavoro…")
            self.request("/import", method: "POST", body: ["path": folder.path]) { [weak self] code, value in
                guard let self = self else { return }
                if (200...201).contains(code), let project = Project(value) {
                    var list = self.projects.filter { $0.id != project.id }; list.append(project)
                    self.replaceProjects(list, selectedID: project.id)
                    self.status.stringValue = "Copia pronta: \(project.files) file, \(project.excluded) esclusi. Originale preservato."
                } else { self.status.stringValue = self.failure(code, value) }
                self.endAction()
            }
        }
    }

    private func replaceProjects(_ list: [Project], selectedID: String?) {
        projects = list.sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
        projectsMenu.removeAllItems()
        projectsMenu.addItems(withTitles: projects.map { "\($0.name) · \($0.id)" })
        if let index = projects.firstIndex(where: { $0.id == selectedID }) { projectsMenu.selectItem(at: index) }
        renderSelection()
    }

    @objc private func startPreview() {
        guard !busy, !previewActive, !stopRequested, let project = selectedProject else { return }
        begin("Avvio dell’anteprima locale…")
        request("/preview", method: "POST", body: ["project_id": project.id]) { [weak self] code, value in
            guard let self = self else { return }
            if code == 200, let raw = value["url"] as? String, let url = URL(string: raw), self.validPreviewURL(url),
               let fingerprint = value["source_fingerprint"] as? String,
               fingerprint.range(of: "^[a-f0-9]{64}$", options: .regularExpression) != nil {
                self.previewActive = true
                self.apiConnected = value["api_connected"] as? Bool ?? false
                if !self.stopRequested {
                    self.previewOrigin = url
                    self.preview.load(URLRequest(url: url))
                    self.status.stringValue = "Caricamento dell’anteprima di \(project.name)…"
                }
            } else {
                self.status.stringValue = self.failure(code, value)
                // A malformed success response may still have started a process. Always clean it up.
                if code == 0 || (200...299).contains(code) {
                    self.previewActive = true
                    self.stopRequested = true
                }
            }
            self.endAction()
        }
    }

    @objc private func stopPreview() { stop() }

    private func begin(_ message: String) { busy = true; status.stringValue = message; updateControls() }
    private func endAction() {
        busy = false
        if stopRequested { performStop() } else { updateControls() }
    }

    private func clearPreview() {
        previewOrigin = nil
        preview.stopLoading()
        preview.loadHTMLString("", baseURL: nil)
    }

    private func performStop() {
        guard !busy else { return }
        busy = true; updateControls()
        request("/preview/stop", method: "POST", body: [:]) { [weak self] code, value in
            guard let self = self else { return }
            let acknowledged = code == 200 && value["stopped"] as? Bool == true
            if acknowledged { self.previewActive = false }
            self.busy = false; self.stopRequested = false
            self.status.stringValue = acknowledged ? "Anteprima arrestata. Puoi modificare il progetto e riavviarla." : "Arresto non confermato dal runtime. Riprova Stop."
            self.updateControls()
            let completions = self.stopCompletions; self.stopCompletions.removeAll()
            if self.closeRequested { self.closeRequested = false; self.panel.orderOut(nil) }
            completions.forEach { $0() }
        }
    }

    private func request(_ suffix: String, method: String, body: [String: Any]? = nil,
                         completion: @escaping (Int, [String: Any]) -> Void) {
        guard !token.isEmpty, !windowID.isEmpty, let nativeKey = nativeAccessKey() else {
            DispatchQueue.main.async { completion(401, [:]) }; return
        }
        var request = URLRequest(url: URL(string: "http://127.0.0.1:47321/earendel/projects" + suffix)!)
        request.httpMethod = method; request.timeoutInterval = 60
        request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        request.setValue(windowID, forHTTPHeaderField: "X-Earendel-Window")
        request.setValue(nativeKey, forHTTPHeaderField: "X-Earendel-Native")
        if let body = body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try? JSONSerialization.data(withJSONObject: body)
        }
        session.dataTask(with: request) { data, response, _ in
            let value = data.flatMap { bytes -> [String: Any]? in
                guard bytes.count <= 1_048_576 else { return nil }
                return try? JSONSerialization.jsonObject(with: bytes) as? [String: Any]
            } ?? [:]
            let code = (response as? HTTPURLResponse)?.statusCode ?? 0
            DispatchQueue.main.async { completion(code, value) }
        }.resume()
    }

    private func nativeAccessKey() -> String? {
        let path = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/Earendel/native-project-access").path
        let fd = open(path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC)
        guard fd >= 0 else { return nil }
        defer { Darwin.close(fd) }
        var attributes = stat()
        guard fstat(fd, &attributes) == 0,
              attributes.st_mode & mode_t(S_IFMT) == mode_t(S_IFREG),
              attributes.st_mode & 0o7777 == 0o600,
              attributes.st_uid == getuid(), attributes.st_nlink == 1,
              (64...65).contains(attributes.st_size) else { return nil }
        var bytes = [UInt8](repeating: 0, count: Int(attributes.st_size))
        guard Darwin.read(fd, &bytes, bytes.count) == bytes.count,
              let value = String(bytes: bytes, encoding: .utf8) else { return nil }
        let key = value.hasSuffix("\n") ? String(value.dropLast()) : value
        guard key.range(of: "^[a-fA-F0-9]{64}$", options: .regularExpression) != nil else { return nil }
        return key
    }

    private func failure(_ code: Int, _ value: [String: Any]) -> String {
        if code == 0 { return "Runtime locale non raggiungibile. Riprova quando Earendel è disponibile." }
        if code == 401 || code == 403 { return "Accesso nativo ai progetti non disponibile. Riapri il pannello dalla chat autenticata." }
        let reasons = ["runtime_busy": "Il runtime è occupato. Attendi la fine del lavoro attuale.",
                       "project_busy": "Il progetto è in lavorazione. Attendi il risultato prima di avviare l’anteprima.",
                       "missing_node": "Node non è disponibile sul Mac. Prepara gli strumenti locali prima di avviare l’API.",
                       "sandbox_unavailable": "L’esecuzione protetta dell’API non è disponibile su questo Mac.",
                       "api_entry_missing": "Il progetto non contiene il backend server.mjs.",
                       "api_startup_failed": "API non avviata. Controlla che server.mjs esporti handleRequest e che le dipendenze siano disponibili localmente.",
                       "api_startup_timeout": "L’API non ha completato l’avvio. Controlla il backend e riprova.",
                       "api_source_changed": "Il progetto è cambiato durante l’avvio. Riavvia l’anteprima dopo aver completato le modifiche.",
                       "api_stop_pending": "Arresto dell’API ancora da confermare. Riprova Stop.",
                       "project_not_found": "La copia del progetto non è disponibile. Aggiorna l’elenco.",
                       "preview_prerequisite": "Anteprima non avviata: verifica nel progetto i comandi frontend/API e le dipendenze locali.",
                       "unsafe_project": "Cartella non ammessa. Scegli un progetto frontend senza collegamenti o file sensibili.",
                       "project_too_large": "Progetto oltre i limiti di importazione. Scegli una cartella sorgente più piccola."]
        return reasons[value["reason"] as? String ?? ""] ?? "Operazione non riuscita (HTTP \(code)). Il runtime non ha confermato il risultato."
    }

    private func validPreviewURL(_ url: URL) -> Bool {
        guard url.scheme == "http", url.host == "127.0.0.1", url.user == nil, url.password == nil,
              let port = url.port, (1024...65535).contains(port),
              ![47321, 47322, 11434].contains(port) else { return false }
        return true
    }

    private func allowedNavigation(_ url: URL?) -> Bool {
        guard let url = url else { return false }
        if url.absoluteString == "about:blank" { return true }
        guard let origin = previewOrigin else { return false }
        return validPreviewURL(url) && url.scheme == origin.scheme && url.host == origin.host && url.port == origin.port
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let allowed = navigationAction.targetFrame != nil && !navigationAction.shouldPerformDownload && allowedNavigation(navigationAction.request.url)
        decisionHandler(allowed ? .allow : .cancel)
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        let response = navigationResponse.response as? HTTPURLResponse
        let disposition = response?.value(forHTTPHeaderField: "Content-Disposition") ?? ""
        let attachment = disposition.lowercased().contains("attachment")
        let failed = (response?.statusCode ?? 200) >= 400
        if failed && navigationResponse.isForMainFrame && previewOrigin != nil {
            status.stringValue = "Il frontend ha risposto con un errore HTTP. Arresta l’anteprima e controlla il progetto."
        }
        decisionHandler(!failed && !attachment && navigationResponse.canShowMIMEType && allowedNavigation(navigationResponse.response.url) ? .allow : .cancel)
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? { nil }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard previewOrigin != nil, previewActive, !stopRequested else { return }
        status.stringValue = apiConnected
            ? "Anteprima caricata. API locale avviata (durata massima 5 minuti)."
            : "Anteprima caricata. Nessuna API locale avviata (durata massima 5 minuti)."
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { previewFailed(error) }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { previewFailed(error) }
    private func previewFailed(_ error: Error) {
        guard previewOrigin != nil, !stopRequested, (error as NSError).code != NSURLErrorCancelled else { return }
        status.stringValue = "Anteprima non caricata. Arresta l’anteprima, controlla il progetto e riprova."
    }
}
