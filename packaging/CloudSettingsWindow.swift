import Cocoa

/// Impostazioni → Modelli cloud (design docs/design/cloud-models.md §5). Everything is off until
/// the person turns it on here. Keys go from this window to the host once, then into the Keychain
/// through the model engine; the field is emptied at once and a key is never shown again. The
/// window reads and writes only `/earendel/cloud…` on the host.
final class CloudSettingsWindow: NSWindowController, NSWindowDelegate {
    private static var shown: CloudSettingsWindow?

    private let client: WorkspaceClient
    private var state: CloudState?

    private let master = NSButton(checkboxWithTitle: "Usa i modelli cloud", target: nil, action: nil)
    private let budgetField = NSTextField(string: "")
    private let budgetSave = NSButton(title: "Salva budget", target: nil, action: nil)
    private let budgetLine = NSTextField(labelWithString: "")
    private let budgetBar = NSProgressIndicator()
    private let message = NSTextField(wrappingLabelWithString: "")
    private var sections: [String: ProviderSection] = [:]

    /// One provider's controls.
    private final class ProviderSection {
        let enabled: NSButton
        let keyState = NSTextField(labelWithString: "")
        let key = NSSecureTextField(string: "")
        let save = NSButton(title: "Salva chiave", target: nil, action: nil)
        let remove = NSButton(title: "Rimuovi chiave", target: nil, action: nil)
        let models = NSTextField(wrappingLabelWithString: "")
        let addID = NSTextField(string: "")
        let addInput = NSTextField(string: "")
        let addOutput = NSTextField(string: "")
        let addFrom = NSTextField(string: "")
        let addFactor = NSTextField(string: "")

        init(label: String) {
            enabled = NSButton(checkboxWithTitle: "\(label) attivo", target: nil, action: nil)
        }
    }

    static func show(client: WorkspaceClient) {
        if let open = shown {
            open.window?.makeKeyAndOrderFront(nil)
            open.reload()
            return
        }
        let controller = CloudSettingsWindow(client: client)
        shown = controller
        controller.window?.center()
        controller.window?.makeKeyAndOrderFront(nil)
        controller.reload()
    }

    init(client: WorkspaceClient) {
        self.client = client
        let window = WindowChrome.window(NSRect(x: 0, y: 0, width: 560, height: 640), style: [.titled, .closable, .miniaturizable])
        window.title = "Modelli cloud"
        window.isReleasedWhenClosed = false
        super.init(window: window)
        window.delegate = self
        build()
    }

    required init?(coder: NSCoder) { nil }

    func windowWillClose(_ notification: Notification) {
        CloudSettingsWindow.shown = nil
    }

    // MARK: - Layout

    private func heading(_ text: String) -> NSTextField {
        let label = NSTextField(labelWithString: "")
        label.attributedStringValue = NSAttributedString(string: text.uppercased(), attributes: [
            .font: NSFont.systemFont(ofSize: 11, weight: .semibold), .kern: 1.2, .foregroundColor: EarendelPalette.accent,
        ])
        return label
    }

    private func note(_ text: String) -> NSTextField {
        let label = NSTextField(wrappingLabelWithString: text)
        label.font = .systemFont(ofSize: 12)
        label.textColor = .secondaryLabelColor
        return label
    }

    private func primary(_ button: NSButton) -> NSButton {
        button.bezelStyle = .rounded
        button.bezelColor = EarendelPalette.fill
        return button
    }

    private func row(_ views: [NSView]) -> NSStackView {
        let r = NSStackView(views: views)
        r.orientation = .horizontal
        r.spacing = 8
        r.alignment = .centerY
        return r
    }

    private func build() {
        guard let content = window?.contentView else { return }
        let intro = note("Spenti finché non li accendi. Quando una chat usa un modello cloud, i suoi messaggi escono dal Mac e vanno al fornitore scelto, che li tratta secondo le sue regole. I progetti e i loro file restano sempre sul Mac. Se il cloud non risponde, o il budget di oggi è finito, risponde Arc sul Mac e te lo dice.")
        master.target = self
        master.action = #selector(toggleMaster(_:))

        var views: [NSView] = [intro, master]
        for (id, label, placeholder) in [("anthropic", "Anthropic", "Incolla la chiave API di Anthropic (sk-ant-…)"), ("openai", "OpenAI", "Incolla la chiave API di OpenAI (sk-…)"),
                                         ("xai", "xAI (Grok)", "Incolla la chiave API di xAI (xai-…)")] {
            let s = ProviderSection(label: label)
            s.enabled.target = self
            s.enabled.action = #selector(toggleProvider(_:))
            s.enabled.identifier = NSUserInterfaceItemIdentifier(id)
            s.key.placeholderString = placeholder
            s.key.translatesAutoresizingMaskIntoConstraints = false
            s.key.widthAnchor.constraint(equalToConstant: 300).isActive = true
            s.save.target = self
            s.save.action = #selector(saveKey(_:))
            s.save.identifier = NSUserInterfaceItemIdentifier(id)
            s.remove.target = self
            s.remove.action = #selector(removeKey(_:))
            s.remove.identifier = NSUserInterfaceItemIdentifier(id)
            s.keyState.font = .systemFont(ofSize: 12)
            s.models.font = .systemFont(ofSize: 12)
            s.models.textColor = .secondaryLabelColor
            sections[id] = s
            views += [heading(label), s.enabled, row([s.key, primary(s.save)]), row([s.keyState, s.remove]), s.models]
            // Any provider's models are added by hand, names and prices copied from its own page.
            s.addID.placeholderString = "Modello (es. \(id == "anthropic" ? "claude-…" : id == "xai" ? "grok-…" : "gpt-…"))"
            s.addInput.placeholderString = "$ / M ingresso"
            s.addOutput.placeholderString = "$ / M uscita"
            s.addFrom.placeholderString = "da token (facoltativo)"
            s.addFactor.placeholderString = "× prezzo"
            s.addFrom.translatesAutoresizingMaskIntoConstraints = false
            s.addFrom.widthAnchor.constraint(equalToConstant: 160).isActive = true
            for f in [s.addInput, s.addOutput, s.addFactor] {
                f.translatesAutoresizingMaskIntoConstraints = false
                f.widthAnchor.constraint(equalToConstant: 100).isActive = true
            }
            s.addID.translatesAutoresizingMaskIntoConstraints = false
            s.addID.widthAnchor.constraint(equalToConstant: 160).isActive = true
            let add = NSButton(title: "Aggiungi modello", target: self, action: #selector(addModel(_:)))
            add.identifier = NSUserInterfaceItemIdentifier(id)
            let prices = NSButton(title: "Prezzi ufficiali di \(label)", target: self, action: #selector(openPrices(_:)))
            prices.bezelStyle = .inline
            prices.identifier = NSUserInterfaceItemIdentifier(id)
            prices.toolTip = cloudPricingURL(id)?.absoluteString
            views.append(row([s.addID, s.addInput, s.addOutput, add]))
            views.append(row([s.addFrom, s.addFactor, prices]))
        }
        views.append(note("Un modello senza i due prezzi non viene mai usato: servono per tenere il budget."))
        budgetField.placeholderString = "2,00"
        budgetField.translatesAutoresizingMaskIntoConstraints = false
        budgetField.widthAnchor.constraint(equalToConstant: 90).isActive = true
        budgetSave.target = self
        budgetSave.action = #selector(saveBudget(_:))
        budgetBar.isIndeterminate = false
        budgetBar.minValue = 0
        budgetBar.maxValue = 1
        budgetBar.style = .bar
        budgetBar.translatesAutoresizingMaskIntoConstraints = false
        budgetBar.widthAnchor.constraint(equalToConstant: 300).isActive = true
        budgetLine.font = .monospacedDigitSystemFont(ofSize: 12, weight: .regular)
        views += [heading("Budget giornaliero"), row([budgetField, NSTextField(labelWithString: "$ al giorno"), primary(budgetSave)]), budgetLine, budgetBar,
                  note("I fornitori fatturano in dollari. Arrivato al budget, le chat cloud rispondono con Arc sul Mac fino a domani."),
                  message]
        message.font = .systemFont(ofSize: 12)

        let stack = NSStackView(views: views)
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 10
        stack.edgeInsets = NSEdgeInsets(top: 20, left: 24, bottom: 20, right: 24)
        stack.translatesAutoresizingMaskIntoConstraints = false
        let scroll = NSScrollView()
        scroll.hasVerticalScroller = true
        scroll.drawsBackground = false
        scroll.translatesAutoresizingMaskIntoConstraints = false
        let document = FlippedView()
        document.translatesAutoresizingMaskIntoConstraints = false
        document.addSubview(stack)
        scroll.documentView = document
        content.addSubview(scroll)
        NSLayoutConstraint.activate([
            // Below the hidden title bar, so nothing sits under the traffic lights.
            scroll.topAnchor.constraint(equalTo: content.safeAreaLayoutGuide.topAnchor),
            scroll.bottomAnchor.constraint(equalTo: content.bottomAnchor),
            scroll.leadingAnchor.constraint(equalTo: content.leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: content.trailingAnchor),
            document.widthAnchor.constraint(equalTo: scroll.contentView.widthAnchor),
            stack.topAnchor.constraint(equalTo: document.topAnchor),
            stack.bottomAnchor.constraint(equalTo: document.bottomAnchor),
            stack.leadingAnchor.constraint(equalTo: document.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: document.trailingAnchor),
            intro.widthAnchor.constraint(lessThanOrEqualToConstant: 510),
            message.widthAnchor.constraint(lessThanOrEqualToConstant: 510),
        ])
        render()
    }

    private final class FlippedView: NSView {
        override var isFlipped: Bool { true }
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
        master.state = s?.enabled == true ? .on : .off
        master.isEnabled = s != nil
        for (id, section) in sections {
            let p = s?.providers.first { $0.id == id }
            section.enabled.state = p?.enabled == true ? .on : .off
            section.enabled.isEnabled = s?.enabled == true
            section.keyState.stringValue = p?.hasKey == true ? "Chiave salvata nel Portachiavi di macOS" : "Nessuna chiave"
            section.keyState.textColor = p?.hasKey == true ? EarendelPalette.accent : .secondaryLabelColor
            section.remove.isHidden = p?.hasKey != true
            let lines = (p?.models ?? []).map { "\($0.label): \(cloudPriceText($0))" }
            section.models.stringValue = lines.isEmpty ? "Nessun modello: aggiungine uno qui sotto." : lines.joined(separator: "\n")
        }
        if let s {
            if window?.firstResponder !== budgetField.currentEditor() {
                budgetField.stringValue = dollarsText(s.budget).replacingOccurrences(of: " $", with: "")
            }
            budgetLine.stringValue = "\(cloudBudgetText(s)) · \(s.calls) richieste"
            budgetBar.doubleValue = cloudBudgetFraction(s)
        }
    }

    private func say(_ text: String, error: Bool = false) {
        message.stringValue = text
        message.textColor = error ? .systemRed : .secondaryLabelColor
    }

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

    @objc private func toggleMaster(_ sender: NSButton) {
        let on = sender.state == .on
        post("/earendel/cloud/config", ["enabled": on], done: on ? "Modelli cloud accesi: scegli il modello di ogni chat dalla barra in basso." : "Modelli cloud spenti: tutto resta sul Mac.")
    }

    @objc private func toggleProvider(_ sender: NSButton) {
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
        post("/earendel/cloud/key", ["provider": id, "remove": true], done: "Chiave rimossa dal Portachiavi.")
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
