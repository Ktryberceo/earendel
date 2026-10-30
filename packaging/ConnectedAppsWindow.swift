import Cocoa

/// Impostazioni › App collegate: the MCP apps and ACP editors of this account. Approved ones show
/// when they were connected and last used, with Revoca; requests still waiting show their code, with
/// Consenti and Non consentire. Reads and writes only `/earendel/clients…` on the host
/// (host/crates/host/src/external/clients.rs); the list logic is in ConnectedApps.swift.
/// `ConnectedAppsView` can sit inside another window (Impostazioni); `ConnectedAppsWindow` hosts it.
final class ConnectedAppsView: NSView {
    private var token: String
    private let list = NSStackView()
    private let message = NSTextField(wrappingLabelWithString: "")
    /// Replaced by a check: asks the person before a revoke.
    var confirm: (_ title: String, _ detail: String) -> Bool = { title, detail in
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = detail
        alert.addButton(withTitle: "Revoca")
        alert.addButton(withTitle: "Annulla")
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
        let heading = label("App collegate", size: 22, weight: .semibold)
        let hint = label("Le app e gli editor di questo Mac che possono usare Arc a tuo nome. Revocane una e non potrà più farlo.", quiet: true)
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
                self.message.stringValue = status == 0 ? "Earendel non risponde: riprova tra poco." : "Accedi a Earendel per vedere le app collegate."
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
            list.addArrangedSubview(label("Richieste in attesa", size: 15, weight: .semibold))
            pending.forEach { client in
                row(client, buttons: [button("Consenti") { [weak self] in self?.answer(client, allow: true) },
                                      button("Non consentire") { [weak self] in self?.answer(client, allow: false) }])
            }
        }
        if !approved.isEmpty {
            list.addArrangedSubview(label("Collegate", size: 15, weight: .semibold))
            approved.forEach { client in
                row(client, buttons: [button("Revoca") { [weak self] in self?.revoke(client) }])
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
        let button = NSButton(title: title, target: action, action: #selector(Action.fire(_:)))
        button.bezelStyle = .rounded
        return button
    }

    private func answer(_ client: ConnectedClient, allow: Bool) {
        send("POST", allow ? "/earendel/clients/approve" : "/earendel/clients/revoke", body: ["client_id": client.id]) { [weak self] status, _ in
            self?.message.stringValue = status == 200 ? "" : "Non è riuscito: riprova."
            self?.reload()
        }
    }

    private func revoke(_ client: ConnectedClient) {
        let prompt = revokePrompt(client)
        guard confirm(prompt.title, prompt.detail) else { return }
        send("POST", "/earendel/clients/revoke", body: ["client_id": client.id]) { [weak self] status, _ in
            self?.message.stringValue = status == 200 ? "«\(client.name)» è stata revocata." : "Non è riuscito: riprova."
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

/// The window that hosts `ConnectedAppsView` (app menu › App collegate…, or Impostazioni).
final class ConnectedAppsWindow: NSWindowController {
    private static var shown: ConnectedAppsWindow?
    private let view: ConnectedAppsView

    static func show(token: String) {
        let controller = shown ?? ConnectedAppsWindow(token: token)
        shown = controller
        controller.view.reload(token: token)
        controller.window?.center()
        controller.showWindow(nil)
        controller.window?.makeKeyAndOrderFront(nil)
    }

    private init(token: String) {
        view = ConnectedAppsView(token: token)
        let window = WindowChrome.window(NSRect(x: 0, y: 0, width: 560, height: 440), style: [.titled, .closable, .resizable, .fullSizeContentView])
        window.title = "App collegate"
        window.isReleasedWhenClosed = false
        window.backgroundColor = CapabilitiesPalette.page
        super.init(window: window)
        guard let content = window.contentView else { return }
        view.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(view)
        _ = WindowChrome.addDragArea(to: content)
        NSLayoutConstraint.activate([
            // Under the transparent title bar: clear of the traffic lights.
            view.topAnchor.constraint(equalTo: content.topAnchor, constant: 44),
            view.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 32),
            view.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -32),
            view.bottomAnchor.constraint(lessThanOrEqualTo: content.bottomAnchor, constant: -24),
        ])
    }

    required init?(coder: NSCoder) { nil }
}
