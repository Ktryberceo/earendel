import Cocoa

/// The "Capacità" page: Arc's tools grouped by kind, where each works, whether it needs the
/// internet and its state on this Mac, then the installed models. Everything comes from the host
/// (`GET /earendel/capabilities`, capabilities.rs); the page decides nothing. A switch is drawn
/// only where the host offers one (`switch`), and flipping it posts `{"on": bool}`.

struct CapabilityTool: Equatable {
    let id: String
    let title: String
    let detail: String
    let place: String
    let internet: Bool
    var state: String
    var reason: String?
    let switchable: Bool

    init?(_ value: [String: Any]) {
        guard let id = value["id"] as? String, let title = value["title"] as? String,
              let detail = value["description"] as? String, let place = value["where"] as? String,
              let state = value["state"] as? String else { return nil }
        self.id = id
        self.title = title
        self.detail = detail
        self.place = place
        internet = value["internet"] as? Bool ?? false
        self.state = state
        reason = value["reason"] as? String
        switchable = value["switch"] as? Bool ?? false
    }

    var placeText: String {
        switch place {
        case "chat": return L("Chat")
        case "projects": return L("Progetti")
        default: return L("Chat e progetti")
        }
    }

    var stateText: String {
        switch state {
        case "active": return L("Attivo")
        case "off": return L("Spento")
        default: return L("Non disponibile")
        }
    }
}

struct CapabilityGroup: Equatable {
    let title: String
    var tools: [CapabilityTool]
}

/// One model on this Mac as the engine has it (capabilities.rs `models`): its name and quantisation as
/// Impostazioni › Modelli says them, the slot it serves, its window and whether it is in memory.
struct CapabilityModel: Equatable {
    let name: String
    var quant = ""
    var slotText = ""
    let context: Int?
    var loaded = false

    /// «Inkling 2 Mini · Q8_0».
    var title: String { quant.isEmpty ? name : "\(name) · \(quant)" }

    /// «Arc Heavy · contesto 262.144 token · in memoria».
    var facts: String {
        ([slotText, contextText] + (loaded ? [L("in memoria")] : [])).filter { !$0.isEmpty }.joined(separator: " · ")
    }

    var contextText: String {
        guard let context else { return L("contesto non applicabile") }
        let formatter = NumberFormatter()
        formatter.numberStyle = .decimal
        formatter.locale = L10n.locale
        return L("contesto \(formatter.string(from: NSNumber(value: context)) ?? String(context)) token")
    }
}

struct Capabilities: Equatable {
    var groups: [CapabilityGroup]
    /// `nil` when the model engine did not answer.
    var models: [CapabilityModel]?

    init?(_ value: [String: Any]) {
        guard let groups = value["groups"] as? [[String: Any]] else { return nil }
        self.groups = groups.compactMap { group in
            guard let title = group["title"] as? String, let tools = group["tools"] as? [[String: Any]] else { return nil }
            return CapabilityGroup(title: title, tools: tools.compactMap(CapabilityTool.init))
        }
        models = (value["models"] as? [[String: Any]])?.compactMap { item in
            guard let name = item["name"] as? String else { return nil }
            return CapabilityModel(name: name, quant: item["quant"] as? String ?? "", slotText: item["slot_text"] as? String ?? "",
                                   context: item["context"] as? Int, loaded: item["loaded"] as? Bool ?? false)
        }
    }

    mutating func replace(_ tool: CapabilityTool) {
        for g in groups.indices {
            if let t = groups[g].tools.firstIndex(where: { $0.id == tool.id }) { groups[g].tools[t] = tool }
        }
    }
}

/// The page's colours: the logo's Night, Ice and Paper and tints of them. Every text colour is AA
/// (≥ 4.5:1) on the page and on a card, in both appearances (CapabilitiesCheck.swift).
enum CapabilitiesPalette {
    // The theme of Impostazioni › Aspetto (Earendel's: Paper and Night, white and #0f2236 cards).
    static let page = NSColor(name: nil) { EarendelPalette.rgb(EarendelLook.colors(dark: $0.isDark).panel) }
    static let card = NSColor(name: nil) { EarendelPalette.rgb(EarendelLook.colors(dark: $0.isDark).card) }
    static let cardEdge = NSColor(name: nil) { $0.isDark ? EarendelPalette.ice.withAlphaComponent(0.14) : EarendelPalette.night.withAlphaComponent(0.10) }
    static let text = NSColor(name: nil) { EarendelPalette.rgb(EarendelLook.colors(dark: $0.isDark).text) }
    static let quiet = NSColor(name: nil) { EarendelPalette.rgb(EarendelLook.colors(dark: $0.isDark).muted) }
    static let chip = NSColor(name: nil) { $0.isDark ? EarendelPalette.ice.withAlphaComponent(0.10) : EarendelPalette.ice.withAlphaComponent(0.45) }
    /// Pairs the check measures: (text, background).
    static let pairs: [(String, NSColor, NSColor)] = [
        ("testo su pagina", text, page), ("testo su scheda", text, card),
        ("secondario su pagina", quiet, page), ("secondario su scheda", quiet, card),
        ("accento su pagina", EarendelPalette.accent, page), ("accento su scheda", EarendelPalette.accent, card),
    ]
}

private final class FlippedStack: NSView {
    override var isFlipped: Bool { true }
}

/// A small rounded label: where a tool works, whether it needs the internet.
final class CapabilityChip: NSView {
    let label: NSTextField

    init(symbol: String, text: String) {
        label = NSTextField(labelWithString: text)
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        wantsLayer = true
        let icon = NSImageView(image: NSImage(systemSymbolName: symbol, accessibilityDescription: nil) ?? NSImage())
        icon.symbolConfiguration = .init(pointSize: 10, weight: .medium)
        icon.contentTintColor = CapabilitiesPalette.quiet
        icon.cell?.setAccessibilityElement(false)  // the chip's text says it; VoiceOver read the symbol's name
        label.font = .systemFont(ofSize: 11, weight: .medium)
        label.textColor = CapabilitiesPalette.quiet
        [icon, label].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; addSubview($0) }
        NSLayoutConstraint.activate([
            heightAnchor.constraint(equalToConstant: 20),
            icon.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 7),
            icon.centerYAnchor.constraint(equalTo: centerYAnchor),
            label.leadingAnchor.constraint(equalTo: icon.trailingAnchor, constant: 4),
            label.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -8),
            label.centerYAnchor.constraint(equalTo: centerYAnchor),
        ])
        setAccessibilityElement(false)
    }

    required init?(coder: NSCoder) { nil }

    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() {
        effectiveAppearance.performAsCurrentDrawingAppearance {
            layer?.cornerRadius = 9
            layer?.backgroundColor = CapabilitiesPalette.chip.cgColor
        }
    }
}

/// One tool: title, one line of description, chips, the state and, when offered, a switch.
final class CapabilityRowView: NSView {
    private(set) var tool: CapabilityTool
    let title = NSTextField(labelWithString: "")
    let detail = NSTextField(wrappingLabelWithString: "")
    let state = NSTextField(labelWithString: "")
    let reason = NSTextField(wrappingLabelWithString: "")
    let toggle = NSSwitch()
    var onSwitch: ((CapabilityTool, Bool) -> Void)?

    init(tool: CapabilityTool) {
        self.tool = tool
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        title.font = .systemFont(ofSize: 13, weight: .semibold)
        title.textColor = CapabilitiesPalette.text
        detail.font = .systemFont(ofSize: 12)
        detail.textColor = CapabilitiesPalette.quiet
        reason.font = .systemFont(ofSize: 12)
        reason.textColor = CapabilitiesPalette.quiet
        state.font = .systemFont(ofSize: 12, weight: .medium)
        state.alignment = .right
        toggle.controlSize = .small
        toggle.target = self
        toggle.action = #selector(flip(_:))
        var chips: [NSView] = [CapabilityChip(symbol: tool.place == "projects" ? "folder" : "bubble.left", text: tool.placeText)]
        chips.append(CapabilityChip(symbol: tool.internet ? "globe" : "wifi.slash", text: tool.internet ? L("Serve internet") : L("Senza internet")))
        let chipRow = NSView()
        var previous: NSView?
        for chip in chips {
            chipRow.addSubview(chip)
            NSLayoutConstraint.activate([
                chip.leadingAnchor.constraint(equalTo: previous?.trailingAnchor ?? chipRow.leadingAnchor, constant: previous == nil ? 0 : 6),
                chip.topAnchor.constraint(equalTo: chipRow.topAnchor),
                chip.bottomAnchor.constraint(equalTo: chipRow.bottomAnchor),
            ])
            previous = chip
        }
        previous?.trailingAnchor.constraint(lessThanOrEqualTo: chipRow.trailingAnchor).isActive = true
        let text = NSStackView(views: [title, detail, chipRow, reason])
        text.orientation = .vertical
        text.alignment = .leading
        text.spacing = 4
        text.distribution = .fill
        text.setCustomSpacing(8, after: detail)
        let side = NSStackView(views: [state, toggle])
        side.orientation = .vertical
        side.alignment = .trailing
        side.spacing = 6
        side.distribution = .fill
        [text, side].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; addSubview($0) }
        NSLayoutConstraint.activate([
            text.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 16),
            text.topAnchor.constraint(equalTo: topAnchor, constant: 12),
            text.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -12),
            side.leadingAnchor.constraint(equalTo: text.trailingAnchor, constant: 16),
            side.bottomAnchor.constraint(lessThanOrEqualTo: bottomAnchor, constant: -12),
            side.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -16),
            side.topAnchor.constraint(equalTo: topAnchor, constant: 12),
            side.widthAnchor.constraint(equalToConstant: 110),
            detail.widthAnchor.constraint(equalTo: text.widthAnchor),
            reason.widthAnchor.constraint(equalTo: text.widthAnchor),
        ])
        setAccessibilityElement(true)
        setAccessibilityRole(.group)
        show(tool)
    }

    required init?(coder: NSCoder) { nil }

    func show(_ tool: CapabilityTool) {
        self.tool = tool
        title.stringValue = tool.title
        detail.stringValue = tool.detail
        state.stringValue = tool.stateText
        state.textColor = tool.state == "active" ? EarendelPalette.accent : CapabilitiesPalette.quiet
        reason.stringValue = tool.reason.map { L("Motivo: \($0)") } ?? ""
        reason.isHidden = tool.reason == nil
        toggle.isHidden = !tool.switchable
        toggle.isEnabled = true
        toggle.state = tool.state == "active" ? .on : .off
        toggle.setAccessibilityLabel(tool.title)
        let place = tool.placeText.lowercased()
        let net = tool.internet ? L("serve internet") : L("senza internet")
        setAccessibilityLabel("\(tool.title). \(tool.detail) \(place), \(net). \(tool.stateText)\(tool.reason.map { ": \($0)" } ?? "")")
    }

    @objc private func flip(_ sender: NSSwitch) {
        sender.isEnabled = false
        onSwitch?(tool, sender.state == .on)
    }

    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() {
        wantsLayer = true
        effectiveAppearance.performAsCurrentDrawingAppearance {
            layer?.cornerRadius = 10
            layer?.borderWidth = 1
            layer?.backgroundColor = CapabilitiesPalette.card.cgColor
            layer?.borderColor = CapabilitiesPalette.cardEdge.cgColor
        }
    }
}

/// The page itself, drawn over the chat. `close` goes back to the conversation.
final class CapabilitiesView: NSView {
    private let list = NSStackView()
    let heading = NSTextField(labelWithString: L("Capacità"))
    let summary = NSTextField(wrappingLabelWithString: L("Cosa può fare Arc su questo Mac, dove funziona e cosa gli manca."))
    let close = NSButton(title: L("Torna alla conversazione"), target: nil, action: nil)
    var onClose: (() -> Void)?
    var onSwitch: ((CapabilityTool, Bool) -> Void)?
    private(set) var rows: [CapabilityRowView] = []
    private(set) var shown: Capabilities?

    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        wantsLayer = true
        heading.font = .systemFont(ofSize: 24, weight: .semibold)
        heading.textColor = CapabilitiesPalette.text
        heading.setAccessibilityRole(.staticText)
        summary.font = .systemFont(ofSize: 13)
        summary.textColor = CapabilitiesPalette.quiet
        close.bezelStyle = .rounded
        close.image = NSImage(systemSymbolName: "arrow.uturn.backward", accessibilityDescription: nil)
        close.imagePosition = .imageLeading
        close.contentTintColor = EarendelPalette.accent
        close.target = self
        close.action = #selector(goBack(_:))
        close.keyEquivalent = "\u{1b}"
        list.orientation = .vertical
        list.alignment = .leading
        list.spacing = 8
        list.distribution = .fill
        list.translatesAutoresizingMaskIntoConstraints = false
        let document = FlippedStack()
        document.translatesAutoresizingMaskIntoConstraints = false
        document.addSubview(list)
        let scroll = NSScrollView()
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.documentView = document
        let top = NSView()
        [heading, close].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; top.addSubview($0) }
        NSLayoutConstraint.activate([
            heading.leadingAnchor.constraint(equalTo: top.leadingAnchor),
            heading.topAnchor.constraint(equalTo: top.topAnchor),
            heading.bottomAnchor.constraint(equalTo: top.bottomAnchor),
            close.trailingAnchor.constraint(equalTo: top.trailingAnchor),
            close.leadingAnchor.constraint(greaterThanOrEqualTo: heading.trailingAnchor, constant: 16),
            close.centerYAnchor.constraint(equalTo: heading.centerYAnchor),
        ])
        [top, summary, scroll].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; addSubview($0) }
        let width = list.widthAnchor.constraint(equalToConstant: 720)
        width.priority = .wish
        NSLayoutConstraint.activate([
            top.topAnchor.constraint(equalTo: topAnchor, constant: 24),
            top.leadingAnchor.constraint(equalTo: list.leadingAnchor),
            top.trailingAnchor.constraint(equalTo: list.trailingAnchor),
            summary.topAnchor.constraint(equalTo: top.bottomAnchor, constant: 6),
            summary.leadingAnchor.constraint(equalTo: list.leadingAnchor),
            summary.trailingAnchor.constraint(equalTo: list.trailingAnchor),
            scroll.topAnchor.constraint(equalTo: summary.bottomAnchor, constant: 12),
            scroll.leadingAnchor.constraint(equalTo: leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: trailingAnchor),
            scroll.bottomAnchor.constraint(equalTo: bottomAnchor),
            document.leadingAnchor.constraint(equalTo: scroll.contentView.leadingAnchor),
            document.trailingAnchor.constraint(equalTo: scroll.contentView.trailingAnchor),
            document.topAnchor.constraint(equalTo: scroll.contentView.topAnchor),
            list.topAnchor.constraint(equalTo: document.topAnchor, constant: 8),
            list.bottomAnchor.constraint(equalTo: document.bottomAnchor, constant: -32),
            list.centerXAnchor.constraint(equalTo: document.centerXAnchor),
            list.leadingAnchor.constraint(greaterThanOrEqualTo: document.leadingAnchor, constant: 32),
            width,
        ])
        showMessage(L("Caricamento…"))
    }

    required init?(coder: NSCoder) { nil }

    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() {
        effectiveAppearance.performAsCurrentDrawingAppearance { layer?.backgroundColor = CapabilitiesPalette.page.cgColor }
    }

    @objc private func goBack(_ sender: Any?) { onClose?() }

    func showMessage(_ text: String) {
        shown = nil
        rows = []
        list.arrangedSubviews.forEach { $0.removeFromSuperview() }
        let label = NSTextField(wrappingLabelWithString: text)
        label.font = .systemFont(ofSize: 13)
        label.textColor = CapabilitiesPalette.quiet
        add(label)
    }

    func show(_ capabilities: Capabilities) {
        // Same rows and same models: only the tools' states change. A model loaded, swapped or downloaded
        // since the page last loaded redraws the list (it kept «in memoria» of the first load).
        if capabilities.groups.map({ $0.tools.map(\.id) }) == shown?.groups.map({ $0.tools.map(\.id) }) && capabilities.models == shown?.models {
            for tool in capabilities.groups.flatMap(\.tools) { update(tool) }
            shown = capabilities
            return
        }
        shown = capabilities
        rows = []
        list.arrangedSubviews.forEach { $0.removeFromSuperview() }
        for (index, group) in capabilities.groups.enumerated() where !group.tools.isEmpty {
            add(header(group.title, first: index == 0))
            for tool in group.tools {
                let row = CapabilityRowView(tool: tool)
                row.onSwitch = { [weak self] tool, on in self?.onSwitch?(tool, on) }
                rows.append(row)
                add(row)
            }
        }
        add(header(L("Modelli installati"), first: false))
        if let models = capabilities.models, !models.isEmpty {
            for model in models { add(modelRow(model)) }
        } else {
            let label = NSTextField(wrappingLabelWithString: capabilities.models == nil ? L("Il motore dei modelli non risponde: elenco dei modelli non disponibile.") : L("Nessun modello installato."))
            label.font = .systemFont(ofSize: 12)
            label.textColor = CapabilitiesPalette.quiet
            add(label)
        }
    }

    func update(_ tool: CapabilityTool) {
        shown?.replace(tool)
        rows.first(where: { $0.tool.id == tool.id })?.show(tool)
    }

    private func add(_ view: NSView) {
        view.translatesAutoresizingMaskIntoConstraints = false
        list.addArrangedSubview(view)
        view.widthAnchor.constraint(equalTo: list.widthAnchor).isActive = true
    }

    private func header(_ title: String, first: Bool) -> NSView {
        let label = NSTextField(labelWithString: title.uppercased())
        label.font = .systemFont(ofSize: 11, weight: .semibold)
        label.textColor = EarendelPalette.accent
        label.setAccessibilityRole(.staticText)
        let rule = SectionRule()
        let box = NSView()
        [label, rule].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; box.addSubview($0) }
        label.setContentHuggingPriority(.required, for: .horizontal)
        NSLayoutConstraint.activate([
            label.leadingAnchor.constraint(equalTo: box.leadingAnchor, constant: 2),
            label.topAnchor.constraint(equalTo: box.topAnchor, constant: first ? 4 : 18),
            label.bottomAnchor.constraint(equalTo: box.bottomAnchor, constant: -2),
            rule.leadingAnchor.constraint(equalTo: label.trailingAnchor, constant: 8),
            rule.trailingAnchor.constraint(equalTo: box.trailingAnchor),
            rule.centerYAnchor.constraint(equalTo: label.centerYAnchor),
        ])
        return box
    }

    private func modelRow(_ model: CapabilityModel) -> NSView {
        let icon = NSImageView(image: NSImage(systemSymbolName: "cpu", accessibilityDescription: nil) ?? NSImage())
        icon.contentTintColor = EarendelPalette.accent
        icon.cell?.setAccessibilityElement(false)
        let name = NSTextField(labelWithString: model.title)
        name.font = .monospacedSystemFont(ofSize: 12, weight: .medium)
        name.textColor = CapabilitiesPalette.text
        let context = NSTextField(labelWithString: model.facts)
        context.font = .systemFont(ofSize: 12)
        context.textColor = CapabilitiesPalette.quiet
        let card = CardView()
        [icon, name, context].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; card.addSubview($0) }
        NSLayoutConstraint.activate([
            card.heightAnchor.constraint(equalToConstant: 36),
            icon.leadingAnchor.constraint(equalTo: card.leadingAnchor, constant: 16),
            icon.centerYAnchor.constraint(equalTo: card.centerYAnchor),
            icon.widthAnchor.constraint(equalToConstant: 16),
            icon.heightAnchor.constraint(equalToConstant: 16),
            name.leadingAnchor.constraint(equalTo: icon.trailingAnchor, constant: 8),
            name.centerYAnchor.constraint(equalTo: card.centerYAnchor),
            context.leadingAnchor.constraint(greaterThanOrEqualTo: name.trailingAnchor, constant: 8),
            context.trailingAnchor.constraint(equalTo: card.trailingAnchor, constant: -16),
            context.centerYAnchor.constraint(equalTo: card.centerYAnchor),
        ])
        card.setAccessibilityElement(true)
        card.setAccessibilityLabel("\(model.title), \(model.facts)")
        return card
    }
}

private final class CardView: NSView {
    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() {
        wantsLayer = true
        effectiveAppearance.performAsCurrentDrawingAppearance {
            layer?.cornerRadius = 10
            layer?.borderWidth = 1
            layer?.backgroundColor = CapabilitiesPalette.card.cgColor
            layer?.borderColor = CapabilitiesPalette.cardEdge.cgColor
        }
    }
}

/// Shows the page over the chat and talks to the host for it.
final class CapabilitiesPresenter {
    let view = CapabilitiesView()
    var token: () -> String = { "" }
    private(set) var isShown = false
    private let session: URLSession = {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 8
        return URLSession(configuration: configuration)
    }()
    private let host = URL(string: "http://127.0.0.1:47321")!

    init() {
        view.onClose = { [weak self] in self?.hide() }
        view.onSwitch = { [weak self] tool, on in self?.flip(tool, on) }
    }

    /// Puts the page over `chat` (same edges) and loads it.
    func show(over chat: NSView) {
        if view.superview == nil, let parent = chat.superview {
            parent.addSubview(view, positioned: .above, relativeTo: chat)
            NSLayoutConstraint.activate([
                view.leadingAnchor.constraint(equalTo: chat.leadingAnchor), pageTrailing(view, on: chat),
                view.topAnchor.constraint(equalTo: chat.topAnchor), view.bottomAnchor.constraint(equalTo: chat.bottomAnchor),
            ])
        }
        view.isHidden = false
        isShown = true
        view.window?.makeFirstResponder(view.close)
        load()
    }

    func hide() {
        view.isHidden = true
        isShown = false
    }

    func load() {
        send("GET", "/earendel/capabilities", body: nil) { [weak self] code, value in
            guard let self else { return }
            if code == 200, let value, let capabilities = Capabilities(value) {
                self.view.show(capabilities)
            } else {
                self.view.showMessage(code == 403 ? L("Accedi alla chat per vedere le capacità.") : L("Il modulo locale non risponde. Riprova tra qualche secondo."))
            }
        }
    }

    private func flip(_ tool: CapabilityTool, _ on: Bool) {
        send("POST", "/earendel/capabilities/\(tool.id)", body: ["on": on]) { [weak self] code, value in
            guard let self else { return }
            if code == 200, let value, let updated = CapabilityTool(value) {
                self.view.update(updated)
            } else {
                self.view.update(tool)
            }
        }
    }

    private func send(_ method: String, _ path: String, body: [String: Any]?, completion: @escaping (Int, [String: Any]?) -> Void) {
        guard let url = URL(string: path, relativeTo: host) else { return completion(0, nil) }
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
