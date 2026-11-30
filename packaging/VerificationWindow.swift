import Cocoa

/// Native controls; backend checks require no Accessibility permissions.
final class VerificationWindow: NSObject, NSWindowDelegate {
    private let panel = WindowChrome.panel(NSRect(x: 0, y: 0, width: 660, height: 450), style: [.titled, .closable, .resizable])
    private let status = NSTextField(wrappingLabelWithString: L("Rapido: massimo 10 minuti. Esteso: massimo 60 minuti, tre ripetizioni e pause. Solo dati sintetici; nessun invio automatico."))
    private let profile = NSPopUpButton(frame: .zero, pullsDown: false)
    private let progress = NSProgressIndicator()
    private let details = NSTextView()
    let start = NSButton(title: L("Avvia verifica"), target: nil, action: nil)
    /// Shown after a refusal for memory: unloads the models no request is using (the engine's
    /// `POST /earendel/models/unload-idle`), so the person can start again (final26).
    let freeMemory = NSButton(title: L("Libera memoria"), target: nil, action: nil)
    /// The host request (`/earendel/verification` + suffix); the check replaces it.
    var send: ((String, String, @escaping (Int, [String: Any]) -> Void) -> Void)?
    /// The engine's «unload the idle models»; the check replaces it.
    lazy var unloadIdle: (@escaping (Int, [String: Any]) -> Void) -> Void = { done in
        var req = URLRequest(url: EngineAddress.url("/earendel/models/unload-idle"))
        req.httpMethod = "POST"; req.timeoutInterval = 60
        URLSession.shared.dataTask(with: req) { data, response, _ in
            let value = data.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] } ?? [:]
            DispatchQueue.main.async { done((response as? HTTPURLResponse)?.statusCode ?? 0, value) }
        }.resume()
    }
    /// What the status line says now.
    var statusText: String { status.stringValue }
    private let stop = NSButton(title: L("Stop"), target: nil, action: nil)
    private let report = NSButton(title: L("Mostra report"), target: nil, action: nil)
    private let export = NSButton(title: L("Esporta report…"), target: nil, action: nil)
    private var token = ""
    private var windowID = ""
    private var timer: Timer?
    private var polling = false
    private var runID: String?
    private var running = false
    private var notice: String?

    override init() {
        super.init()
        panel.title = L("Verifica Earendel")
        panel.isReleasedWhenClosed = false
        panel.delegate = self
        panel.minSize = NSSize(width: 560, height: 380)
        progress.isIndeterminate = false
        progress.minValue = 0; progress.maxValue = 15
        details.isEditable = false
        details.font = .monospacedSystemFont(ofSize: 13, weight: .regular)
        details.string = L("Copertura backend. Rendering, dialoghi di download e prove su un altro Mac sono verifiche separate.")
        let scroll = NSScrollView()
        scroll.documentView = details; scroll.hasVerticalScroller = true
        let buttons = NSStackView(views: [start, freeMemory, stop, report, export])
        buttons.orientation = .horizontal; buttons.spacing = 10
        profile.addItems(withTitles: [L("Rapido · massimo 10 minuti"), L("Esteso · massimo 60 minuti")])
        profile.setAccessibilityLabel(L("Profilo di verifica"))
        let stack = NSStackView(views: [profile, status, progress, scroll, buttons])
        stack.orientation = .vertical; stack.alignment = .leading; stack.spacing = 18
        stack.translatesAutoresizingMaskIntoConstraints = false
        panel.contentView!.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: panel.contentView!.leadingAnchor, constant: 24),
            stack.trailingAnchor.constraint(equalTo: panel.contentView!.trailingAnchor, constant: -24),
            stack.topAnchor.constraint(equalTo: panel.contentView!.safeAreaLayoutGuide.topAnchor, constant: 24),
            stack.bottomAnchor.constraint(equalTo: panel.contentView!.bottomAnchor, constant: -24),
            scroll.widthAnchor.constraint(equalTo: stack.widthAnchor),
            progress.widthAnchor.constraint(equalTo: stack.widthAnchor),
            status.widthAnchor.constraint(equalTo: stack.widthAnchor)
        ])
        for button in [start, freeMemory, stop, report, export] { button.target = self }
        freeMemory.action = #selector(freeMemoryPressed); freeMemory.isHidden = true
        start.action = #selector(begin); stop.action = #selector(cancel)
        report.action = #selector(showReport); export.action = #selector(exportReport)
        stop.isEnabled = false; report.isEnabled = false; export.isEnabled = false
        WindowChrome.place(panel)
    }

    func show(token: String, windowID: String) {
        self.token = token; self.windowID = windowID
        panel.makeKeyAndOrderFront(nil)
        if timer == nil {
            timer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in self?.refresh() }
        }
        restoreLatestReport()
        refresh()
    }

    /// True while the once-a-second refresh runs (only with the window open).
    var ticking: Bool { timer != nil }

    /// The refresh stops with the window; show(token:windowID:) starts it again (final26).
    func windowWillClose(_ notification: Notification) {
        timer?.invalidate()
        timer = nil
    }

    /// Closes the window as its close button does (the check's way in).
    func close() { panel.performClose(nil) }

    private func request(_ suffix: String, method: String = "GET", completion: @escaping (Int, [String: Any]) -> Void) {
        if let send { return send(method, suffix, completion) }
        var req = URLRequest(url: URL(string: "http://127.0.0.1:47321/earendel/verification" + suffix)!)
        req.httpMethod = method; req.timeoutInterval = 25
        if suffix == "/start" {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try? JSONSerialization.data(withJSONObject: ["profile": profile.indexOfSelectedItem == 1 ? "extended" : "quick"])
        }
        req.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        req.setValue(windowID, forHTTPHeaderField: "X-Earendel-Window")
        URLSession.shared.dataTask(with: req) { data, response, _ in
            let value = data.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] } ?? [:]
            DispatchQueue.main.async { completion((response as? HTTPURLResponse)?.statusCode ?? 0, value) }
        }.resume()
    }

    @objc private func begin() {
        start.isEnabled = false; profile.isEnabled = false
        freeMemory.isHidden = true
        notice = nil
        request("/start", method: "POST") { [weak self] code, value in
            guard let self = self else { return }
            if code == 202 { self.render(value) }
            else {
                let reason = value["reason"] as? String ?? ""
                // For memory, the engine's own reason (the criterion «Questo Mac» uses), and a way out.
                let detail = (value["detail"] as? String).flatMap { $0.isEmpty ? nil : $0 }
                let messages = ["runtime_busy": L("il runtime è occupato"), "runtime_busy_or_unobservable": L("il runtime è occupato o il suo stato non è verificabile"), "memory_unavailable": detail ?? L("memoria insufficiente"), "authentication_required": L("accesso alla chat non disponibile")]
                self.notice = L("Verifica non avviata: ") + (messages[reason] ?? L("backend non disponibile")) + "."
                self.status.stringValue = self.notice!
                self.freeMemory.isHidden = reason != "memory_unavailable"
                self.start.isEnabled = true; self.profile.isEnabled = true
            }
        }
    }

    /// «Libera memoria»: the idle models leave memory; the line says what was freed.
    @objc private func freeMemoryPressed() {
        freeMemory.isEnabled = false
        unloadIdle { [weak self] code, value in
            guard let self = self else { return }
            self.freeMemory.isEnabled = true
            // The engine's level names; «Documenti» and «Immagini» in the app's language.
            let names = (value["unloaded"] as? [String] ?? []).map(engineLabel)
            // The levels whose unload the engine refused (audit 2026-11-29 #12): named, with what to
            // do, and the button stays for another try.
            let refused = (value["not_unloaded"] as? [String] ?? []).map(engineLabel).joined(separator: ", ")
            if code == 200 {
                let freed = L10n.number((value["freed_gb"] as? NSNumber)?.doubleValue ?? 0, digits: 1)
                if !refused.isEmpty {
                    self.notice = names.isEmpty ? L("Memoria non liberata: il motore non ha tolto dalla memoria \(refused). Riprova; se succede ancora, riavvia Earendel.")
                        : L("Liberati \(freed) GB: \(names.joined(separator: ", ")). Il motore non ha tolto dalla memoria \(refused): riprova; se succede ancora, riavvia Earendel.")
                } else {
                    self.notice = names.isEmpty ? L("Nessun modello inattivo da togliere dalla memoria: chiudi qualche app e riprova.")
                        : L("Liberati \(freed) GB: \(names.joined(separator: ", ")). Puoi avviare la verifica.")
                }
                self.freeMemory.isHidden = !names.isEmpty && refused.isEmpty
            } else {
                self.notice = L("Memoria non liberata: il motore non ha risposto.")
            }
            self.status.stringValue = self.notice!
        }
    }

    @objc private func cancel() {
        stop.isEnabled = false
        notice = nil
        status.stringValue = L("Arresto del lavoro della verifica…")
        request("/stop", method: "POST") { [weak self] code, _ in
            if code != 200 { self?.status.stringValue = L("Arresto non confermato. Il report parziale resta disponibile.") }
            self?.refresh()
        }
    }

    private func refresh() {
        guard !polling else { return }
        polling = true
        request("") { [weak self] code, value in
            guard let self = self else { return }
            self.polling = false
            if code == 200, value["run_id"] != nil { self.render(value) }
            else if code == 0, self.running {
                self.status.stringValue = L("Backend non raggiungibile. Puoi esportare l’ultimo report parziale salvato.")
            }
        }
    }

    private func render(_ value: [String: Any]) {
        runID = value["run_id"] as? String
        let state = value["state"] as? String ?? "unobservable"
        running = state == "running"
        if running { profile.selectItem(at: value["profile"] as? String == "extended" ? 1 : 0) }
        let cases = value["cases"] as? [[String: Any]] ?? []
        let seconds = (value["elapsed_ms"] as? Double ?? 0) / 1000
        let elapsed = L10n.measuredInteger(seconds.rounded(.towardZero), field: "verification elapsed time").map(String.init) ?? "—"
        let active = value["active_case"] as? String ?? "—"
        let total = value["total_cases"] as? Int ?? 15
        let repetition = value["active_repetition"] as? Int ?? 0
        let profileName = value["profile"] as? String == "extended" ? L("Esteso") : L("Rapido")
        progress.maxValue = Double(total)
        status.stringValue = (notice.map { $0 + "\n" } ?? "") + L("\(profileName) · \(VerificationWindow.stateWord(state)) · \(cases.count)/\(total) · caso: \(active) · ripetizione \(repetition) · \(elapsed) s")
        progress.doubleValue = Double(cases.count)
        details.string = cases.map { "\($0["id"] ?? ""): \($0["outcome"] ?? "") · \($0["reason"] ?? "")" }.joined(separator: "\n")
            + L("\n\nBackend: risultati per caso. Rendering nativo, download e altro Mac: non osservabili dal runner.")
        let pendingCleanup = value["cleanup_pending"] as? Bool ?? false
        start.isEnabled = !running && !pendingCleanup; stop.isEnabled = running || pendingCleanup
        profile.isEnabled = start.isEnabled
        report.isEnabled = runID != nil; export.isEnabled = runID != nil
    }

    /// The run's state in the person's words (final27m: «Rapido · finished · 15/15»).
    static func stateWord(_ state: String) -> String {
        switch state {
        case "idle": return L("inattiva")
        case "running": return L("in corso")
        case "finished": return L("finita")
        case "cancelled": return L("interrotta")
        case "error": return L("errore")
        default: return L("stato non osservabile")
        }
    }

    private var root: URL {
        FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/Earendel/Verification")
    }

    private func restoreLatestReport() {
        guard runID == nil else { return }
        let root = self.root
        DispatchQueue.global(qos: .utility).async { [weak self] in
            guard let value = Self.latestReport(in: root) else { return }
            DispatchQueue.main.async { [weak self] in
                guard let self, self.runID == nil, self.panel.isVisible else { return }
                self.render(value)
            }
        }
    }

    nonisolated private static func latestReport(in root: URL) -> [String: Any]? {
        guard let folders = try? FileManager.default.contentsOfDirectory(at: root, includingPropertiesForKeys: [.contentModificationDateKey]) else { return nil }
        let reports = folders.map { $0.appendingPathComponent("report.json") }.compactMap { url -> (URL, Date)? in
            guard let values = try? url.resourceValues(forKeys: [.contentModificationDateKey]), let date = values.contentModificationDate else { return nil }
            return (url, date)
        }.sorted { $0.1 > $1.1 }
        guard let url = reports.first?.0 else { return nil }
        do {
            let data = try Data(contentsOf: url)
            guard var value = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
                NSLog("Earendel: invalid verification report format")
                return nil
            }
            if value["state"] as? String == "running" { value["state"] = L("parziale — stato backend da verificare") }
            return value
        } catch {
            NSLog("Earendel: verification report unavailable: %@", error.localizedDescription)
            return nil
        }
    }

    @objc private func showReport() {
        guard let id = runID, id.range(of: "^[a-f0-9]{32}$", options: .regularExpression) != nil else { return }
        NSWorkspace.shared.open(root.appendingPathComponent(id).appendingPathComponent("LEGGIMI.txt"))
    }

    @objc private func exportReport() {
        guard let id = runID else { return }
        let save = NSSavePanel()
        save.title = L("Esporta verifica Earendel")
        save.message = L("Risultati finali o parziali e diagnostica del singolo run. Senza conversazioni o documenti. Nessun invio automatico.")
        save.nameFieldStringValue = "Earendel-verifica-\(id.prefix(8)).zip"
        save.beginSheetModal(for: panel) { [weak self] result in
            guard result == .OK, let destination = save.url, let self = self,
                  let resources = Bundle.main.resourceURL else { return }
            self.export.isEnabled = false
            DispatchQueue.global(qos: .utility).async {
                let process = Process()
                process.executableURL = resources.appendingPathComponent("earendel-host")
                process.arguments = ["verification", "export", "--run-id", id, "--destination", destination.path]
                process.standardOutput = FileHandle.nullDevice; process.standardError = FileHandle.nullDevice
                var success = false
                do { try process.run(); process.waitUntilExit(); success = process.terminationStatus == 0 } catch {}
                DispatchQueue.main.async {
                    self.export.isEnabled = true
                    let alert = NSAlert()
                    alert.messageText = success ? L("Report esportato") : L("Esportazione non riuscita")
                    alert.informativeText = success ? L("Archivio locale salvato. Puoi ispezionarlo prima di condividerlo.") : L("Scegli una cartella scrivibile e riprova.")
                    alert.beginSheetModal(for: self.panel)
                }
            }
        }
    }
}
