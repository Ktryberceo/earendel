import Cocoa

/// Impostazioni › Fornitori › Account: signing in with a subscription where the provider allows it
/// (docs/chatgpt-sign-in.md). ChatGPT Plus/Pro through OpenAI's «Sign in with ChatGPT»; Anthropic
/// does not allow its subscription in other apps, so it needs an API key; xAI has published no
/// rule, so it is not offered. The engine opens the browser and keeps the tokens in the Keychain:
/// this view sends only «connect» and «disconnect» and reads the row's state, never a token.
/// It gives groups to the page that hosts it (today «Nel cloud», CloudSettingsView.swift).
final class ProviderAccounts: NSObject {
    private let client: WorkspaceClient
    private weak var host: NSView?
    /// Asks the hosting page to read `/earendel/cloud` again.
    private let reload: () -> Void
    private(set) var state: CloudState?

    let chatgptButton = SettingsControl.button("Continua con ChatGPT", role: .primary)
    let manageUsage = SettingsControl.button("Gestisci l’utilizzo")
    private(set) var chatgptRow: SettingsRow!
    private(set) var groups: [SettingsGroup] = []
    private var polling = false

    /// Shown once, the first time the plan is in use (OpenAI's UI guidelines).
    static let welcomedKey = "EarendelChatGPTPlanWelcomed"

    init(client: WorkspaceClient, host: NSView, reload: @escaping () -> Void) {
        self.client = client
        self.host = host
        self.reload = reload
        super.init()
        chatgptButton.target = self
        chatgptButton.action = #selector(chatgptAction(_:))
        manageUsage.target = self
        manageUsage.action = #selector(openUsage(_:))
        let controls = NSStackView(views: [manageUsage, chatgptButton])
        controls.orientation = .horizontal
        controls.spacing = 8
        chatgptRow = SettingsRow(title: "ChatGPT (Plus/Pro)", detail: chatgptRowText(nil, cloudOn: false), control: controls)
        let anthropic = SettingsRow(title: "Anthropic (Claude)",
                                    detail: "Anthropic non consente di usare l’abbonamento Claude in altre app: per Claude serve una chiave API, nella pagina Fornitori › Chiavi API.", control: nil)
        let xai = SettingsRow(title: "xAI (Grok)",
                              detail: "Non disponibile: xAI non ha pubblicato una regola per l’accesso con l’abbonamento. Puoi usare una chiave API, nella pagina Fornitori › Chiavi API.", control: nil)
        groups = [SettingsGroup("Account", footnote: "Con ChatGPT le richieste contano nel limite del tuo piano, che vedi e cambi in ChatGPT › Impostazioni › Utilizzo: il budget in dollari della pagina Chiavi API vale solo per le chiavi API. Earendel non vede la tua password e non riceve le tue conversazioni di ChatGPT; il collegamento resta nel Portachiavi di questo Mac.", [chatgptRow, anthropic, xai])]
    }

    func render(_ s: CloudState?) {
        let before = state?.chatgpt?.state
        state = s
        let a = s?.chatgpt
        chatgptRow.say(chatgptRowText(a, cloudOn: s?.enabled == true), problem: a?.state == "needs_sign_in" || a?.state == "plan_disabled" || (a?.state == "disconnected" && a?.error != nil) || a?.limitReached == true)
        chatgptButton.title = chatgptButtonTitle(a)
        chatgptButton.isEnabled = a != nil
        manageUsage.isHidden = a?.connected != true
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
        alert.messageText = "Stai usando il tuo piano ChatGPT"
        alert.informativeText = "Le chat in cui scegli un modello ChatGPT usano il tuo piano Plus o Pro. Vedi e gestisci l’utilizzo in ChatGPT › Impostazioni › Utilizzo."
        alert.addButton(withTitle: "Ho capito")
        if let window = host?.window {
            alert.beginSheetModal(for: window)
        } else {
            alert.runModal()
        }
    }

    private func post(_ path: String, done: @escaping (CloudState, [String: Any]) -> Void) {
        chatgptButton.isEnabled = false
        client.send("POST", path, body: [:]) { [weak self] code, value in
            guard let self else { return }
            if code == 200, let s = CloudState(value) {
                self.render(s)
                done(s, value ?? [:])
            } else {
                let error = (value?["error"] as? String) ?? (value?["reason"] as? String) ?? "errore \(code)"
                self.chatgptRow.say("Non riuscito: \(error)", problem: true)
                self.chatgptButton.isEnabled = true
            }
        }
    }

    // MARK: - Actions

    @objc private func chatgptAction(_ sender: NSButton) {
        if state?.chatgpt?.state == "connected" {
            SettingsConfirm.ask(host?.window, title: "Scollegare ChatGPT?",
                                text: "Earendel revoca l’accesso e lo toglie dal Portachiavi. Le chat che usano ChatGPT risponderanno con Arc sul Mac.", action: "Scollega") { [weak self] in
                self?.post("/earendel/cloud/chatgpt/disconnect") { [weak self] _, value in
                    if value["revoked"] as? Bool == false {
                        self?.chatgptRow.say("Scollegato su questo Mac, ma OpenAI non ha confermato la revoca: scollega Earendel anche in ChatGPT › Impostazioni › Sicurezza e accesso.", problem: true)
                    }
                }
            }
            return
        }
        post("/earendel/cloud/chatgpt/connect") { _, _ in }
    }

    @objc private func openUsage(_ sender: Any?) {
        NSWorkspace.shared.open(state?.chatgpt?.usageURL ?? URL(string: "https://chatgpt.com/settings/usage")!)
    }
}

/// Impostazioni › Fornitori › Account as a page of its own: the same rows, read from
/// `/earendel/cloud`. The section that hosts it calls `reload()` when the page opens.
final class ProviderAccountsView: NSView {
    private let client: WorkspaceClient
    private(set) var accounts: ProviderAccounts!

    init(client: WorkspaceClient) {
        self.client = client
        super.init(frame: .zero)
        accounts = ProviderAccounts(client: client, host: self) { [weak self] in self?.reload() }
        let page = SettingsPageView(title: "Account", summary: "Accedi con l’abbonamento dove il fornitore lo consente.", groups: accounts.groups)
        addSubview(page)
        NSLayoutConstraint.activate([
            page.topAnchor.constraint(equalTo: topAnchor), page.bottomAnchor.constraint(equalTo: bottomAnchor),
            page.leadingAnchor.constraint(equalTo: leadingAnchor), page.trailingAnchor.constraint(equalTo: trailingAnchor),
        ])
    }

    required init?(coder: NSCoder) { nil }

    func reload() {
        client.request("GET", "/earendel/cloud") { [weak self] code, value in
            guard let self else { return }
            if code == 200, let s = CloudState(value) {
                self.accounts.render(s)
            } else {
                self.accounts.render(nil)
                self.accounts.chatgptRow.say(code == 404 ? "Il motore dei modelli in uso non ha il cloud (serve il motore integrato di Earendel)." : "Account non disponibili (\(code)).", problem: true)
            }
        }
    }
}
