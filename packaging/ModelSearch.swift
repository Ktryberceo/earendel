import Cocoa

/// Fornitori › Arc, below the catalog (final26 point 46): «Trova altri modelli» on Hugging Face,
/// marked as not tried by Earendel, and «Aggiungi file modello» for a GGUF already on the Mac. Every
/// model shows whether it fits this Mac for each level before «Usa per» is offered. The engine
/// does the work (model_search.rs, offer_downloads.rs, role_files.rs); this view only asks it.
final class ModelSearchSection: NSObject, NSSearchFieldDelegate {
    let view = NSStackView()
    let query = SettingsControl.field("Cerca su Hugging Face: qwen, mistral, coder…")
    let searchButton = SettingsControl.button("Cerca")
    let addFile = SettingsControl.button("Aggiungi file modello…")
    private(set) var searchRow: SettingsRow!
    private(set) var results: [[String: Any]] = []
    private(set) var files: (repo: String, revision: String, list: [[String: Any]], projectors: [[String: Any]])?
    private(set) var mine: [[String: Any]] = []
    private let defaults: UserDefaults
    /// Files added from the Mac (their paths), kept for this page.
    static let addedKey = "EarendelAddedModels"

    /// One request to the host (method, path, body); the window sets it, tests replace it.
    var request: (String, String, [String: Any]?, @escaping (Int, [String: Any]?) -> Void) -> Void = { _, _, _, done in done(0, nil) }
    /// After «Usa per» succeeds: the page reads the engine again (its rows and the Arc cards).
    var onLevelChanged: (() -> Void)?
    /// The panel that picks a .gguf; the check answers without it.
    var pickFile: (@escaping (URL?) -> Void) -> Void = { done in
        let panel = NSOpenPanel()
        panel.allowedContentTypes = []
        panel.allowsOtherFileTypes = true
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.prompt = "Aggiungi"
        panel.message = "Un file .gguf di un modello. Earendel lo legge e dice se ci sta su questo Mac."
        panel.begin { done($0 == .OK ? panel.url : nil) }
    }

    init(defaults: UserDefaults) {
        self.defaults = defaults
        super.init()
        view.orientation = .vertical
        view.alignment = .leading
        view.spacing = SettingsStyle.groupSpacing
        searchButton.target = self
        searchButton.action = #selector(searchPressed(_:))
        addFile.target = self
        addFile.action = #selector(addFilePressed(_:))
        render()
    }

    /// The found models and the added files, measured for each level.
    func refresh() {
        request("GET", "/earendel/models/found", nil) { [weak self] code, value in
            guard let self else { return }
            var rows = code == 200 ? (value?["found"] as? [[String: Any]] ?? []) : []
            let added = self.defaults.stringArray(forKey: Self.addedKey) ?? []
            rows += added.filter { path in !rows.contains { $0["path"] as? String == path } }.map { ["path": $0, "file": ($0 as NSString).lastPathComponent, "added": true] }
            self.mine = rows
            self.render()
            for (index, row) in rows.enumerated() {
                guard let path = row["path"] as? String else { continue }
                var body: [String: Any] = ["gguf": path]
                if let mmproj = row["mmproj_path"] as? String { body["mmproj"] = mmproj }
                self.request("POST", "/earendel/models/inspect", body) { [weak self] code, value in
                    guard let self, self.mine.indices.contains(index) else { return }
                    if code == 200, let v = value { self.mine[index]["inspect"] = v } else { self.mine[index]["error"] = value?["error"] as? String ?? "non si legge" }
                    self.render()
                }
            }
        }
    }

    @objc func searchPressed(_ sender: Any?) {
        let words = query.stringValue.trimmingCharacters(in: .whitespaces)
        guard !words.isEmpty, let q = words.addingPercentEncoding(withAllowedCharacters: .alphanumerics) else { return }
        searchRow.say("Cerco su Hugging Face…")
        request("GET", "/earendel/models/search?q=" + q, nil) { [weak self] code, value in
            guard let self else { return }
            self.results = code == 200 ? (value?["repos"] as? [[String: Any]] ?? []) : []
            self.files = nil
            self.render()
            self.searchRow.say(code == 200 ? (self.results.isEmpty ? "Nessun modello GGUF con queste parole." : "Non provati da Earendel: leggi la licenza prima di usarli.")
                               : "Hugging Face non ha risposto: \(value?["error"] as? String ?? "riprova")", problem: code != 200)
        }
    }

    @objc func filesPressed(_ sender: NSButton) {
        guard let repo = sender.identifier?.rawValue, let encoded = repo.addingPercentEncoding(withAllowedCharacters: .alphanumerics.union(CharacterSet(charactersIn: "-._"))) else { return }
        request("GET", "/earendel/models/files?repo=" + encoded, nil) { [weak self] code, value in
            guard let self, code == 200, let v = value, let revision = v["revision"] as? String else { return }
            self.files = (repo, revision, v["files"] as? [[String: Any]] ?? [], v["projectors"] as? [[String: Any]] ?? [])
            self.render()
        }
    }

    @objc func downloadFoundPressed(_ sender: NSButton) {
        guard let files, let file = sender.identifier?.rawValue, let row = files.list.first(where: { $0["file"] as? String == file }) else { return }
        var body: [String: Any] = ["repo": files.repo, "revision": files.revision, "file": file, "size_bytes": row["size_bytes"] ?? 0, "sha256": row["sha256"] ?? ""]
        if let projector = files.projectors.first { body["mmproj"] = projector }
        request("POST", "/earendel/models/download", body) { [weak self] code, value in
            sender.title = code == 200 ? "Scarico…" : "Non partito"
            sender.isEnabled = code != 200
            if code != 200 { self?.searchRow.say(value?["error"] as? String ?? "Download non partito.", problem: true) }
        }
    }

    @objc func addFilePressed(_ sender: Any?) {
        pickFile { [weak self] url in
            guard let self, let url, url.pathExtension.lowercased() == "gguf" else { return }
            var added = self.defaults.stringArray(forKey: Self.addedKey) ?? []
            if !added.contains(url.path) { added.append(url.path) }
            self.defaults.set(added, forKey: Self.addedKey)
            self.refresh()
        }
    }

    @objc func usePressed(_ sender: NSButton) {
        guard let parts = sender.identifier?.rawValue.split(separator: "|", maxSplits: 1), parts.count == 2,
              let row = mine.first(where: { $0["path"] as? String == String(parts[1]) }) else { return }
        var body: [String: Any] = ["role": String(parts[0]), "gguf": String(parts[1])]
        if let mmproj = row["mmproj_path"] as? String { body["mmproj"] = mmproj }
        request("POST", "/earendel/models/use", body) { [weak self] code, value in
            let model = (String(parts[1]) as NSString).lastPathComponent
            self?.searchRow.say(code == 200 ? levelChangeText(value, level: String(parts[0]).prefix(1).uppercased() + parts[0].dropFirst(), model: model)
                                : "Non scelto: \(value?["error"] as? String ?? "errore \(code)")", problem: code != 200)
            if code == 200 { self?.onLevelChanged?() }
        }
    }

    // MARK: - Layout

    private func render() {
        view.arrangedSubviews.forEach { $0.removeFromSuperview() }
        let line = NSStackView(views: [query, searchButton])
        line.spacing = 8
        searchRow = searchRow ?? SettingsRow(title: "Trova altri modelli", detail: "Su Hugging Face, solo file GGUF. Non provati da Earendel.", control: line)
        var rows: [NSView] = [searchRow]
        for repo in results.prefix(20) {
            guard let name = repo["repo"] as? String else { continue }
            let licence = repo["license"] as? String ?? ""
            let button = SettingsControl.button("File…", self, #selector(filesPressed(_:)))
            button.identifier = NSUserInterfaceItemIdentifier(name)
            rows.append(SettingsRow(title: name, detail: "Non provato da Earendel · licenza " + (licence.isEmpty ? "non indicata" : licence)
                                    + ((repo["license_ok"] as? Bool) == true ? "" : " (da leggere: non è Apache 2.0 né MIT)"), control: button))
        }
        if let files {
            for file in files.list {
                guard let name = file["file"] as? String else { continue }
                let size = ByteCountFormatter.string(fromByteCount: (file["size_bytes"] as? NSNumber)?.int64Value ?? 0, countStyle: .file)
                let button = SettingsControl.button("Scarica", self, #selector(downloadFoundPressed(_:)))
                button.identifier = NSUserInterfaceItemIdentifier(name)
                rows.append(SettingsRow(title: name, detail: "\(files.repo) · \(size) · impronta SHA-256 di Hugging Face, controllata alla fine", control: button))
            }
        }
        view.addArrangedSubview(group("Trova altri modelli", rows))
        var mineRows: [NSView] = [SettingsRow(title: "Aggiungi file modello", detail: "Un .gguf che hai già sul Mac: Earendel lo legge e dice dove ci sta.", control: addFile)]
        for row in mine {
            guard let path = row["path"] as? String else { continue }
            let inspect = row["inspect"] as? [String: Any]
            let fits = inspect?["fits"] as? [String: Any] ?? [:]
            var detail = (path as NSString).abbreviatingWithTildeInPath
            if let gb = inspect?["gb"] as? NSNumber, let arch = inspect?["architecture"] as? String {
                detail += "\n\(arch) · \(String(format: "%.1f", gb.doubleValue).replacingOccurrences(of: ".", with: ",")) GB caricato · contesto \(((inspect?["ctx"] as? NSNumber)?.intValue ?? 0) / 1024)K"
            } else if let error = row["error"] as? String {
                detail += "\n" + error
            } else {
                detail += "\nLo leggo…"
            }
            let buttons: [NSView] = [("light", "Light"), ("medium", "Medium"), ("heavy", "Heavy")].compactMap { role, title in
                guard fits[role] as? Bool == true else { return nil }
                let b = SettingsControl.button("Usa per \(title)", self, #selector(usePressed(_:)))
                b.identifier = NSUserInterfaceItemIdentifier(role + "|" + path)
                return b
            }
            let control = NSStackView(views: buttons.isEmpty ? [SettingsText.label(inspect == nil ? "" : "Troppo grande", font: SettingsStyle.rowDetail, color: SettingsPalette.warning)] : buttons)
            control.orientation = .vertical
            control.alignment = .trailing
            control.spacing = 4
            let r = SettingsRow(title: row["file"] as? String ?? (path as NSString).lastPathComponent, detail: detail, control: control)
            r.identifier = NSUserInterfaceItemIdentifier("mine-" + path)
            mineRows.append(r)
        }
        view.addArrangedSubview(group("I tuoi modelli", mineRows))
    }

    private func group(_ title: String, _ rows: [NSView]) -> NSView {
        let g = SettingsGroup(title, rows)
        g.translatesAutoresizingMaskIntoConstraints = false
        DispatchQueue.main.async { [weak self] in
            guard let self, g.superview === self.view else { return }
            g.widthAnchor.constraint(equalTo: self.view.widthAnchor).isActive = true
        }
        return g
    }
}
