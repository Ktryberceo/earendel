import Cocoa

/// Memoria: the personal profile Arc keeps about the person, shown and edited in place of the chat.
/// The host owns the profile; this page reads it and writes back what the person typed, nothing
/// else. Endpoint: `GET` and `POST` `MemoryProfile.path` (the web-search session's profile route).
struct MemoryProfile: Equatable {
    static let path = "/earendel/profile"
    static let limit = 20_000

    var text: String
    var updatedAt: Date?

    init(text: String, updatedAt: Date? = nil) {
        self.text = text
        self.updatedAt = updatedAt
    }

    init?(_ value: [String: Any]) {
        guard let text = value["text"] as? String else { return nil }
        self.text = text
        if let seconds = (value["updated_at"] as? NSNumber)?.doubleValue, seconds > 0 {
            updatedAt = Date(timeIntervalSince1970: seconds)
        } else if let stamp = value["updated_at"] as? String {
            let format = ISO8601DateFormatter()
            format.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
            updatedAt = format.date(from: stamp) ?? ISO8601DateFormatter().date(from: stamp)
        }
    }

    /// "Aggiornato il 30 ott alle 10:42", or nothing for a profile never saved.
    var updatedText: String {
        guard let updatedAt else { return "" }
        let format = DateFormatter()
        format.locale = Locale(identifier: "it_IT")
        format.dateFormat = "d MMM 'alle' HH:mm"
        return "Aggiornato il " + format.string(from: updatedAt)
    }
}

final class MemoryPageView: NSView, NSTextViewDelegate {
    let heading = NSTextField(labelWithString: "Memoria")
    let summary = NSTextField(wrappingLabelWithString: "Quello che Arc sa di te e usa in ogni sessione. Puoi correggerlo, completarlo o cancellarne una parte.")
    let close = NSButton(title: "Torna alla conversazione", target: nil, action: nil)
    let save = NSButton(title: "Salva", target: nil, action: nil)
    let revert = NSButton(title: "Annulla le modifiche", target: nil, action: nil)
    let status = NSTextField(labelWithString: "")
    let editor = NSTextView()
    var onClose: (() -> Void)?
    var onSave: ((String) -> Void)?
    private(set) var saved: MemoryProfile?

    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        wantsLayer = true
        heading.font = .systemFont(ofSize: 24, weight: .semibold)
        heading.textColor = CapabilitiesPalette.text
        summary.font = .systemFont(ofSize: 13)
        summary.textColor = CapabilitiesPalette.quiet
        status.font = .systemFont(ofSize: 12)
        status.textColor = CapabilitiesPalette.quiet
        close.bezelStyle = .rounded
        close.image = NSImage(systemSymbolName: "arrow.uturn.backward", accessibilityDescription: nil)
        close.imagePosition = .imageLeading
        close.contentTintColor = EarendelPalette.accent
        close.keyEquivalent = "\u{1b}"
        close.target = self
        close.action = #selector(goBack(_:))
        save.bezelStyle = .rounded
        save.keyEquivalent = "s"
        save.keyEquivalentModifierMask = [.command]
        save.target = self
        save.action = #selector(saveText(_:))
        revert.bezelStyle = .rounded
        revert.target = self
        revert.action = #selector(revertText(_:))

        editor.isRichText = false
        editor.allowsUndo = true
        editor.font = .systemFont(ofSize: 14)
        editor.textColor = CapabilitiesPalette.text
        editor.insertionPointColor = EarendelPalette.accent
        editor.drawsBackground = false
        editor.textContainerInset = NSSize(width: 12, height: 12)
        editor.isAutomaticQuoteSubstitutionEnabled = false
        editor.delegate = self
        editor.setAccessibilityLabel("Profilo personale")
        editor.isVerticallyResizable = true
        editor.isHorizontallyResizable = false
        editor.minSize = NSSize(width: 0, height: 0)
        editor.maxSize = NSSize(width: CGFloat.greatestFiniteMagnitude, height: CGFloat.greatestFiniteMagnitude)
        editor.autoresizingMask = [.width]
        editor.textContainer?.widthTracksTextView = true
        let scroll = NSScrollView()
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.drawsBackground = false
        scroll.documentView = editor
        let card = NSView()
        card.wantsLayer = true
        card.layer?.cornerRadius = 10
        card.layer?.borderWidth = 1
        scroll.translatesAutoresizingMaskIntoConstraints = false
        card.addSubview(scroll)
        self.card = card

        let buttons = NSStackView(views: [status, NSView(), revert, save])
        buttons.spacing = 8
        let top = NSStackView(views: [heading, NSView(), close])
        [top, summary, card, buttons].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; addSubview($0) }
        let width = card.widthAnchor.constraint(equalToConstant: 720)
        width.priority = .defaultHigh
        NSLayoutConstraint.activate([
            top.topAnchor.constraint(equalTo: topAnchor, constant: 24),
            top.leadingAnchor.constraint(equalTo: card.leadingAnchor),
            top.trailingAnchor.constraint(equalTo: card.trailingAnchor),
            summary.topAnchor.constraint(equalTo: top.bottomAnchor, constant: 6),
            summary.leadingAnchor.constraint(equalTo: card.leadingAnchor),
            summary.trailingAnchor.constraint(equalTo: card.trailingAnchor),
            card.topAnchor.constraint(equalTo: summary.bottomAnchor, constant: 16),
            card.centerXAnchor.constraint(equalTo: centerXAnchor),
            card.leadingAnchor.constraint(greaterThanOrEqualTo: leadingAnchor, constant: 32),
            width,
            buttons.topAnchor.constraint(equalTo: card.bottomAnchor, constant: 12),
            buttons.leadingAnchor.constraint(equalTo: card.leadingAnchor),
            buttons.trailingAnchor.constraint(equalTo: card.trailingAnchor),
            buttons.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -24),
            scroll.topAnchor.constraint(equalTo: card.topAnchor, constant: 1),
            scroll.bottomAnchor.constraint(equalTo: card.bottomAnchor, constant: -1),
            scroll.leadingAnchor.constraint(equalTo: card.leadingAnchor, constant: 1),
            scroll.trailingAnchor.constraint(equalTo: card.trailingAnchor, constant: -1),
        ])
        showMessage("Caricamento…")
    }

    private var card = NSView()

    required init?(coder: NSCoder) { nil }

    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() {
        effectiveAppearance.performAsCurrentDrawingAppearance {
            layer?.backgroundColor = CapabilitiesPalette.page.cgColor
            card.layer?.backgroundColor = CapabilitiesPalette.card.cgColor
            card.layer?.borderColor = CapabilitiesPalette.cardEdge.cgColor
        }
    }

    var edited: Bool { saved != nil && editor.string != saved?.text }

    /// Loading or an error: the editor is read-only and the buttons are off.
    func showMessage(_ text: String) {
        status.stringValue = text
        editor.isEditable = saved != nil
        updateButtons()
    }

    func show(_ profile: MemoryProfile) {
        saved = profile
        editor.isEditable = true
        if editor.string != profile.text { editor.string = profile.text }
        status.stringValue = profile.text.isEmpty ? "Arc non ha ancora salvato niente su di te." : profile.updatedText
        updateButtons()
    }

    private func updateButtons() {
        save.isEnabled = edited && editor.string.utf8.count <= MemoryProfile.limit
        revert.isEnabled = edited
    }

    func textDidChange(_ notification: Notification) {
        updateButtons()
        if editor.string.utf8.count > MemoryProfile.limit {
            status.stringValue = "Il profilo è troppo lungo: al massimo \(MemoryProfile.limit / 1000) mila caratteri."
        } else if edited {
            status.stringValue = "Modifiche non salvate"
        }
    }

    @objc private func goBack(_ sender: Any?) { onClose?() }
    @objc private func saveText(_ sender: Any?) {
        guard edited else { return }
        status.stringValue = "Salvataggio…"
        save.isEnabled = false
        onSave?(editor.string)
    }
    @objc private func revertText(_ sender: Any?) {
        if let saved { show(saved) }
    }
}

/// Puts the page over the chat, loads the profile and saves edits.
final class MemoryPresenter {
    let view = MemoryPageView()
    var token: () -> String = { "" }
    private let session: URLSession = {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 8
        return URLSession(configuration: configuration)
    }()
    private let host = URL(string: "http://127.0.0.1:47321")!

    init() {
        view.onClose = { [weak self] in self?.hide() }
        view.onSave = { [weak self] text in self?.store(text) }
    }

    func show(over chat: NSView) {
        if view.superview == nil, let parent = chat.superview {
            parent.addSubview(view, positioned: .above, relativeTo: chat)
            NSLayoutConstraint.activate([
                view.leadingAnchor.constraint(equalTo: chat.leadingAnchor), view.trailingAnchor.constraint(equalTo: chat.trailingAnchor),
                view.topAnchor.constraint(equalTo: chat.topAnchor), view.bottomAnchor.constraint(equalTo: chat.bottomAnchor),
            ])
        }
        view.isHidden = false
        view.window?.makeFirstResponder(view.editor)
        if !view.edited { load() }
    }

    func hide() {
        view.isHidden = true
    }

    func load() {
        send("GET", body: nil) { [weak self] code, value in
            guard let self else { return }
            if code == 200, let value, let profile = MemoryProfile(value) {
                self.view.show(profile)
            } else {
                self.view.showMessage(memoryErrorText(code))
            }
        }
    }

    private func store(_ text: String) {
        send("POST", body: ["text": text]) { [weak self] code, value in
            guard let self else { return }
            if code == 200, let value, let profile = MemoryProfile(value) {
                self.view.show(profile)
            } else {
                self.view.showMessage(memoryErrorText(code) + " Le modifiche sono ancora qui.")
            }
        }
    }

    private func send(_ method: String, body: [String: Any]?, completion: @escaping (Int, [String: Any]?) -> Void) {
        guard let url = URL(string: MemoryProfile.path, relativeTo: host) else { return completion(0, nil) }
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.setValue("Bearer \(token())", forHTTPHeaderField: "Authorization")
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try? JSONSerialization.data(withJSONObject: body)
        }
        session.dataTask(with: request) { data, response, _ in
            let code = (response as? HTTPURLResponse)?.statusCode ?? 0
            let value = data.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }
            DispatchQueue.main.async { completion(code, value) }
        }.resume()
    }
}

func memoryErrorText(_ code: Int) -> String {
    switch code {
    case 403: return "Accedi alla chat per vedere la memoria."
    case 404: return "Questa versione del modulo locale non ha ancora la memoria."
    case 413: return "Il profilo è troppo lungo."
    default: return "Il modulo locale non risponde. Riprova tra qualche secondo."
    }
}
