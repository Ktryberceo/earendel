import Cocoa

/// Impostazioni › Fornitori › Account: signing in with a subscription where the provider allows it
/// (docs/chatgpt-sign-in.md). ChatGPT Plus/Pro through OpenAI's «Sign in with ChatGPT»; Anthropic
/// does not allow its subscription in other apps, so it needs an API key; xAI has published no
/// rule, so it is not offered. The engine opens the browser and keeps the tokens in the Keychain:
/// this view sends only «connect» and «disconnect» and reads the row's state, never a token.
/// It gives its rows to the page that hosts it (ProviderAccountsView, below), which lays them out
/// as Collegati and Altri fornitori after each state.
final class ProviderAccounts: NSObject {
    private let client: WorkspaceClient
    private weak var host: NSView?
    /// Asks the hosting page to read `/earendel/cloud` again.
    private let reload: () -> Void
    private(set) var state: CloudState?

    /// Sign in, sign in again (no plan permission, signed out by OpenAI) or retry: in the row.
    let chatgptButton = SettingsControl.button(L("Continua con ChatGPT"), role: .primary)
    /// The same action on Fornitori's ChatGPT card: a view has one place, and the card's taking the
    /// row's button left the row without it (prova guidata 2026-11-27, defect 10).
    let cardButton = SettingsControl.button(L("Continua con ChatGPT"), role: .primary)
    let disconnectButton = SettingsControl.button(L("Scollega"))
    let manageUsage = SettingsControl.button(L("Gestisci l’utilizzo"))
    /// Checks answer instead of the engine.
    var send: ((String, @escaping (Int, [String: Any]?) -> Void) -> Void)?
    private(set) var chatgptRow: SettingsRow!
    private(set) var anthropicRow: SettingsRow!
    private(set) var xaiRow: SettingsRow!
    /// The page lays the rows out again after each state (connected rows move to Collegati).
    var onState: (() -> Void)?
    private var polling = false

    /// Shown once, the first time the plan is in use (OpenAI's UI guidelines).
    static let welcomedKey = "EarendelChatGPTPlanWelcomed"

    init(client: WorkspaceClient, host: NSView, reload: @escaping () -> Void) {
        self.client = client
        self.host = host
        self.reload = reload
        super.init()
        for button in [chatgptButton, cardButton] {
            button.target = self
            button.action = #selector(chatgptAction(_:))
        }
        disconnectButton.target = self
        disconnectButton.action = #selector(disconnectAction(_:))
        manageUsage.target = self
        manageUsage.action = #selector(openUsage(_:))
        let controls = NSStackView(views: [manageUsage, disconnectButton, chatgptButton])
        controls.orientation = .horizontal
        controls.spacing = 8
        chatgptRow = SettingsRow(title: "ChatGPT (Plus/Pro)", detail: chatgptRowText(nil, cloudOn: false), control: controls,
                                 accessory: SettingsBadge(L("Collegato"), tone: .good, symbol: "checkmark"))
        chatgptRow.accessory?.isHidden = true
        chatgptRow.identifier = NSUserInterfaceItemIdentifier("account-chatgpt")
        anthropicRow = SettingsRow(title: "Anthropic (Claude)",
                                   detail: L("Anthropic non consente di usare l’abbonamento Claude in altre app: per Claude serve una chiave API, nella pagina Fornitori › Chiavi API."), control: nil)
        xaiRow = SettingsRow(title: "xAI (Grok)",
                             detail: L("Non disponibile: xAI non ha pubblicato una regola per l’accesso con l’abbonamento. Puoi usare una chiave API, nella pagina Fornitori › Chiavi API."), control: nil)
    }

    var connected: Bool { state?.chatgpt?.connected == true }

    func render(_ s: CloudState?) {
        let before = state?.chatgpt?.state
        state = s
        let a = s?.chatgpt
        chatgptRow.say(chatgptRowText(a, cloudOn: s?.enabled == true), problem: a?.state == "needs_sign_in" || a?.state == "plan_disabled" || (a?.state == "disconnected" && a?.error != nil) || a?.limitReached == true)
        for button in [chatgptButton, cardButton] {
            button.title = chatgptButtonTitle(a)
            button.isEnabled = a != nil
        }
        // Fully connected: nothing to sign in to; connected without the plan: sign in again and
        // allow it, or disconnect.
        chatgptButton.isHidden = a?.state == "connected"
        disconnectButton.isHidden = a?.connected != true
        manageUsage.isHidden = a?.connected != true
        chatgptRow.accessory?.isHidden = a?.connected != true
        onState?()
        if a?.state == "connecting" {
            poll()
        }
        if before == "connecting", a?.state == "connected", !UserDefaults.standard.bool(forKey: Self.welcomedKey) {
            UserDefaults.standard.set(true, forKey: Self.welcomedKey)
            welcome()
        }
    }

    /// While the browser is open, the row follows the engine every two seconds.
    private func poll() {
        guard !polling else { return }
        polling = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [weak self] in
            guard let self else { return }
            self.polling = false
            if self.state?.chatgpt?.state == "connecting", self.host?.window != nil {
                self.reload()
            }
        }
    }

    private func welcome() {
        let alert = NSAlert()
        alert.messageText = L("Stai usando il tuo piano ChatGPT")
        alert.informativeText = L("Le chat in cui scegli un modello ChatGPT usano il tuo piano Plus o Pro. Vedi e gestisci l’utilizzo in ChatGPT › Impostazioni › Utilizzo.")
        alert.addButton(withTitle: L("Ho capito"))
        if let window = host?.window {
            alert.beginSheetModal(for: window)
        } else {
            alert.runModal()
        }
    }

    private func post(_ path: String, done: @escaping (CloudState, [String: Any]) -> Void) {
        chatgptButton.isEnabled = false
        let send = self.send ?? { [client] path, done in client.send("POST", path, body: [:], completion: done) }
        send(path) { [weak self] code, value in
            guard let self else { return }
            if code == 200, let s = CloudState(value) {
                self.render(s)
                done(s, value ?? [:])
            } else {
                let error = (value?["error"] as? String) ?? (value?["reason"] as? String) ?? L("errore \(code)")
                self.chatgptRow.say(L("Non riuscito: \(error)"), problem: true)
                self.chatgptButton.isEnabled = true
            }
        }
    }

    // MARK: - Actions

    /// Sign in (again): without the plan permission the engine asks for it again (chatgpt.rs connect,
    /// `prompt=consent`).
    @objc private func chatgptAction(_ sender: NSButton) {
        post("/earendel/cloud/chatgpt/connect") { _, _ in }
    }

    @objc private func disconnectAction(_ sender: NSButton) {
        SettingsConfirm.ask(host?.window, title: L("Scollegare ChatGPT?"),
                            text: L("Earendel revoca l’accesso e lo toglie dal Portachiavi. Le chat che usano ChatGPT risponderanno con Arc sul Mac."), action: L("Scollega")) { [weak self] in
            self?.post("/earendel/cloud/chatgpt/disconnect") { [weak self] _, value in
                if value["revoked"] as? Bool == false {
                    self?.chatgptRow.say(L("Scollegato su questo Mac, ma OpenAI non ha confermato la revoca: scollega Earendel anche in ChatGPT › Impostazioni › Sicurezza e accesso."), problem: true)
                }
            }
        }
    }

    @objc private func openUsage(_ sender: Any?) {
        NSWorkspace.shared.open(state?.chatgpt?.usageURL ?? URL(string: "https://chatgpt.com/settings/usage")!)
    }
}

/// Impostazioni › Fornitori › Account as a page of its own, read from `/earendel/cloud`: «Collega
/// un account» with Esegui i modelli in locale and «Hai una chiave API?», then Collegati, then
/// «Collega un altro fornitore», which opens Altri fornitori. The section that hosts it calls
/// `reload()` when the page opens.
final class ProviderAccountsView: NSView {
    private let client: WorkspaceClient
    private(set) var accounts: ProviderAccounts!
    private(set) var page: SettingsPageView!
    let local = SettingsControl.button("") as! SettingsButton
    let apiKeys = SettingsControl.button(L("Hai una chiave API?"), role: .link) as! SettingsButton
    let more = SettingsControl.button(L("Collega un altro fornitore"), role: .link) as! SettingsButton
    private let connectedSlot = NSStackView()
    private let otherSlot = NSStackView()
    private(set) var showingOthers = false
    /// Fornitori › Arc and Fornitori › Chiavi API (the settings window sets them).
    var onLocal: (() -> Void)?
    var onAPIKeys: (() -> Void)?

    init(client: WorkspaceClient) {
        self.client = client
        super.init(frame: .zero)
        accounts = ProviderAccounts(client: client, host: self) { [weak self] in self?.reload() }
        accounts.onState = { [weak self] in self?.layOut() }
        page = SettingsPageView(title: L("Account"), summary: L("Accedi con l’abbonamento dove il fornitore lo consente."), groups: [])
        page.stack.arrangedSubviews.first?.isHidden = true
        page.stack.spacing = 28
        local.symbol = "chevron.right"
        local.role = .link
        local.setAccessibilityLabel(L("Esegui i modelli in locale"))
        local.target = self
        local.action = #selector(localPressed(_:))
        apiKeys.target = self
        apiKeys.action = #selector(apiKeysPressed(_:))
        more.symbol = "chevron.down"
        more.target = self
        more.action = #selector(morePressed(_:))
        let localRow = SettingsRow(title: L("Esegui i modelli in locale"), detail: L("Nessun account: scarica un modello e usalo su questo Mac, senza internet."), control: local)
        localRow.identifier = NSUserInterfaceItemIdentifier("account-local")
        let first = SettingsGroup(L("Collega un account"),
                                  footnote: L("Con l’abbonamento, dove il fornitore lo consente: niente chiavi da copiare. Earendel apre il browser e tiene il collegamento nel Portachiavi di questo Mac."),
                                  style: .list(symbol: "key", tag: nil, accessory: apiKeys), [localRow])
        for view in [first, connectedSlot] as [NSView] {
            page.stack.addArrangedSubview(view)
            view.widthAnchor.constraint(equalTo: page.stack.widthAnchor).isActive = true
        }
        let centred = NSStackView(views: [more])
        centred.orientation = .vertical
        centred.alignment = .centerX
        page.stack.addArrangedSubview(centred)
        centred.widthAnchor.constraint(equalTo: page.stack.widthAnchor).isActive = true
        page.stack.addArrangedSubview(otherSlot)
        otherSlot.widthAnchor.constraint(equalTo: page.stack.widthAnchor).isActive = true
        for slot in [connectedSlot, otherSlot] { slot.orientation = .vertical; slot.alignment = .leading }
        addSubview(page)
        NSLayoutConstraint.activate([
            page.topAnchor.constraint(equalTo: topAnchor), page.bottomAnchor.constraint(equalTo: bottomAnchor),
            page.leadingAnchor.constraint(equalTo: leadingAnchor), page.trailingAnchor.constraint(equalTo: trailingAnchor),
        ])
        layOut()
    }

    required init?(coder: NSCoder) { nil }

    /// Collegati holds the accounts in use; Altri fornitori the rest, shown on «Collega un altro fornitore».
    func layOut() {
        let connected: [NSView] = accounts.connected ? [accounts.chatgptRow] : [settingsState(L("Nessun account collegato: collegane uno qui sotto."))]
        let others: [NSView] = (accounts.connected ? [] : [accounts.chatgptRow]) + [accounts.anthropicRow, accounts.xaiRow]
        // The plan's note goes with the group that holds the ChatGPT row (final27l: it stayed under
        // Altri fornitori while ChatGPT was in Collegati).
        let plan = L("Con ChatGPT le richieste contano nel limite del tuo piano, che vedi e cambi in ChatGPT › Impostazioni › Utilizzo: il budget in dollari della pagina Chiavi API vale solo per le chiavi API. Earendel non vede la tua password e non riceve le tue conversazioni di ChatGPT.")
        fill(connectedSlot, SettingsGroup(L("Collegati"), footnote: accounts.connected ? plan : nil, style: .list(symbol: nil, tag: nil, accessory: nil), connected))
        fill(otherSlot, SettingsGroup(L("Altri fornitori"), footnote: accounts.connected ? nil : plan, style: .list(symbol: nil, tag: nil, accessory: nil), others))
        otherSlot.isHidden = !showingOthers
        more.title = showingOthers ? L("Chiudi") : L("Collega un altro fornitore")
        more.symbol = showingOthers ? "chevron.up" : "chevron.down"
    }

    private func fill(_ slot: NSStackView, _ group: SettingsGroup) {
        slot.arrangedSubviews.forEach { $0.removeFromSuperview() }
        slot.addArrangedSubview(group)
        group.widthAnchor.constraint(equalTo: slot.widthAnchor).isActive = true
    }

    @objc func morePressed(_ sender: Any?) {
        showingOthers.toggle()
        layOut()
    }

    @objc func localPressed(_ sender: Any?) { onLocal?() }
    @objc func apiKeysPressed(_ sender: Any?) { onAPIKeys?() }

    func reload() {
        client.request("GET", "/earendel/cloud") { [weak self] code, value in
            guard let self else { return }
            if code == 200, let s = CloudState(value) {
                self.accounts.render(s)
            } else {
                self.accounts.render(nil)
                self.accounts.chatgptRow.say(code == 404 ? L("Il motore dei modelli in uso non ha il cloud (serve il motore integrato di Earendel).") : L("Account non disponibili (\(code))."), problem: true)
            }
        }
    }
}
