import Cocoa

/// Impostazioni › Modelli › Nel cloud (design docs/design/cloud-models.md §5). Everything is off
/// until the person turns it on here. Keys go from this view to the host once, then into the
/// Keychain through the model engine; the field is emptied at once and a key is never shown again.
/// The view reads and writes only `/earendel/cloud…` on the host; SettingsWindow.swift hosts it.
final class CloudSettingsView: NSView {
    private let client: WorkspaceClient
    private var state: CloudState?

    let master = SettingsControl.toggle(nil, nil)
    private let budgetField = SettingsControl.field("2,00", short: true)
    private let budgetSave = SettingsControl.button("Salva", role: .primary)
    private let budgetBar = NSProgressIndicator()
    private var masterRow: SettingsRow!
    private var budgetRow: SettingsRow!
    private(set) var sections: [String: ProviderSection] = [:]
    /// «Account»: ChatGPT with the plan, and why Anthropic and xAI need a key (ProviderAccounts.swift).
    private(set) var accounts: ProviderAccounts!

    /// One provider's controls and rows.
    final class ProviderSection {
        let enabled = SettingsControl.toggle(nil, nil)
        let key = NSSecureTextField(string: "")
        let save = SettingsControl.button("Salva chiave", role: .primary)
        let remove = SettingsControl.button("Rimuovi", role: .danger)
        let addID = NSTextField(string: "")
        let addInput = NSTextField(string: "")
        let addOutput = NSTextField(string: "")
        let addFrom = NSTextField(string: "")
        let addFactor = NSTextField(string: "")
        var keyRow: SettingsRow!
        var modelsRow: SettingsRow!
        let label: String
        init(label: String) { self.label = label }
    }

    init(client: WorkspaceClient) {
        self.client = client
        super.init(frame: .zero)
        build()
    }

    required init?(coder: NSCoder) { nil }

    // MARK: - Layout (SettingsKit.swift: the same rows as every other section)

    private func sized(_ field: NSTextField, _ width: CGFloat, _ placeholder: String) -> NSTextField {
        field.placeholderString = placeholder
        field.translatesAutoresizingMaskIntoConstraints = false
        field.widthAnchor.constraint(equalToConstant: width).isActive = true
        return field
    }

    private func line(_ views: [NSView]) -> NSStackView {
        let r = NSStackView(views: views)
        r.orientation = .horizontal
        r.spacing = 8
        r.alignment = .centerY
        return r
    }

    private func build() {
        master.target = self
        master.action = #selector(toggleMaster(_:))
        masterRow = SettingsRow(title: "Usa i modelli cloud", detail: "Spenti finché non li accendi.", control: master, item: settingsItem("cloud"))
        var groups = [SettingsGroup("Modelli cloud", footnote: "Quando una chat usa un modello cloud, i suoi messaggi escono dal Mac e vanno al fornitore scelto, che li tratta secondo le sue regole. I progetti e i loro file restano sempre sul Mac. Se il cloud non risponde, o il budget di oggi è finito, risponde Arc sul Mac e te lo dice.", [masterRow])]
        accounts = ProviderAccounts(client: client, host: self) { [weak self] in self?.reload() }
        groups += accounts.groups
        for (id, label, placeholder) in [("anthropic", "Anthropic", "sk-ant-…"), ("openai", "OpenAI", "sk-…"), ("xai", "xAI (Grok)", "xai-…")] {
            let s = ProviderSection(label: label)
            for (control, action) in [(s.enabled, #selector(toggleProvider(_:))), (s.save, #selector(saveKey(_:))), (s.remove, #selector(removeKey(_:)))] as [(NSControl, Selector)] {
                control.target = self
                control.action = action
                control.identifier = NSUserInterfaceItemIdentifier(id)
            }
            _ = sized(s.key, SettingsStyle.fieldWidth, "Incolla la chiave (\(placeholder))")
            s.keyRow = SettingsRow(title: "Chiave API", detail: "Nessuna chiave", control: line([s.key, s.save, s.remove]))
            let prices = NSButton(title: "Prezzi ufficiali", target: self, action: #selector(openPrices(_:)))
            prices.bezelStyle = .inline
            prices.identifier = NSUserInterfaceItemIdentifier(id)
            prices.toolTip = cloudPricingURL(id)?.absoluteString
            s.modelsRow = SettingsRow(title: "Modelli", detail: "", control: prices)
            let add = SettingsControl.button("Aggiungi", self, #selector(addModel(_:)))
            add.identifier = NSUserInterfaceItemIdentifier(id)
            let entry = NSStackView(views: [
                line([sized(s.addID, 150, id == "anthropic" ? "claude-…" : id == "xai" ? "grok-…" : "gpt-…"), sized(s.addInput, 96, "$ / M ingresso"), sized(s.addOutput, 96, "$ / M uscita")]),
                line([sized(s.addFrom, 150, "da token (facoltativo)"), sized(s.addFactor, 96, "× prezzo"), add]),
            ])
            entry.orientation = .vertical
            entry.alignment = .trailing
            entry.spacing = 6
            sections[id] = s
            groups.append(SettingsGroup(label, [
                SettingsRow(title: "Attivo", detail: "Le chat possono scegliere i modelli di \(label).", control: s.enabled),
                s.keyRow, s.modelsRow,
                SettingsRow(title: "Aggiungi un modello", detail: "Nome e prezzi in dollari per milione di token, dalla pagina del fornitore. Senza i due prezzi un modello non viene mai usato.", control: entry),
            ]))
        }
        budgetSave.target = self
        budgetSave.action = #selector(saveBudget(_:))
        budgetBar.isIndeterminate = false
        budgetBar.minValue = 0
        budgetBar.maxValue = 1
        budgetBar.style = .bar
        budgetBar.translatesAutoresizingMaskIntoConstraints = false
        budgetBar.widthAnchor.constraint(equalToConstant: 160).isActive = true
        let dollars = SettingsText.label("$ al giorno", font: SettingsStyle.rowDetail, color: SettingsPalette.quiet)
        budgetRow = SettingsRow(title: "Budget giornaliero", detail: "", control: line([budgetField, dollars, budgetSave]))
        groups.append(SettingsGroup("Budget", footnote: "I fornitori fatturano in dollari. Arrivato al budget, le chat cloud rispondono con Arc sul Mac fino a domani.", [
            budgetRow, SettingsRow(title: "Speso oggi", detail: "", control: budgetBar),
        ]))
        let page = SettingsPageView(title: "Nel cloud", summary: "Il tuo piano ChatGPT, oppure Anthropic, OpenAI e xAI con le tue chiavi e un tetto di spesa al giorno.", groups: groups)
        addSubview(page)
        NSLayoutConstraint.activate([
            page.topAnchor.constraint(equalTo: topAnchor), page.bottomAnchor.constraint(equalTo: bottomAnchor),
            page.leadingAnchor.constraint(equalTo: leadingAnchor), page.trailingAnchor.constraint(equalTo: trailingAnchor),
        ])
        render()
    }

    // MARK: - State

    func reload() {
        client.request("GET", "/earendel/cloud") { [weak self] code, value in
            guard let self else { return }
            if code == 200, let s = CloudState(value) {
                self.state = s
                self.render()
            } else {
                self.say(code == 404 ? "Il motore dei modelli in uso non ha il cloud (serve il motore integrato di Earendel)." : "Impostazioni cloud non disponibili (\(code)).", error: true)
            }
        }
    }

    private func render() {
        let s = state
        accounts.render(s)
        master.state = s?.enabled == true ? .on : .off
        master.isEnabled = s != nil
        for (id, section) in sections {
            let p = s?.providers.first { $0.id == id }
            section.enabled.state = p?.enabled == true ? .on : .off
            section.enabled.isEnabled = s?.enabled == true
            section.keyRow.say(p?.hasKey == true ? "Salvata nel Portachiavi di macOS: non si vede più." : "Nessuna chiave")
            section.remove.isHidden = p?.hasKey != true
            let lines = (p?.models ?? []).map { "\($0.label): \(cloudPriceText($0))" }
            section.modelsRow.say(lines.isEmpty ? "Nessun modello: aggiungine uno qui sotto." : lines.joined(separator: "\n"))
        }
        if let s {
            if window?.firstResponder !== budgetField.currentEditor() {
                budgetField.stringValue = dollarsText(s.budget).replacingOccurrences(of: " $", with: "")
            }
            budgetRow.say("\(cloudBudgetText(s)) · \(s.calls) richieste")
            budgetBar.doubleValue = cloudBudgetFraction(s)
        }
    }

    /// The outcome of the last action, in the first row's description (an error in orange).
    private func say(_ text: String, error: Bool = false) {
        masterRow.say(text, problem: error)
    }

    var message: String { masterRow.detailLabel.stringValue }

    private func post(_ path: String, _ body: [String: Any], done: String) {
        client.send("POST", path, body: body) { [weak self] code, value in
            guard let self else { return }
            if code == 200, let s = CloudState(value) {
                self.state = s
                self.render()
                self.say(done)
            } else {
                let error = (value?["error"] as? String) ?? (value?["reason"] as? String) ?? "errore \(code)"
                self.say("Non salvato: \(error)", error: true)
                self.reload()
            }
        }
    }

    // MARK: - Actions

    @objc private func toggleMaster(_ sender: NSSwitch) {
        let on = sender.state == .on
        post("/earendel/cloud/config", ["enabled": on], done: on ? "Modelli cloud accesi: scegli il modello di ogni chat dalla barra in basso." : "Modelli cloud spenti: tutto resta sul Mac.")
    }

    @objc private func toggleProvider(_ sender: NSSwitch) {
        guard let id = sender.identifier?.rawValue else { return }
        post("/earendel/cloud/config", [id: ["enabled": sender.state == .on]], done: "Salvato.")
    }

    @objc private func saveKey(_ sender: NSButton) {
        guard let id = sender.identifier?.rawValue, let section = sections[id] else { return }
        let key = section.key.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        // The field is emptied before the request leaves: the key stays on screen no longer.
        section.key.stringValue = ""
        guard !key.isEmpty else { return say("Incolla prima la chiave.", error: true) }
        post("/earendel/cloud/key", ["provider": id, "key": key], done: "Chiave salvata nel Portachiavi di macOS.")
    }

    @objc private func removeKey(_ sender: NSButton) {
        guard let id = sender.identifier?.rawValue else { return }
        let label = sections[id]?.label ?? id
        SettingsConfirm.ask(window, title: "Rimuovere la chiave di \(label)?",
                            text: "Le chat che usano \(label) risponderanno con Arc sul Mac finché non ne salvi un’altra.", action: "Rimuovi la chiave") { [weak self] in
            self?.post("/earendel/cloud/key", ["provider": id, "remove": true], done: "Chiave rimossa dal Portachiavi.")
        }
    }

    @objc private func saveBudget(_ sender: Any?) {
        guard let value = parseBudget(budgetField.stringValue) else {
            return say("Scrivi un budget da 0 a 500 dollari, per esempio 2 o 2,50.", error: true)
        }
        post("/earendel/cloud/config", ["daily_budget_usd": value], done: "Budget salvato.")
    }

    @objc private func openPrices(_ sender: NSButton) {
        if let url = cloudPricingURL(sender.identifier?.rawValue ?? "") {
            NSWorkspace.shared.open(url)
        }
    }

    @objc private func addModel(_ sender: NSButton) {
        guard let provider = sender.identifier?.rawValue, let s = sections[provider] else { return }
        let id = s.addID.stringValue.trimmingCharacters(in: .whitespaces)
        guard cloudModelIDValid(id), let input = parseBudget(s.addInput.stringValue), let output = parseBudget(s.addOutput.stringValue) else {
            return say("Servono il nome del modello e i due prezzi in dollari per milione di token.", error: true)
        }
        let (tierOK, tier) = parseTier(s.addFrom.stringValue, s.addFactor.stringValue)
        guard tierOK else {
            return say("La fascia di prezzo è facoltativa: una soglia da 1000 token in su e un moltiplicatore da 1 a 10, tutti e due.", error: true)
        }
        var models: [[String: Any]] = (state?.providers.first { $0.id == provider }?.models ?? []).filter { $0.id != id }.map(\.json)
        models.append(CloudPrice(id: id, label: id, input: input, output: output, longFrom: tier?.0, longFactor: tier?.1).json)
        s.addID.stringValue = ""
        s.addInput.stringValue = ""
        s.addOutput.stringValue = ""
        s.addFrom.stringValue = ""
        s.addFactor.stringValue = ""
        post("/earendel/cloud/config", [provider: ["models": models]], done: "Modello aggiunto.")
    }
}
