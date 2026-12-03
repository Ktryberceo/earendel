import Cocoa

/// Each provider's own page where an API key is created («Crea una chiave…»), verified on 2026-11-02:
/// Anthropic in platform.claude.com/docs/en/get-api-key, OpenAI in its API reference overview
/// (developers.openai.com/api/reference/overview), xAI in its quickstart (docs.x.ai/docs/tutorial).
let cloudKeyPages: [String: URL] = [
    "anthropic": URL(string: "https://platform.claude.com/settings/keys")!,
    "openai": URL(string: "https://platform.openai.com/settings/organization/api-keys")!,
    "xai": URL(string: "https://console.x.ai/team/default/api-keys")!,
]

/// Impostazioni › Modelli › Nel cloud (design docs/design/cloud-models.md §5). Everything is off
/// until the person turns it on here. Keys go from this view to the host once, then into the
/// Keychain through the model engine; the field is emptied at once and a key is never shown again.
/// The view reads and writes only `/earendel/cloud…` on the host; SettingsWindow.swift hosts it.
final class CloudSettingsView: NSView {
    private let client: WorkspaceClient
    private(set) var state: CloudState?
    /// After each state drawn: Fornitori updates its cards' lines (ProvidersPage.swift).
    var onRender: (() -> Void)?
    var onSaved: ((CloudState) -> Void)?
    weak var feedbackRow: SettingsRow?

    let master = SettingsControl.toggle(nil, nil)
    let budget = SettingsControl.popup(cloudBudgetChoices.map { L("\(dollarsText($0)) al giorno") } + [L("Altro…")], nil, nil)
    private let budgetField = SettingsControl.field("2,00", short: true)
    private let budgetSave = SettingsControl.button(L("Salva"), role: .primary)
    private let budgetBar = NSProgressIndicator()
    private(set) var masterRow: SettingsRow!
    private(set) var spentRow: SettingsRow?
    private(set) var budgetRow: SettingsRow!
    private(set) var sections: [String: ProviderSection] = [:]
    /// Opens a provider's page in the default browser; the check replaces it.
    var open: (URL) -> Void = { NSWorkspace.shared.open($0) }
    /// One request to the host (method, path, body); the check replaces it.
    var request: (String, String, [String: Any]?, @escaping (Int, [String: Any]?) -> Void) -> Void

    /// One provider's controls and rows: the key, «Collega», then its models to choose.
    final class ProviderSection {
        let enabled = SettingsControl.toggle(nil, nil)
        let key = SettingsSecureField()
        let save = SettingsControl.button(L("Salva chiave"), role: .primary)
        let edit = SettingsControl.button(L("Modifica"))
        let cancelEdit = SettingsControl.button(L("Annulla"))
        var editingKey = false
        let remove = SettingsControl.button(L("Rimuovi"), role: .danger)
        let connect = SettingsControl.button(L("Aggiorna"))
        let create = SettingsControl.button(L("Crea una chiave…"), role: .link)
        let keyEditor = NSStackView()
        var activeRow: SettingsRow!
        var keyRow: SettingsRow!
        var connectRow: SettingsRow!
        let modelsSlot = NSStackView()
        var offers: [CloudOffer] = []
        var offerSwitches: [SettingsSwitch] = []
        let label: String
        init(label: String) { self.label = label }
    }

    /// Fornitori › Endpoint personalizzati: the same flow for a server of one's own, with its address.
    let custom: Bool
    let address = SettingsControl.field(L("https://… oppure http://127.0.0.1:1234"))
    let saveAddress = SettingsControl.button(L("Salva indirizzo"), role: .primary)
    private(set) var addressRow: SettingsRow?

    init(client: WorkspaceClient, custom: Bool = false) {
        self.client = client
        self.custom = custom
        request = { method, path, body, done in
            if let body { client.send(method, path, body: body, completion: done) } else { client.request(method, path, completion: done) }
        }
        super.init(frame: .zero)
        build()
    }

    required init?(coder: NSCoder) { nil }

    // MARK: - Layout (SettingsKit.swift: the same rows as every other section)

    private func line(_ views: [NSView]) -> NSStackView {
        let r = NSStackView(views: views)
        r.orientation = .horizontal
        r.spacing = 8
        r.alignment = .centerY
        // A wrapping description resists at 750 too: without this, «Salva» shown after «Altro…»
        // was squeezed to a sliver at the row's right edge instead of the words narrowing.
        for view in views { view.setContentCompressionResistancePriority(.required, for: .horizontal) }
        return r
    }

    private func build() {
        master.target = self
        master.action = #selector(toggleMaster(_:))
        masterRow = SettingsRow(title: L("Usa i modelli cloud"), detail: L("Spenti: tutto resta sul Mac finché non li accendi."), control: master, item: settingsItem(custom ? "customEndpoint" : "cloud"))
        let page = custom
            ? SettingsPageView(title: L("Endpoint personalizzati"), summary: L("Un server compatibile con OpenAI (LM Studio, un proxy della tua azienda…): incolli l’indirizzo, la chiave se serve, premi Collega."), groups: [
                SettingsGroup(L("Endpoint personalizzati"), footnote: L("Earendel non verifica questi server: i messaggi di una chat vanno all’indirizzo che scrivi, che li tratta secondo le sue regole. Su questo Mac (http://127.0.0.1…) niente esce dal Mac e non costa niente; altrove ogni modello conta nel budget al prezzo più alto noto di OpenAI."), [masterRow]),
            ])
            : SettingsPageView(title: L("Chiavi API"), summary: L("Anthropic, OpenAI e xAI con le tue chiavi: incolli la chiave, premi Collega, scegli i modelli. Arc Light, Medium e Heavy restano sul Mac."), groups: [
                SettingsGroup(L("Chiavi API"), footnote: L("Si scelgono nel selettore della chat, nel gruppo «Nel cloud». Con un modello cloud i messaggi di quella chat escono dal Mac e vanno al fornitore; i progetti e i loro file restano sul Mac. Se il cloud non risponde o il budget di oggi è finito, risponde Arc sul Mac e te lo dice."), [masterRow]),
            ])
        let providers = custom ? [("custom", "Endpoint", L("facoltativa"))] : [("anthropic", "Anthropic", L("sk-ant-…")), ("openai", "OpenAI", L("sk-…")), ("xai", "xAI (Grok)", L("xai-…"))]
        for (id, label, placeholder) in providers {
            let s = ProviderSection(label: label)
            for (control, action) in [(s.enabled, #selector(toggleProvider(_:))), (s.save, #selector(saveKey(_:))), (s.remove, #selector(removeKey(_:))), (s.edit, #selector(editKey(_:))), (s.cancelEdit, #selector(editKey(_:))),
                                      (s.connect, #selector(connectPressed(_:))), (s.create, #selector(createPressed(_:)))] as [(NSControl, Selector)] {
                control.target = self
                control.action = action
                control.identifier = NSUserInterfaceItemIdentifier(id)
            }
            s.key.placeholderString = L("Incolla la chiave (\(placeholder))")
            s.key.translatesAutoresizingMaskIntoConstraints = false
            s.key.widthAnchor.constraint(equalToConstant: SettingsStyle.fieldWidth).isActive = true
            s.keyEditor.orientation = .vertical
            s.keyEditor.alignment = .leading
            s.keyEditor.spacing = 6
            s.keyEditor.addArrangedSubview(line([s.key, s.save]))
            let keyActions = line([s.cancelEdit, s.remove])
            if cloudKeyPages[id] != nil {
                (s.create as? SettingsButton)?.symbol = "arrow.up.right"
                keyActions.insertArrangedSubview(s.create, at: 0)
            }
            s.keyEditor.addArrangedSubview(keyActions)
            s.keyRow = SettingsRow(title: L("Chiave API"), detail: L("Nessuna chiave"), control: nil, below: s.keyEditor, accessory: s.edit)
            s.connectRow = SettingsRow(title: L("Modelli di \(label)"), detail: "", control: nil, accessory: s.connect)
            s.modelsSlot.orientation = .vertical
            s.modelsSlot.alignment = .leading
            s.modelsSlot.spacing = 0
            sections[id] = s
            s.activeRow = SettingsRow(title: L("Attivo"), detail: L("Le chat possono scegliere i modelli di \(label)."), control: s.enabled)
            var rows: [NSView] = [s.activeRow, s.keyRow, s.connectRow, s.modelsSlot]
            if custom {
                saveAddress.target = self
                saveAddress.action = #selector(saveAddressPressed(_:))
                let line = NSStackView(views: [address, saveAddress])
                line.spacing = 8
                let row = SettingsRow(title: L("Indirizzo"), detail: L("Quello che il server dice per l’API compatibile con OpenAI, senza /v1."), control: line)
                addressRow = row
                rows.insert(row, at: 1)
                s.keyRow.say(L("Facoltativa: solo se il server la chiede."))
            }
            let group = SettingsGroup(custom ? L("Il tuo endpoint") : label, rows)
            page.stack.addArrangedSubview(group)
            group.widthAnchor.constraint(equalTo: page.stack.widthAnchor).isActive = true
            s.modelsSlot.widthAnchor.constraint(equalTo: group.widthAnchor).isActive = true
        }
        if custom {
            addSubview(page)
            NSLayoutConstraint.activate([
                page.topAnchor.constraint(equalTo: topAnchor), page.bottomAnchor.constraint(equalTo: bottomAnchor),
                page.leadingAnchor.constraint(equalTo: leadingAnchor), page.trailingAnchor.constraint(equalTo: trailingAnchor),
            ])
            render()
            return
        }
        budget.target = self
        budget.action = #selector(budgetChosen(_:))
        budgetSave.target = self
        budgetSave.action = #selector(saveBudget(_:))
        budgetBar.isIndeterminate = false
        budgetBar.minValue = 0
        budgetBar.maxValue = 1
        budgetBar.style = .bar
        budgetBar.translatesAutoresizingMaskIntoConstraints = false
        budgetBar.widthAnchor.constraint(equalToConstant: 160).isActive = true
        budgetField.isHidden = true
        budgetSave.isHidden = true
        budgetRow = SettingsRow(title: L("Budget giornaliero"), detail: "", control: line([budget, budgetField, budgetSave]))
        spentRow = SettingsRow(title: L("Speso oggi"), detail: "", control: budgetBar)
        let budgetGroup = SettingsGroup("Budget", footnote: L("I fornitori fatturano in dollari. Arrivato al budget, le chat cloud rispondono con Arc sul Mac fino a domani."), [
            budgetRow, spentRow!,
        ])
        page.stack.addArrangedSubview(budgetGroup)
        budgetGroup.widthAnchor.constraint(equalTo: page.stack.widthAnchor).isActive = true
        addSubview(page)
        NSLayoutConstraint.activate([
            page.topAnchor.constraint(equalTo: topAnchor), page.bottomAnchor.constraint(equalTo: bottomAnchor),
            page.leadingAnchor.constraint(equalTo: leadingAnchor), page.trailingAnchor.constraint(equalTo: trailingAnchor),
        ])
        render()
    }

    // MARK: - State

    /// Reads the settings again; the first row then says whether the cloud is on, unless it shows
    /// why a save failed (`keepMessage`).
    func reload(keepMessage: Bool = false) {
        request("GET", "/earendel/cloud", nil) { [weak self] code, value in
            guard let self else { return }
            if code == 200, let s = CloudState(value) {
                self.state = s
                self.render()
                if !keepMessage { self.say(self.masterDetail) }
            } else {
                self.say(code == 404 ? L("Il motore dei modelli in uso non ha il cloud (serve il motore integrato di Earendel).") : L("Impostazioni cloud non disponibili (\(code))."), error: true)
            }
        }
    }

    /// The first row's description: what «Usa i modelli cloud» does now (final27f: it said «Spenti»
    /// while on).
    private var masterDetail: String {
        state?.enabled == true ? L("Accesi: ogni chat può scegliere un modello cloud nel selettore, nel gruppo «Nel cloud».")
                               : L("Spenti: tutto resta sul Mac finché non li accendi.")
    }

    func apply(_ updated: CloudState) {
        state = updated
        render()
    }

    private func render() {
        let s = state
        master.state = s?.enabled == true ? .on : .off
        master.isEnabled = s != nil
        for (id, section) in sections {
            let p = s?.providers.first { $0.id == id }
            // «Attivo» needs the page's «Usa i modelli cloud» on (founder decision, final27d: that switch
            // stays the one gate) and the key or the address; its row says which is missing.
            let ready = id == "custom" ? !(p?.baseURL ?? "").isEmpty : p?.hasKey == true
            section.enabled.state = p?.enabled == true ? .on : .off
            section.enabled.isEnabled = s?.enabled == true && ready
            section.activeRow.say(s?.enabled != true ? L("Accendi prima «Usa i modelli cloud», in cima alla pagina: poi accendi \(section.label) da qui.")
                                  : !ready ? (id == "custom" ? L("Salva prima l’indirizzo: poi lo accendi da qui.") : L("Salva prima la chiave: poi lo accendi da qui."))
                                  : L("Le chat possono scegliere i modelli di \(section.label)."))
            if id == "custom" {
                if address.currentEditor() == nil { address.stringValue = p?.baseURL ?? "" }
                section.connect.isEnabled = !(p?.baseURL ?? "").isEmpty
            } else {
                section.keyRow.say(p?.hasKey == true ? L("Salvata nel Portachiavi di macOS: non si vede più.") : L("Nessuna chiave"))
                section.remove.isHidden = p?.hasKey != true
                section.connect.isEnabled = p?.hasKey == true
            }
            let saved = p?.hasKey == true
            if !saved { section.editingKey = false }
            section.key.isHidden = saved && !section.editingKey
            section.edit.isHidden = !saved || section.editingKey
            section.save.isHidden = section.key.isHidden
            section.cancelEdit.isHidden = !section.editingKey
            section.remove.isHidden = !saved || !section.editingKey
            section.keyEditor.isHidden = saved && !section.editingKey
            section.connectRow.isHidden = !ready
            section.modelsSlot.isHidden = !ready
            if !ready {
                section.offers = []
                showOffers(id)
            }
            if section.offers.isEmpty {
                section.modelsSlot.arrangedSubviews.forEach { $0.removeFromSuperview() }
                for model in ready ? (p?.models ?? []) : [] {
                    let toggle = SettingsControl.toggle(self, #selector(savedModelToggled(_:)))
                    toggle.identifier = NSUserInterfaceItemIdentifier("\(id)/\(model.id)")
                    toggle.setAccessibilityLabel(model.label)
                    toggle.state = .on
                    let row = SettingsRow(title: model.label, detail: cloudPriceText(model), control: toggle)
                    section.modelsSlot.addArrangedSubview(row)
                    row.widthAnchor.constraint(equalTo: section.modelsSlot.widthAnchor).isActive = true
                }
                section.connectRow.say(L("Aggiorna l’elenco dei modelli disponibili."))
            }
        }
        if let s, !custom {
            let quick = cloudBudgetChoices.firstIndex { abs($0 - s.budget) < 0.005 }
            if budgetField.isHidden || budgetField.currentEditor() == nil {
                budget.selectItem(at: quick ?? cloudBudgetChoices.count)
                budgetField.isHidden = quick != nil
                budgetSave.isHidden = quick != nil
                budgetField.stringValue = dollarsText(s.budget).replacingOccurrences(of: " $", with: "").replacingOccurrences(of: "$", with: "")
            }
            budgetRow.say(s.calls == 1 ? L("\(cloudBudgetText(s)) · 1 richiesta") : L("\(cloudBudgetText(s)) · \(s.calls) richieste"))
            budgetBar.doubleValue = cloudBudgetFraction(s)
        }
        onRender?()
    }

    /// The offers after «Collega»: one switch per model, its name, a line about it and its price.
    private func showOffers(_ id: String) {
        guard let section = sections[id] else { return }
        section.modelsSlot.arrangedSubviews.forEach { $0.removeFromSuperview() }
        section.offerSwitches = []
        for (index, offer) in section.offers.enumerated() {
            let toggle = SettingsControl.toggle(self, #selector(offerToggled(_:)))
            toggle.identifier = NSUserInterfaceItemIdentifier("\(id):\(index)")
            toggle.setAccessibilityLabel(offer.label)
            toggle.state = offer.chosen ? .on : .off
            section.offerSwitches.append(toggle)
            let row = SettingsRow(title: offer.label, detail: offer.priceLine, control: toggle)
            row.identifier = NSUserInterfaceItemIdentifier("offer-\(offer.id)")
            let rule = SettingsSeparator()
            section.modelsSlot.addArrangedSubview(rule)
            rule.widthAnchor.constraint(equalTo: section.modelsSlot.widthAnchor).isActive = true
            section.modelsSlot.addArrangedSubview(row)
            row.widthAnchor.constraint(equalTo: section.modelsSlot.widthAnchor).isActive = true
        }
    }

    /// The outcome of the last action, in the first row's description (an error in orange).
    private func say(_ text: String, error: Bool = false) {
        (feedbackRow ?? masterRow).say(text, problem: error)
    }

    var message: String { masterRow.detailLabel.stringValue }

    /// `done` says what the action did; the row then says whether the cloud is on, since this is
    /// the row of «Usa i modelli cloud» (final27: «xAI spento.» left it unsaid). Nil: the master's
    /// own switch, whose detail already says it.
    private func post(_ path: String, _ body: [String: Any], done: String?) {
        request("POST", path, body) { [weak self] code, value in
            guard let self else { return }
            if code == 200, let s = CloudState(value) {
                self.apply(s)
                self.onSaved?(s)
                self.say(done.map { $0 + " " + (s.enabled ? L("Modelli cloud: accesi.") : L("Modelli cloud: spenti.")) } ?? self.masterDetail)
            } else {
                let error = (value?["error"] as? String) ?? (value?["reason"] as? String) ?? L("errore \(code)")
                self.say(L("Non salvato: \(error)"), error: true)
                self.reload(keepMessage: true)
            }
        }
    }

    // MARK: - Actions

    @objc private func toggleMaster(_ sender: SettingsSwitch) {
        let on = sender.state == .on
        post("/earendel/cloud/config", ["enabled": on], done: nil)
    }

    @objc private func createPressed(_ sender: NSButton) {
        guard let id = sender.identifier?.rawValue, let page = cloudKeyPages[id] else { return }
        open(page)
    }

    @objc private func toggleProvider(_ sender: SettingsSwitch) {
        guard let id = sender.identifier?.rawValue else { return }
        let on = sender.state == .on
        let label = sections[id]?.label ?? id
        post("/earendel/cloud/config", [id: ["enabled": on]], done: on ? L("\(label) acceso: scegli il modello di ogni chat dal selettore, nel gruppo «Nel cloud».") : L("\(label) spento."))
    }

    @objc private func editKey(_ sender: NSButton) {
        guard let id = sender.identifier?.rawValue, let section = sections[id] else { return }
        section.editingKey = sender === section.edit
        section.key.stringValue = ""
        render()
        if section.editingKey { section.key.window?.makeFirstResponder(section.key) }
    }

    @objc private func saveKey(_ sender: NSButton) {
        guard let id = sender.identifier?.rawValue, let section = sections[id] else { return }
        let key = section.key.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        // The field is emptied before the request leaves: the key stays on screen no longer.
        section.key.stringValue = ""
        guard !key.isEmpty else { return say(L("Incolla prima la chiave."), error: true) }
        section.editingKey = false
        section.offers = []
        post("/earendel/cloud/key", ["provider": id, "key": key], done: L("Chiave salvata nel Portachiavi di macOS."))
    }

    @objc private func removeKey(_ sender: NSButton) {
        guard let id = sender.identifier?.rawValue else { return }
        let label = sections[id]?.label ?? id
        SettingsConfirm.ask(sender.window, title: L("Rimuovere la chiave di \(label)?"),
                            text: L("Le chat che usano \(label) risponderanno con Arc sul Mac finché non ne salvi un’altra."), action: L("Rimuovi la chiave")) { [weak self] in
            self?.post("/earendel/cloud/key", ["provider": id, "remove": true], done: L("Chiave rimossa dal Portachiavi."))
        }
    }

    /// «Collega»: the provider's own list for this key, priced by Earendel's table.
    @objc func connectPressed(_ sender: NSButton) {
        guard let id = sender.identifier?.rawValue, let section = sections[id] else { return }
        section.connectRow.say(L("Chiedo a \(section.label) quali modelli può usare la tua chiave…"))
        request("POST", "/earendel/cloud/connect", ["provider": id]) { [weak self] code, value in
            guard let self else { return }
            guard code == 200, let offers = CloudOffer.list(value) else {
                let error = (value?["error"] as? String) ?? (value?["reason"] as? String) ?? L("errore \(code)")
                return section.connectRow.say(L("Non collegato: \(error)"), problem: true)
            }
            // A first «Collega» picks the provider's suggested model.
            let first = !offers.contains(where: \.chosen)
            section.offers = offers.map { var o = $0; if first && o.suggested { o.chosen = true }; return o }
            switch offers.count {
            case 0: section.connectRow.say(L("\(section.label) non offre modelli di chat a questa chiave."))
            case 1: section.connectRow.say(L("1 modello per la tua chiave. Puoi accenderlo nel selettore della chat."))
            default: section.connectRow.say(L("\(offers.count) modelli per la tua chiave. Accendi quelli che vuoi nel selettore della chat."))
            }
            self.showOffers(id)
            if first && section.offers.contains(where: \.chosen) { self.saveOffers(id) }
        }
    }

    @objc private func savedModelToggled(_ sender: SettingsSwitch) {
        guard sender.state == .off, let parts = sender.identifier?.rawValue.split(separator: "/", maxSplits: 1),
              parts.count == 2, let provider = state?.providers.first(where: { $0.id == String(parts[0]) }) else { return }
        let remaining = provider.models.filter { $0.id != String(parts[1]) }.map { ["id": $0.id, "label": $0.label] }
        post("/earendel/cloud/config", [provider.id: ["models": remaining]], done: nil)
    }

    @objc func offerToggled(_ sender: SettingsSwitch) {
        guard let parts = sender.identifier?.rawValue.split(separator: ":"), parts.count == 2, let section = sections[String(parts[0])],
              let index = Int(parts[1]), section.offers.indices.contains(index) else { return }
        section.offers[index].chosen = sender.state == .on
        saveOffers(String(parts[0]))
    }

    /// Saves the chosen models: id and name only, the engine prices them from its table.
    private func saveOffers(_ id: String) {
        guard let section = sections[id] else { return }
        post("/earendel/cloud/config", [id: ["enabled": true, "models": cloudChoice(section.offers)]],
             done: L("Modelli di \(section.label) salvati: compaiono nel selettore della chat, nel gruppo «Nel cloud»."))
    }

    @objc func saveAddressPressed(_ sender: Any?) {
        let url = address.stringValue.trimmingCharacters(in: .whitespaces)
        guard url.hasPrefix("https://") || url.hasPrefix("http://127.0.0.1") || url.hasPrefix("http://localhost") || url.hasPrefix("http://[::1]") else {
            return addressRow?.say(L("L’indirizzo inizia con https://, oppure con http://127.0.0.1 per un server su questo Mac."), problem: true) ?? ()
        }
        if url != state?.providers.first(where: { $0.id == "custom" })?.baseURL {
            sections["custom"]?.offers = []
        }
        post("/earendel/cloud/config", ["custom": ["base_url": url, "enabled": true]], done: L("Indirizzo salvato."))
    }

    @objc func budgetChosen(_ sender: Any?) {
        let index = budget.indexOfSelectedItem
        if cloudBudgetChoices.indices.contains(index) {
            budgetField.isHidden = true
            budgetSave.isHidden = true
            post("/earendel/cloud/config", ["daily_budget_usd": cloudBudgetChoices[index]], done: L("Budget salvato."))
        } else {
            budgetField.isHidden = false
            budgetSave.isHidden = false
            budgetField.window?.makeFirstResponder(budgetField)
        }
    }

    @objc private func saveBudget(_ sender: Any?) {
        guard let value = parseBudget(budgetField.stringValue) else {
            return say(L("Scrivi un budget da 0 a 500 dollari, per esempio 2 o 2,50."), error: true)
        }
        post("/earendel/cloud/config", ["daily_budget_usd": value], done: L("Budget salvato."))
    }
}
