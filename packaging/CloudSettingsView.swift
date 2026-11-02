import Cocoa

/// Impostazioni › Modelli › Nel cloud (design docs/design/cloud-models.md §5). Everything is off
/// until the person turns it on here. Keys go from this view to the host once, then into the
/// Keychain through the model engine; the field is emptied at once and a key is never shown again.
/// The view reads and writes only `/earendel/cloud…` on the host; SettingsWindow.swift hosts it.
final class CloudSettingsView: NSView {
    private let client: WorkspaceClient
    private var state: CloudState?

    let master = SettingsControl.toggle(nil, nil)
    let budget = SettingsControl.popup(cloudBudgetChoices.map { "\(dollarsText($0)) al giorno" } + ["Altro…"], nil, nil)
    private let budgetField = SettingsControl.field("2,00", short: true)
    private let budgetSave = SettingsControl.button("Salva", role: .primary)
    private let budgetBar = NSProgressIndicator()
    private var masterRow: SettingsRow!
    private(set) var budgetRow: SettingsRow!
    private(set) var sections: [String: ProviderSection] = [:]
    /// One request to the host (method, path, body); the check replaces it.
    var request: (String, String, [String: Any]?, @escaping (Int, [String: Any]?) -> Void) -> Void

    /// One provider's controls and rows: the key, «Collega», then its models to choose.
    final class ProviderSection {
        let enabled = SettingsControl.toggle(nil, nil)
        let key = SettingsSecureField()
        let save = SettingsControl.button("Salva chiave", role: .primary)
        let remove = SettingsControl.button("Rimuovi", role: .danger)
        let connect = SettingsControl.button("Collega", role: .primary)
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
    let address = SettingsControl.field("https://… oppure http://127.0.0.1:1234")
    let saveAddress = SettingsControl.button("Salva indirizzo", role: .primary)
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
        return r
    }

    private func build() {
        master.target = self
        master.action = #selector(toggleMaster(_:))
        masterRow = SettingsRow(title: "Usa i modelli cloud", detail: "Spenti finché non li accendi.", control: master, item: settingsItem(custom ? "customEndpoint" : "cloud"))
        let page = custom
            ? SettingsPageView(title: "Endpoint personalizzati", summary: "Un server compatibile con OpenAI (LM Studio, un proxy della tua azienda…): incolli l’indirizzo, la chiave se serve, premi Collega.", groups: [
                SettingsGroup("Endpoint personalizzati", footnote: "Earendel non verifica questi server: i messaggi di una chat vanno all’indirizzo che scrivi, che li tratta secondo le sue regole. Su questo Mac (http://127.0.0.1…) niente esce dal Mac e non costa niente; altrove ogni modello conta nel budget al prezzo più alto noto di OpenAI.", [masterRow]),
            ])
            : SettingsPageView(title: "Chiavi API", summary: "Anthropic, OpenAI e xAI con le tue chiavi: incolli la chiave, premi Collega, scegli i modelli. Arc Light, Medium e Heavy restano sul Mac.", groups: [
                SettingsGroup("Chiavi API", footnote: "Si scelgono nel selettore della chat, nel gruppo «Nel cloud». Con un modello cloud i messaggi di quella chat escono dal Mac e vanno al fornitore; i progetti e i loro file restano sul Mac. Se il cloud non risponde o il budget di oggi è finito, risponde Arc sul Mac e te lo dice.", [masterRow]),
            ])
        let providers = custom ? [("custom", "Endpoint", "facoltativa")] : [("anthropic", "Anthropic", "sk-ant-…"), ("openai", "OpenAI", "sk-…"), ("xai", "xAI (Grok)", "xai-…")]
        for (id, label, placeholder) in providers {
            let s = ProviderSection(label: label)
            for (control, action) in [(s.enabled, #selector(toggleProvider(_:))), (s.save, #selector(saveKey(_:))), (s.remove, #selector(removeKey(_:))),
                                      (s.connect, #selector(connectPressed(_:)))] as [(NSControl, Selector)] {
                control.target = self
                control.action = action
                control.identifier = NSUserInterfaceItemIdentifier(id)
            }
            s.key.placeholderString = "Incolla la chiave (\(placeholder))"
            s.key.translatesAutoresizingMaskIntoConstraints = false
            s.key.widthAnchor.constraint(equalToConstant: SettingsStyle.fieldWidth).isActive = true
            // The field under the words, the buttons in the control column: both stay whole at the
            // window's least width (final27d: «Rimuovi» was cut by the page's edge).
            s.keyRow = SettingsRow(title: "Chiave API", detail: "Nessuna chiave", control: line([s.save, s.remove]), below: s.key)
            s.connectRow = SettingsRow(title: "Modelli di \(label)", detail: "Premi Collega: Earendel chiede a \(label) quali modelli può usare la tua chiave.", control: s.connect)
            s.modelsSlot.orientation = .vertical
            s.modelsSlot.alignment = .leading
            s.modelsSlot.spacing = 0
            sections[id] = s
            s.activeRow = SettingsRow(title: "Attivo", detail: "Le chat possono scegliere i modelli di \(label).", control: s.enabled)
            var rows: [NSView] = [s.activeRow, s.keyRow, s.connectRow, s.modelsSlot]
            if custom {
                saveAddress.target = self
                saveAddress.action = #selector(saveAddressPressed(_:))
                let line = NSStackView(views: [address, saveAddress])
                line.spacing = 8
                let row = SettingsRow(title: "Indirizzo", detail: "Quello che il server dice per l’API compatibile con OpenAI, senza /v1.", control: line)
                addressRow = row
                rows.insert(row, at: 1)
                s.keyRow.say("Facoltativa: solo se il server la chiede.")
            }
            let group = SettingsGroup(custom ? "Il tuo endpoint" : label, rows)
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
        budgetRow = SettingsRow(title: "Budget giornaliero", detail: "", control: line([budget, budgetField, budgetSave]))
        let budgetGroup = SettingsGroup("Budget", footnote: "I fornitori fatturano in dollari. Arrivato al budget, le chat cloud rispondono con Arc sul Mac fino a domani.", [
            budgetRow, SettingsRow(title: "Speso oggi", detail: "", control: budgetBar),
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

    func reload() {
        request("GET", "/earendel/cloud", nil) { [weak self] code, value in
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
        master.state = s?.enabled == true ? .on : .off
        master.isEnabled = s != nil
        for (id, section) in sections {
            let p = s?.providers.first { $0.id == id }
            // «Attivo» shows whether the chats can use this provider: on only with the page's switch on
            // too. It needs the key (or the address), not the page's switch: turning it on turns that on.
            let ready = id == "custom" ? !(p?.baseURL ?? "").isEmpty : p?.hasKey == true
            section.enabled.state = s?.enabled == true && p?.enabled == true ? .on : .off
            section.enabled.isEnabled = s != nil && ready
            section.activeRow.say(!ready ? (id == "custom" ? "Salva prima l’indirizzo: poi lo accendi da qui." : "Salva prima la chiave: poi lo accendi da qui.")
                                  : s?.enabled != true ? "Accenderlo accende anche «Usa i modelli cloud», in cima alla pagina."
                                  : "Le chat possono scegliere i modelli di \(section.label).")
            if id == "custom" {
                if window?.firstResponder !== address.currentEditor() { address.stringValue = p?.baseURL ?? "" }
                section.connect.isEnabled = !(p?.baseURL ?? "").isEmpty
            } else {
                section.keyRow.say(p?.hasKey == true ? "Salvata nel Portachiavi di macOS: non si vede più." : "Nessuna chiave")
                section.remove.isHidden = p?.hasKey != true
                section.connect.isEnabled = p?.hasKey == true
            }
            if section.offers.isEmpty {
                let chosen = (p?.models ?? []).map(\.label)
                section.connectRow.say(id == "custom" && (p?.baseURL ?? "").isEmpty ? "Scrivi prima l’indirizzo e premi Salva indirizzo."
                                       : id != "custom" && p?.hasKey != true ? "Incolla prima la chiave e premi Salva chiave."
                                       : chosen.isEmpty ? "Premi Collega: Earendel chiede a \(section.label) quali modelli può usare la tua chiave."
                                       : "Scelti: " + chosen.joined(separator: ", ") + ". Premi Collega per cambiarli.")
            }
        }
        if let s, !custom {
            let quick = cloudBudgetChoices.firstIndex { abs($0 - s.budget) < 0.005 }
            if !(budgetField.isHidden == false && window?.firstResponder === budgetField.currentEditor()) {
                budget.selectItem(at: quick ?? cloudBudgetChoices.count)
                budgetField.isHidden = quick != nil
                budgetSave.isHidden = quick != nil
                budgetField.stringValue = dollarsText(s.budget).replacingOccurrences(of: " $", with: "").replacingOccurrences(of: "$", with: "")
            }
            budgetRow.say("\(cloudBudgetText(s)) · \(s.calls) richieste")
            budgetBar.doubleValue = cloudBudgetFraction(s)
        }
    }

    /// The offers after «Collega»: one switch per model, its name, a line about it and its price.
    private func showOffers(_ id: String) {
        guard let section = sections[id] else { return }
        section.modelsSlot.arrangedSubviews.forEach { $0.removeFromSuperview() }
        section.offerSwitches = []
        for (index, offer) in section.offers.enumerated() {
            let toggle = SettingsControl.toggle(self, #selector(offerToggled(_:)))
            toggle.identifier = NSUserInterfaceItemIdentifier("\(id):\(index)")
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
        masterRow.say(text, problem: error)
    }

    var message: String { masterRow.detailLabel.stringValue }

    private func post(_ path: String, _ body: [String: Any], done: String) {
        request("POST", path, body) { [weak self] code, value in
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

    @objc private func toggleMaster(_ sender: SettingsSwitch) {
        let on = sender.state == .on
        post("/earendel/cloud/config", ["enabled": on], done: on ? "Modelli cloud accesi: scegli il modello di ogni chat dal selettore, nel gruppo «Nel cloud»." : "Modelli cloud spenti: tutto resta sul Mac.")
    }

    @objc private func toggleProvider(_ sender: SettingsSwitch) {
        guard let id = sender.identifier?.rawValue else { return }
        let on = sender.state == .on
        // Off, the page's switch stays as it is (the other providers keep theirs).
        var body: [String: Any] = [id: ["enabled": on]]
        if on && state?.enabled != true { body["enabled"] = true }
        let label = sections[id]?.label ?? id
        post("/earendel/cloud/config", body, done: on ? "\(label) acceso: scegli il modello di ogni chat dal selettore, nel gruppo «Nel cloud»." : "\(label) spento.")
    }

    @objc private func saveKey(_ sender: NSButton) {
        guard let id = sender.identifier?.rawValue, let section = sections[id] else { return }
        let key = section.key.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        // The field is emptied before the request leaves: the key stays on screen no longer.
        section.key.stringValue = ""
        guard !key.isEmpty else { return say("Incolla prima la chiave.", error: true) }
        post("/earendel/cloud/key", ["provider": id, "key": key], done: "Chiave salvata nel Portachiavi di macOS. Ora premi Collega.")
    }

    @objc private func removeKey(_ sender: NSButton) {
        guard let id = sender.identifier?.rawValue else { return }
        let label = sections[id]?.label ?? id
        SettingsConfirm.ask(window, title: "Rimuovere la chiave di \(label)?",
                            text: "Le chat che usano \(label) risponderanno con Arc sul Mac finché non ne salvi un’altra.", action: "Rimuovi la chiave") { [weak self] in
            self?.post("/earendel/cloud/key", ["provider": id, "remove": true], done: "Chiave rimossa dal Portachiavi.")
        }
    }

    /// «Collega»: the provider's own list for this key, priced by Earendel's table.
    @objc func connectPressed(_ sender: NSButton) {
        guard let id = sender.identifier?.rawValue, let section = sections[id] else { return }
        section.connectRow.say("Chiedo a \(section.label) quali modelli può usare la tua chiave…")
        request("POST", "/earendel/cloud/connect", ["provider": id]) { [weak self] code, value in
            guard let self else { return }
            guard code == 200, let offers = CloudOffer.list(value) else {
                let error = (value?["error"] as? String) ?? (value?["reason"] as? String) ?? "errore \(code)"
                return section.connectRow.say("Non collegato: \(error)", problem: true)
            }
            // A first «Collega» picks the provider's suggested model.
            let first = !offers.contains(where: \.chosen)
            section.offers = offers.map { var o = $0; if first && o.suggested { o.chosen = true }; return o }
            section.connectRow.say(offers.isEmpty ? "\(section.label) non offre modelli di chat a questa chiave." : "\(offers.count) modelli per la tua chiave. Accendi quelli che vuoi nel selettore della chat.")
            self.showOffers(id)
            if first && section.offers.contains(where: \.chosen) { self.saveOffers(id) }
        }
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
             done: "Modelli di \(section.label) salvati: compaiono nel selettore della chat, nel gruppo «Nel cloud».")
    }

    @objc func saveAddressPressed(_ sender: Any?) {
        let url = address.stringValue.trimmingCharacters(in: .whitespaces)
        guard url.hasPrefix("https://") || url.hasPrefix("http://127.0.0.1") || url.hasPrefix("http://localhost") || url.hasPrefix("http://[::1]") else {
            return addressRow?.say("L’indirizzo inizia con https://, oppure con http://127.0.0.1 per un server su questo Mac.", problem: true) ?? ()
        }
        post("/earendel/cloud/config", ["custom": ["base_url": url, "enabled": true]], done: "Indirizzo salvato. Ora premi Collega.")
    }

    @objc func budgetChosen(_ sender: Any?) {
        let index = budget.indexOfSelectedItem
        if cloudBudgetChoices.indices.contains(index) {
            budgetField.isHidden = true
            budgetSave.isHidden = true
            post("/earendel/cloud/config", ["daily_budget_usd": cloudBudgetChoices[index]], done: "Budget salvato.")
        } else {
            budgetField.isHidden = false
            budgetSave.isHidden = false
            window?.makeFirstResponder(budgetField)
        }
    }

    @objc private func saveBudget(_ sender: Any?) {
        guard let value = parseBudget(budgetField.stringValue) else {
            return say("Scrivi un budget da 0 a 500 dollari, per esempio 2 o 2,50.", error: true)
        }
        post("/earendel/cloud/config", ["daily_budget_usd": value], done: "Budget salvato.")
    }
}
