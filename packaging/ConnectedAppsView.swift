import Cocoa

/// Impostazioni › App collegate: the MCP apps and ACP editors of this account. Approved ones show
/// when they were connected and last used, with Revoca; requests still waiting show their code, with
/// Consenti and Non consentire. Reads and writes only `/earendel/clients…` on the host
/// (host/crates/host/src/external/clients.rs); the list logic is in ConnectedApps.swift.
/// Impostazioni › Connessioni hosts it (SettingsWindow.swift).
final class ConnectedAppsView: NSView {
    private var token: String
    private let list = NSStackView()
    private let message = NSTextField(wrappingLabelWithString: "")
    /// Replaced by a check: asks the person before a revoke.
    var confirm: (_ title: String, _ detail: String) -> Bool = { title, detail in
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = detail
        alert.addButton(withTitle: L("Revoca"))
        alert.addButton(withTitle: L("Annulla"))
        return alert.runModal() == .alertFirstButtonReturn
    }

    init(token: String) {
        self.token = token
        super.init(frame: .zero)
        build()
    }

    required init?(coder: NSCoder) { nil }

    private func label(_ text: String, size: CGFloat = 13, weight: NSFont.Weight = .regular, quiet: Bool = false) -> NSTextField {
        let field = NSTextField(wrappingLabelWithString: text)
        field.font = .systemFont(ofSize: size, weight: weight)
        field.textColor = quiet ? CapabilitiesPalette.quiet : CapabilitiesPalette.text
        return field
    }

    private func build() {
        let heading = label(L("App collegate"), size: 22, weight: .semibold)
        let hint = label(L("Le app e gli editor di questo Mac che possono usare Arc a tuo nome. Revocane una e non potrà più farlo."), quiet: true)
        list.orientation = .vertical
        list.alignment = .leading
        list.spacing = 14
        message.font = .systemFont(ofSize: 12)
        message.textColor = CapabilitiesPalette.quiet
        let column = NSStackView(views: [heading, hint, list, message])
        column.orientation = .vertical
        column.alignment = .leading
        column.spacing = 8
        column.setCustomSpacing(20, after: hint)
        column.translatesAutoresizingMaskIntoConstraints = false
        addSubview(column)
        NSLayoutConstraint.activate([
            column.topAnchor.constraint(equalTo: topAnchor),
            column.leadingAnchor.constraint(equalTo: leadingAnchor),
            column.trailingAnchor.constraint(equalTo: trailingAnchor),
            column.bottomAnchor.constraint(lessThanOrEqualTo: bottomAnchor),
            hint.widthAnchor.constraint(equalTo: column.widthAnchor),
            message.widthAnchor.constraint(equalTo: column.widthAnchor),
        ])
    }

    /// Reads the list again (also after the token changes).
    func reload(token: String? = nil) {
        if let token { self.token = token }
        send("GET", "/earendel/clients", body: nil) { [weak self] status, data in
            guard let self else { return }
            guard status == 200, let lists = connectedClients(data) else {
                self.show(approved: [], pending: [])
                self.message.stringValue = status == 0 ? L("Earendel non risponde: riprova tra poco.") : L("Accedi a Earendel per vedere le app collegate.")
                return
            }
            self.message.stringValue = ""
            self.show(approved: lists.approved, pending: lists.pending)
        }
    }

    private func show(approved: [ConnectedClient], pending: [ConnectedClient]) {
        list.arrangedSubviews.forEach { $0.removeFromSuperview() }
        actions.removeAll()
        if approved.isEmpty && pending.isEmpty {
            let empty = label(connectedAppsEmpty, quiet: true)
            list.addArrangedSubview(empty)
            empty.widthAnchor.constraint(equalTo: list.widthAnchor).isActive = true
            return
        }
        if !pending.isEmpty {
            list.addArrangedSubview(label(L("Richieste in attesa"), size: 15, weight: .semibold))
            pending.forEach { client in
                row(client, buttons: [button(L("Consenti")) { [weak self] in self?.answer(client, allow: true) },
                                      button(L("Non consentire")) { [weak self] in self?.answer(client, allow: false) }])
            }
        }
        if !approved.isEmpty {
            list.addArrangedSubview(label(L("Collegate"), size: 15, weight: .semibold))
            approved.forEach { client in
                row(client, buttons: [button(L("Revoca")) { [weak self] in self?.revoke(client) }])
            }
        }
    }

    private func row(_ client: ConnectedClient, buttons: [NSButton]) {
        let text = clientRow(client)
        let words = NSStackView(views: [label(text.title, weight: .medium), label(text.detail, size: 12, quiet: true)])
        words.orientation = .vertical
        words.alignment = .leading
        words.spacing = 2
        words.setContentHuggingPriority(.defaultLow, for: .horizontal)
        let actions = NSStackView(views: buttons)
        actions.spacing = 8
        let line = NSStackView(views: [words, actions])
        line.alignment = .centerY
        line.spacing = 16
        list.addArrangedSubview(line)
        line.widthAnchor.constraint(equalTo: list.widthAnchor).isActive = true
    }

    private final class Action: NSObject {
        let run: () -> Void
        init(_ run: @escaping () -> Void) { self.run = run }
        @objc func fire(_ sender: Any?) { run() }
    }
    private var actions: [Action] = []

    private func button(_ title: String, _ run: @escaping () -> Void) -> NSButton {
        let action = Action(run)
        actions.append(action)
        // Impostazioni's own pill (SettingsControls.swift), as every page embedded in it.
        return SettingsButton(title: title, target: action, action: #selector(Action.fire(_:)))
    }

    private func answer(_ client: ConnectedClient, allow: Bool) {
        send("POST", allow ? "/earendel/clients/approve" : "/earendel/clients/revoke", body: ["client_id": client.id]) { [weak self] status, _ in
            self?.message.stringValue = status == 200 ? "" : L("Non è riuscito: riprova.")
            self?.reload()
        }
    }

    private func revoke(_ client: ConnectedClient) {
        let prompt = revokePrompt(client)
        guard confirm(prompt.title, prompt.detail) else { return }
        send("POST", "/earendel/clients/revoke", body: ["client_id": client.id]) { [weak self] status, _ in
            self?.message.stringValue = status == 200 ? L("«\(client.name)» è stata revocata.") : L("Non è riuscito: riprova.")
            self?.reload()
        }
    }

    /// One request to the task module with the app's login; `status` 0 when it does not answer.
    private func send(_ method: String, _ path: String, body: [String: Any]?, completion: @escaping (Int, Data?) -> Void) {
        guard !token.isEmpty, let url = URL(string: "http://127.0.0.1:47321" + path) else { return completion(401, nil) }
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.timeoutInterval = 6  // the module checks the login with the chat first
        request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try? JSONSerialization.data(withJSONObject: body)
        }
        URLSession.shared.dataTask(with: request) { data, response, _ in
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            DispatchQueue.main.async { completion(status, data) }
        }.resume()
    }
}
