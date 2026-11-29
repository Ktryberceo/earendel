import Cocoa

/// Fornitori › Arc, below the catalog (final26 point 46): «Trova altri modelli» on Hugging Face,
/// marked as not tried by Earendel, and «Aggiungi file modello» for a GGUF already on the Mac. Every
/// model shows whether it fits this Mac for each level before «Usa per» is offered. The engine
/// does the work (model_search.rs, offer_downloads.rs, role_files.rs); this view only asks it.
/// The line after «Usa per» when the engine did not answer 200. No reply at all is not a refusal: the
/// engine may have saved the choice after the app stopped waiting, so the caller reads the models again.
/// The engine's own words for a refusal, «errore 400» in the app's language when it gave none.
func engineReason(_ code: Int, _ value: [String: Any]?) -> String {
    value?["error"] as? String ?? value?["reason"] as? String ?? L("errore \(code)")
}

func levelUseFailure(_ code: Int, _ value: [String: Any]?) -> String {
    if code == 0 { return L("Il motore non ha risposto in tempo: rileggo i modelli in uso.") }
    return L("Non scelto: \(engineReason(code, value))")
}

final class ModelSearchSection: NSObject, NSSearchFieldDelegate {
    let view = NSStackView()
    let query = SettingsControl.field(L("Cerca su Hugging Face: qwen, mistral, coder…"))
    let searchButton = SettingsControl.button(L("Cerca"))
    let addFile = SettingsControl.button(L("Aggiungi file modello…"))
    private(set) var searchRow: SettingsRow!
    private(set) var results: [[String: Any]] = []
    private(set) var files: (repo: String, revision: String, list: [[String: Any]], projectors: [[String: Any]])?
    private(set) var mine: [[String: Any]] = []
    private let defaults: UserDefaults
    /// Files added from the Mac (their paths), kept for this page.
    static let addedKey = "EarendelAddedModels"

    /// One request to the host (method, path, body); the window sets it, tests replace it.
    var request: (String, String, [String: Any]?, @escaping (Int, [String: Any]?) -> Void) -> Void = { _, _, _, done in done(0, nil) }
    /// The level («light»…) whose file is this path now, from «Questo Mac»; the window sets it.
    var levelUsing: (String) -> String? = { _ in nil }
    /// After a removal: the page reads the engine again (Questo Mac, the catalog).
    var onRemoved: () -> Void = {}
    /// After «Usa per» succeeds: the page reads the engine again (its rows and the Arc cards).
    var onLevelChanged: (() -> Void)?
    /// The panel that picks a .gguf; the check answers without it.
    var pickFile: (@escaping (URL?) -> Void) -> Void = { done in
        let panel = NSOpenPanel()
        panel.allowedContentTypes = []
        panel.allowsOtherFileTypes = true
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.prompt = L("Aggiungi")
        panel.message = L("Un file .gguf di un modello. Earendel lo legge e dice se ci sta su questo Mac.")
        panel.begin { done($0 == .OK ? panel.url : nil) }
    }

    init(defaults: UserDefaults) {
        self.defaults = defaults
        super.init()
        view.orientation = .vertical
        view.alignment = .leading
        view.spacing = 32
        searchButton.target = self
        searchButton.action = #selector(searchPressed(_:))
        addFile.target = self
        addFile.action = #selector(addFilePressed(_:))
        (addFile as? SettingsButton)?.symbol = "folder.badge.plus"
        (searchButton as? SettingsButton)?.symbol = "magnifyingglass"
        query.constraints.first { $0.firstAttribute == .width && $0.secondItem == nil }?.constant = 420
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
            self.measured += 1
            self.render()
            self.measure(from: 0, round: self.measured)
        }
    }

    /// Each refresh's round of measures; an older round stops when a newer one starts.
    private var measured = 0

    /// One file at a time: the engine starts a llama-server to measure each one (audit 2026-11-29:
    /// every file at once, each competing for memory and for the host's time limit).
    private func measure(from index: Int, round: Int) {
        guard round == measured, mine.indices.contains(index) else { return }
        guard let path = mine[index]["path"] as? String else { return measure(from: index + 1, round: round) }
        var body: [String: Any] = ["gguf": path]
        if let mmproj = mine[index]["mmproj_path"] as? String { body["mmproj"] = mmproj }
        request("POST", "/earendel/models/inspect", body) { [weak self] code, value in
            guard let self, round == self.measured, self.mine.indices.contains(index) else { return }
            if code == 200, let v = value { self.mine[index]["inspect"] = v } else { self.mine[index]["error"] = value?["error"] as? String ?? L("non si legge") }
            self.render()
            self.measure(from: index + 1, round: round)
        }
    }

    @objc func searchPressed(_ sender: Any?) {
        let words = query.stringValue.trimmingCharacters(in: .whitespaces)
        guard !words.isEmpty, let q = words.addingPercentEncoding(withAllowedCharacters: .alphanumerics) else { return }
        searchRow.say(L("Cerco su Hugging Face…"))
        request("GET", "/earendel/models/search?q=" + q, nil) { [weak self] code, value in
            guard let self else { return }
            self.results = code == 200 ? (value?["repos"] as? [[String: Any]] ?? []) : []
            self.files = nil
            self.render()
            self.searchRow.say(code == 200 ? (self.results.isEmpty ? L("Nessun modello GGUF con queste parole.") : L("Non provati da Earendel: leggi la licenza prima di usarli."))
                               : L("Hugging Face non ha risposto: \(value?["error"] as? String ?? "riprova")"), problem: code != 200)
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
            sender.title = code == 200 ? L("Scarico…") : L("Non partito")
            sender.isEnabled = code != 200
            if code != 200 { self?.searchRow.say(value?["error"] as? String ?? L("Download non partito."), problem: true) }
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
                                : levelUseFailure(code, value), problem: code != 200)
            // No reply at all: the engine may still have saved the choice, so the page reads it again.
            if code == 200 || code == 0 { self?.onLevelChanged?() }
        }
    }

    /// «Rimuovi»: a model Earendel downloaded is deleted by the engine; a file added from the Mac only
    /// leaves this list, its file stays. Either way a level using it goes back to Arc's own model.
    @objc func removePressed(_ sender: NSButton) {
        guard let path = sender.identifier?.rawValue.split(separator: "|", maxSplits: 1).last.map(String.init),
              let row = mine.first(where: { $0["path"] as? String == path }) else { return }
        let added = row["added"] as? Bool == true
        let name = row["file"] as? String ?? (path as NSString).lastPathComponent
        let level = levelUsing(path)
        let levelTitle = level.map { $0.prefix(1).uppercased() + $0.dropFirst() }
        let size = (row["size_bytes"] as? NSNumber)?.doubleValue ?? ((try? FileManager.default.attributesOfItem(atPath: path)[.size]) as? NSNumber)?.doubleValue ?? 0
        let text = (added ? L("Lo togli solo da questo elenco: il file resta sul Mac, dove l’hai messo.")
                          : L("Si liberano \(L10n.number(size / 1e9, digits: 1) + " GB") sul disco."))
            + (levelTitle.map { L(" Arc \($0) lo sta usando: torna prima al modello di Arc.") } ?? "")
        SettingsConfirm.ask(view.window, title: added ? L("Togliere \(name) dall’elenco?") : L("Rimuovere \(name)?"), text: text, action: added ? L("Togli") : L("Rimuovi")) { [weak self] in
            guard let self else { return }
            if added {
                let forget = {
                    self.defaults.set((self.defaults.stringArray(forKey: Self.addedKey) ?? []).filter { $0 != path }, forKey: Self.addedKey)
                    self.searchRow.say(L("\(name) tolto dall’elenco. Il file resta sul Mac."))
                    self.refresh()
                    self.onRemoved()
                }
                guard let level else { return forget() }
                self.request("POST", "/earendel/models/use", ["role": level, "reset": true]) { code, value in
                    if code == 200 { forget() } else { self.searchRow.say(L("Non tolto: \(engineReason(code, value))"), problem: true) }
                }
                return
            }
            self.request("POST", "/earendel/models/remove", ["gguf": path]) { code, value in
                if code != 200 {
                    self.searchRow.say(L("Non rimosso: \(engineReason(code, value))"), problem: true)
                } else if value?["waiting"] as? Bool == true {
                    self.searchRow.say(L("\(name) si rimuove appena finisce il lavoro in corso."))
                } else {
                    self.searchRow.say(L("\(name) rimosso dal Mac."))
                }
                self.refresh()
                self.onRemoved()
            }
        }
    }

    // MARK: - Layout

    private func render() {
        view.arrangedSubviews.forEach { $0.removeFromSuperview() }
        // The search line is made once: a new stack each time would take the field out of the row.
        if searchRow == nil {
            let line = NSStackView(views: [query, searchButton])
            line.spacing = 8
            searchRow = SettingsRow(title: L("Cerca su Hugging Face"), detail: L("Solo file GGUF. Non provati da Earendel: leggi la licenza prima di usarli."), control: nil, below: line)
        }
        var rows: [NSView] = [searchRow]
        for repo in results.prefix(20) {
            guard let name = repo["repo"] as? String else { continue }
            let licence = repo["license"] as? String ?? ""
            let button = SettingsControl.button(L("File…"), self, #selector(filesPressed(_:)))
            button.identifier = NSUserInterfaceItemIdentifier(name)
            let ok = (repo["license_ok"] as? Bool) == true
            let badges = SettingsBadge.row([SettingsBadge(L("Non provato da Earendel")),
                                            SettingsBadge(L("Licenza ") + (licence.isEmpty ? L("non indicata") : licence), tone: ok ? .neutral : .bad)])
            rows.append(SettingsRow(title: name, detail: ok ? "" : L("Da leggere: non è Apache 2.0 né MIT."), control: button, below: badges))
        }
        if let files {
            for file in files.list {
                guard let name = file["file"] as? String else { continue }
                let size = L10n.size((file["size_bytes"] as? NSNumber)?.int64Value ?? 0)
                let button = SettingsControl.button(L("Scarica · \(size)"), self, #selector(downloadFoundPressed(_:))) as! SettingsButton
                button.symbol = "arrow.down.to.line"
                button.identifier = NSUserInterfaceItemIdentifier(name)
                rows.append(SettingsRow(title: name, detail: L("\(files.repo) · impronta SHA-256 di Hugging Face, controllata alla fine"), control: button))
            }
        }
        add(group(L("Trova altri modelli"), symbol: "magnifyingglass", accessory: addFile,
                                      note: L("Cerca in tutto Hugging Face. Earendel misura ogni modello per questo Mac, ma non li ha provati."), rows))
        var mineRows: [NSView] = []
        for row in mine {
            guard let path = row["path"] as? String else { continue }
            let inspect = row["inspect"] as? [String: Any]
            let fits = inspect?["fits"] as? [String: Any] ?? [:]
            var badges: [SettingsBadge] = []
            // The file's place is a hover away (final26 point 7: «…/blobs/sha256-…» in sight).
            var detail = ""
            if let gb = inspect?["gb"] as? NSNumber, let arch = inspect?["architecture"] as? String {
                let anywhere = ["light", "medium", "heavy"].contains { fits[$0] as? Bool == true }
                badges = [SettingsBadge(anywhere ? L("Ci sta sul tuo Mac") : L("Troppo grande per questo Mac"), tone: anywhere ? .good : .bad, symbol: anywhere ? "checkmark.circle" : "xmark.octagon"),
                          SettingsBadge(L("\(L10n.number(gb.doubleValue, digits: 1)) GB caricato")),
                          SettingsBadge(L("Contesto fino a \(((inspect?["ctx"] as? NSNumber)?.intValue ?? 0) / 1024)K")), SettingsBadge(arch)]
            } else if let error = row["error"] as? String {
                detail = error
            } else {
                detail = L("Lo leggo…")
            }
            let buttons: [NSView] = [("light", "Light"), ("medium", "Medium"), ("heavy", "Heavy")].compactMap { role, title in
                guard fits[role] as? Bool == true else { return nil }
                let b = SettingsControl.button(L("Usa per \(title)"), self, #selector(usePressed(_:)))
                b.identifier = NSUserInterfaceItemIdentifier(role + "|" + path)
                return b
            }
            let trash = SettingsControl.button("", self, #selector(removePressed(_:))) as! SettingsButton
            trash.symbol = "trash"
            trash.role = .link
            trash.toolTip = row["added"] as? Bool == true ? L("Togli dall’elenco") : L("Rimuovi dal Mac")
            trash.identifier = NSUserInterfaceItemIdentifier("remove|" + path)
            let control = NSStackView(views: buttons + [trash])
            control.orientation = .vertical
            control.alignment = .trailing
            control.spacing = 4
            let r = SettingsRow(title: row["file"] as? String ?? (path as NSString).lastPathComponent, detail: detail, control: control,
                                below: badges.isEmpty ? nil : SettingsBadge.row(badges))
            r.identifier = NSUserInterfaceItemIdentifier("mine-" + path)
            r.toolTip = (path as NSString).abbreviatingWithTildeInPath
            mineRows.append(r)
        }
        if !mineRows.isEmpty {
            add(group(L("I tuoi modelli"), symbol: "externaldrive", accessory: nil,
                                          note: L("Scaricati da Hugging Face o aggiunti dal Mac: «Usa per» solo dove ci stanno."), mineRows))
        }
    }

    private func add(_ group: NSView) {
        view.addArrangedSubview(group)
        group.widthAnchor.constraint(equalTo: view.widthAnchor).isActive = true
    }

    private func group(_ title: String, symbol: String, accessory: NSView?, note: String, _ rows: [NSView]) -> NSView {
        SettingsGroup(title, footnote: note, style: .list(symbol: symbol, tag: nil, accessory: accessory), rows)
    }
}
