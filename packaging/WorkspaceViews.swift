import Cocoa

/// The native panels around the chat (design docs/design/journal-and-workspace-ui.md §3):
/// the sessions sidebar, the status bar and the right column. They draw what the host says
/// (`/earendel/status`, `/earendel/sessions`); none of them decides a state.

private let hostURL = URL(string: "http://127.0.0.1:47321")!

/// Authenticated JSON requests to the local host.
final class WorkspaceClient {
    var token = ""
    private let session: URLSession = {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 8
        return URLSession(configuration: configuration)
    }()

    func request(_ method: String, _ path: String, completion: @escaping (Int, [String: Any]?) -> Void) {
        guard let url = URL(string: path, relativeTo: hostURL) else { return completion(0, nil) }
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        session.dataTask(with: request) { data, response, _ in
            let code = (response as? HTTPURLResponse)?.statusCode ?? 0
            let value = data.flatMap { bytes -> [String: Any]? in
                guard bytes.count <= 4_194_304 else { return nil }
                return try? JSONSerialization.jsonObject(with: bytes) as? [String: Any]
            }
            DispatchQueue.main.async { completion(code, value) }
        }.resume()
    }
}

// MARK: - Shared drawing

private func smallCaps(_ text: String, color: NSColor = .secondaryLabelColor) -> NSTextField {
    let label = NSTextField(labelWithString: "")
    label.attributedStringValue = NSAttributedString(string: text, attributes: [
        .font: NSFont.systemFont(ofSize: 11, weight: .semibold),
        .kern: 1.2,
        .foregroundColor: color,
    ])
    return label
}

/// A round state mark; `hollow` draws a ring.
final class DotView: NSView {
    var color: NSColor = .systemGray { didSet { needsDisplay = true } }
    var hollow = false { didSet { needsDisplay = true } }
    var pulsing = false {
        didSet {
            guard pulsing != oldValue else { return }
            wantsLayer = true
            if pulsing {
                let pulse = CABasicAnimation(keyPath: "opacity")
                pulse.fromValue = 1
                pulse.toValue = 0.35
                pulse.duration = 0.9
                pulse.autoreverses = true
                pulse.repeatCount = .infinity
                layer?.add(pulse, forKey: "pulse")
            } else {
                layer?.removeAnimation(forKey: "pulse")
            }
        }
    }

    convenience init(size: CGFloat) {
        self.init(frame: NSRect(x: 0, y: 0, width: size, height: size))
        translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([widthAnchor.constraint(equalToConstant: size), heightAnchor.constraint(equalToConstant: size)])
    }

    override func draw(_ dirtyRect: NSRect) {
        let inset: CGFloat = hollow ? 1 : 0
        let path = NSBezierPath(ovalIn: bounds.insetBy(dx: inset, dy: inset))
        if hollow {
            color.setStroke()
            path.lineWidth = 1.2
            path.stroke()
        } else {
            color.setFill()
            path.fill()
        }
    }
}

/// The sidebar dot for a host state.
func dotStyle(for state: String) -> (color: NSColor, hollow: Bool, pulsing: Bool) {
    switch state {
    case "working": return (.systemGreen, false, true)
    case "needs_input": return (.systemOrange, false, false)
    case "failed": return (.systemRed, false, false)
    case "unread": return (EarendelPalette.accent, false, false)
    case "done": return (.tertiaryLabelColor, false, false)
    default: return (.tertiaryLabelColor, true, false)
    }
}

// MARK: - Status bar

/// "Arc pronto · Heavy" on the left with the resident model's dot; load or download text and,
/// in Advanced, the shown chat's elapsed time on the right (design §3.6). While models still
/// download in the background (EAR-132), a chip on the right names the current one with its
/// percentage, speed and time left, opens the full list, and offers Pausa/Riprendi.
final class StatusBarView: NSView {
    var onDetails: (() -> Void)?
    var onDownloads: (() -> Void)?
    /// true pauses, false resumes.
    var onPauseDownloads: ((Bool) -> Void)?
    /// False once the host answers 404 to pause (Ollama, no engine): the button stays hidden.
    var pauseAvailable = true { didSet { renderDownloads() } }
    let downloadsChip = NSButton(title: "", target: nil, action: nil)
    let downloadsPause = NSButton(title: "", target: nil, action: nil)
    private(set) var downloads: DownloadsStatus?
    private let dot = DotView(size: 8)
    private let line = NSTextField(labelWithString: "")
    private let folder = NSImageView()
    private let project = NSTextField(labelWithString: "")
    private let right = NSTextField(labelWithString: "")
    private(set) var status: [String: Any]?

    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        for label in [line, project, right] {
            label.font = .systemFont(ofSize: 12)
            label.textColor = .secondaryLabelColor
            label.lineBreakMode = .byTruncatingTail
            label.translatesAutoresizingMaskIntoConstraints = false
            label.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        }
        right.alignment = .right
        folder.image = NSImage(systemSymbolName: "folder", accessibilityDescription: "Progetto")
        folder.contentTintColor = .secondaryLabelColor
        folder.symbolConfiguration = .init(pointSize: 10, weight: .regular)
        folder.translatesAutoresizingMaskIntoConstraints = false
        let health = NSButton(title: "", target: self, action: #selector(details(_:)))
        health.isBordered = false
        health.translatesAutoresizingMaskIntoConstraints = false
        health.setAccessibilityLabel("Stato del motore")
        let separator = NSBox()
        separator.boxType = .separator
        separator.translatesAutoresizingMaskIntoConstraints = false
        downloadsChip.isBordered = false
        downloadsChip.image = NSImage(systemSymbolName: "arrow.down.circle", accessibilityDescription: nil)
        downloadsChip.imagePosition = .imageLeading
        downloadsChip.symbolConfiguration = .init(pointSize: 11, weight: .regular)
        downloadsChip.contentTintColor = EarendelPalette.petrol
        downloadsChip.font = .monospacedDigitSystemFont(ofSize: 12, weight: .regular)
        downloadsChip.lineBreakMode = .byTruncatingTail
        downloadsChip.target = self
        downloadsChip.action = #selector(showDownloads(_:))
        downloadsChip.toolTip = "Modelli in download: mostra l’elenco"
        downloadsChip.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        downloadsPause.isBordered = false
        downloadsPause.imagePosition = .imageOnly
        downloadsPause.symbolConfiguration = .init(pointSize: 11, weight: .regular)
        downloadsPause.contentTintColor = .secondaryLabelColor
        downloadsPause.target = self
        downloadsPause.action = #selector(pauseDownloads(_:))
        let trailing = NSStackView(views: [downloadsChip, downloadsPause, right])
        trailing.orientation = .horizontal
        trailing.spacing = 8
        trailing.setCustomSpacing(14, after: downloadsPause)
        trailing.detachesHiddenViews = true
        trailing.translatesAutoresizingMaskIntoConstraints = false
        [separator, dot, line, health, folder, project, trailing].forEach(addSubview)
        NSLayoutConstraint.activate([
            heightAnchor.constraint(equalToConstant: 24),
            separator.topAnchor.constraint(equalTo: topAnchor),
            separator.leadingAnchor.constraint(equalTo: leadingAnchor),
            separator.trailingAnchor.constraint(equalTo: trailingAnchor),
            dot.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 12),
            dot.centerYAnchor.constraint(equalTo: centerYAnchor),
            line.leadingAnchor.constraint(equalTo: dot.trailingAnchor, constant: 7),
            line.centerYAnchor.constraint(equalTo: centerYAnchor),
            health.leadingAnchor.constraint(equalTo: dot.leadingAnchor, constant: -4),
            health.trailingAnchor.constraint(equalTo: line.trailingAnchor, constant: 4),
            health.topAnchor.constraint(equalTo: topAnchor),
            health.bottomAnchor.constraint(equalTo: bottomAnchor),
            folder.leadingAnchor.constraint(equalTo: line.trailingAnchor, constant: 16),
            folder.centerYAnchor.constraint(equalTo: centerYAnchor),
            project.leadingAnchor.constraint(equalTo: folder.trailingAnchor, constant: 4),
            project.centerYAnchor.constraint(equalTo: centerYAnchor),
            trailing.leadingAnchor.constraint(greaterThanOrEqualTo: project.trailingAnchor, constant: 16),
            trailing.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -12),
            trailing.centerYAnchor.constraint(equalTo: centerYAnchor),
        ])
        update(status: nil, mode: .simple, chat: nil, project: nil)
    }

    required init?(coder: NSCoder) { nil }

    func update(status: [String: Any]?, mode: ViewMode, chat: String?, project name: String?) {
        self.status = status
        downloads = DownloadsStatus(status: status)
        renderDownloads()
        guard var status else {
            dot.color = .tertiaryLabelColor
            dot.hollow = true
            line.stringValue = "Stato di Arc non disponibile"
            right.stringValue = ""
            showProject(name)
            return
        }
        let tone = status["tone"] as? String ?? ""
        dot.hollow = tone == "idle"
        dot.color = ["ready": .systemGreen, "loading": EarendelPalette.petrol, "down": .systemRed][tone] ?? .tertiaryLabelColor
        dot.pulsing = tone == "loading"
        line.stringValue = status["line"] as? String ?? ""
        line.textColor = tone == "down" ? .systemRed : .secondaryLabelColor
        // The chip already says what downloads; the host's activity text would repeat it.
        if downloads?.visible == true, (status["activity"] as? String)?.hasPrefix("Scarico ") == true {
            status["activity"] = nil
        }
        right.stringValue = statusRightText(status: status, mode: mode, chat: chat)
        showProject(name)
    }

    private func renderDownloads() {
        guard let downloads, downloads.visible else {
            downloadsChip.isHidden = true
            downloadsPause.isHidden = true
            return
        }
        downloadsChip.isHidden = false
        downloadsChip.title = downloads.chipText
        downloadsChip.setAccessibilityLabel("Download dei modelli: " + downloads.chipText)
        let failed = downloads.current?.state == "failed"
        downloadsChip.contentTintColor = failed ? .systemOrange : downloads.paused ? .secondaryLabelColor : EarendelPalette.petrol
        downloadsChip.image = NSImage(systemSymbolName: failed ? "exclamationmark.arrow.circlepath"
                                      : downloads.paused ? "pause.circle" : "arrow.down.circle", accessibilityDescription: nil)
        downloadsPause.isHidden = !pauseAvailable || !(downloads.canPause || downloads.canResume)
        let title = downloads.canResume ? "Riprendi i download" : "Metti in pausa i download"
        downloadsPause.image = NSImage(systemSymbolName: downloads.canResume ? "play.fill" : "pause.fill", accessibilityDescription: title)
        downloadsPause.toolTip = title
        downloadsPause.setAccessibilityLabel(title)
    }

    @objc private func showDownloads(_ sender: Any?) {
        onDownloads?()
    }

    @objc private func pauseDownloads(_ sender: Any?) {
        guard let downloads else { return }
        onPauseDownloads?(!downloads.canResume)
    }

    private func showProject(_ name: String?) {
        project.stringValue = name ?? ""
        folder.isHidden = name == nil
        project.isHidden = name == nil
    }

    @objc private func details(_ sender: Any?) {
        onDetails?()
    }
}

/// The text of the status popover: engine, resident models, what is happening.
func statusDetails(_ status: [String: Any]?) -> String {
    guard let status else { return "Il motore di Arc non risponde a questa richiesta di stato." }
    var lines: [String] = []
    let reachable = (status["ollama"] as? [String: Any])?["reachable"] as? Bool ?? false
    lines.append(reachable ? "Motore dei modelli: raggiungibile" : "Motore dei modelli: non raggiungibile")
    let resident = status["resident"] as? [[String: Any]] ?? []
    if resident.isEmpty {
        lines.append("In memoria: nessun modello")
    } else {
        lines.append("In memoria:")
        for model in resident {
            lines.append("  \(model["role"] as? String ?? "") (\(model["model"] as? String ?? ""))")
        }
    }
    if let activity = status["activity"] as? String, !activity.isEmpty { lines.append(activity) }
    return lines.joined(separator: "\n")
}

// MARK: - Sessions sidebar

private final class FlippedView: NSView {
    override var isFlipped: Bool { true }
}

private final class SessionRowView: NSView {
    let row: SessionRow
    var onClick: ((SessionRow, Bool) -> Void)?
    var selected = false { didSet { needsDisplay = true } }

    init(row: SessionRow, mode: ViewMode, now: Date) {
        self.row = row
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        let style = dotStyle(for: row.state)
        let dot = DotView(size: 7)
        dot.color = style.color
        dot.hollow = style.hollow
        dot.pulsing = style.pulsing
        let title = NSTextField(labelWithString: row.title)
        title.font = .systemFont(ofSize: 14, weight: row.state == "unread" ? .semibold : .regular)
        title.textColor = .labelColor
        title.lineBreakMode = .byTruncatingTail
        title.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        let age = NSTextField(labelWithString: relativeAge(row.updatedAt, now: now))
        age.font = .systemFont(ofSize: 12)
        age.textColor = .tertiaryLabelColor
        age.setContentCompressionResistancePriority(.required, for: .horizontal)
        [dot, title, age].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; addSubview($0) }
        var constraints = [
            dot.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 10),
            dot.centerYAnchor.constraint(equalTo: title.centerYAnchor),
            title.leadingAnchor.constraint(equalTo: dot.trailingAnchor, constant: 8),
            title.topAnchor.constraint(equalTo: topAnchor, constant: 5),
            age.leadingAnchor.constraint(greaterThanOrEqualTo: title.trailingAnchor, constant: 8),
            age.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -10),
            age.firstBaselineAnchor.constraint(equalTo: title.firstBaselineAnchor),
        ]
        if mode == .advanced, let project = row.project {
            let label = NSTextField(labelWithString: project)
            label.font = .systemFont(ofSize: 12)
            label.textColor = .tertiaryLabelColor
            label.lineBreakMode = .byTruncatingTail
            label.translatesAutoresizingMaskIntoConstraints = false
            addSubview(label)
            constraints += [
                label.leadingAnchor.constraint(equalTo: title.leadingAnchor),
                label.trailingAnchor.constraint(lessThanOrEqualTo: trailingAnchor, constant: -10),
                label.topAnchor.constraint(equalTo: title.bottomAnchor, constant: 1),
                label.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -5),
            ]
        } else {
            constraints.append(title.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -5))
        }
        NSLayoutConstraint.activate(constraints)
        toolTip = [row.title, row.stateText].filter { !$0.isEmpty }.joined(separator: "\n")
        setAccessibilityElement(true)
        setAccessibilityRole(.button)
        setAccessibilityLabel([row.title, row.stateText].filter { !$0.isEmpty }.joined(separator: ", "))
    }

    required init?(coder: NSCoder) { nil }

    override func draw(_ dirtyRect: NSRect) {
        guard selected else { return }
        NSColor.quaternaryLabelColor.setFill()
        NSBezierPath(roundedRect: bounds.insetBy(dx: 4, dy: 1), xRadius: 5, yRadius: 5).fill()
    }

    override func mouseDown(with event: NSEvent) {
        onClick?(row, event.modifierFlags.contains(.shift))
    }

    override func accessibilityPerformPress() -> Bool {
        onClick?(row, false)
        return true
    }
}

/// Conversations with the host's state dot, pinned first, then by recency (design §3.2).
final class SessionsSidebarView: NSView, NSSearchFieldDelegate {
    var onOpen: ((String) -> Void)?
    var onPin: ((String) -> Void)?
    var onNew: (() -> Void)?
    var mode: ViewMode = .simple { didSet { if mode != oldValue { rebuild() } } }
    private(set) var rows: [SessionRow] = []
    private var available = true
    private var selectedChat: String?
    private let list = NSStackView()
    private let search = NSSearchField()

    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        let background = NSVisualEffectView()
        background.material = .sidebar
        background.blendingMode = .behindWindow
        background.translatesAutoresizingMaskIntoConstraints = false
        addSubview(background)

        let new = NSButton(title: "Nuova conversazione", image: NSImage(systemSymbolName: "square.and.pencil", accessibilityDescription: nil) ?? NSImage(),
                           target: self, action: #selector(newChat(_:)))
        new.isBordered = false
        new.imagePosition = .imageLeading
        new.font = .systemFont(ofSize: 14)
        new.contentTintColor = .labelColor
        new.toolTip = "Nuova conversazione (⌘N)"
        let keys = NSTextField(labelWithString: "⌘N")
        keys.font = .systemFont(ofSize: 11, weight: .medium)
        keys.textColor = .tertiaryLabelColor
        search.placeholderString = "Cerca…"
        search.delegate = self
        search.controlSize = .small
        search.focusRingType = .none
        list.orientation = .vertical
        list.alignment = .leading
        list.spacing = 0
        list.translatesAutoresizingMaskIntoConstraints = false
        let document = FlippedView()
        document.translatesAutoresizingMaskIntoConstraints = false
        document.addSubview(list)
        let scroll = NSScrollView()
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.documentView = document
        let separator = NSBox()
        separator.boxType = .separator
        [new, keys, search, scroll, separator].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; addSubview($0) }
        NSLayoutConstraint.activate([
            background.topAnchor.constraint(equalTo: topAnchor),
            background.bottomAnchor.constraint(equalTo: bottomAnchor),
            background.leadingAnchor.constraint(equalTo: leadingAnchor),
            background.trailingAnchor.constraint(equalTo: trailingAnchor),
            new.topAnchor.constraint(equalTo: safeAreaLayoutGuide.topAnchor, constant: 12),
            new.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 12),
            keys.centerYAnchor.constraint(equalTo: new.centerYAnchor),
            keys.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -12),
            search.topAnchor.constraint(equalTo: new.bottomAnchor, constant: 10),
            search.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 10),
            search.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -10),
            scroll.topAnchor.constraint(equalTo: search.bottomAnchor, constant: 8),
            scroll.leadingAnchor.constraint(equalTo: leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: trailingAnchor),
            scroll.bottomAnchor.constraint(equalTo: bottomAnchor),
            document.leadingAnchor.constraint(equalTo: scroll.contentView.leadingAnchor),
            document.trailingAnchor.constraint(equalTo: scroll.contentView.trailingAnchor),
            document.topAnchor.constraint(equalTo: scroll.contentView.topAnchor),
            list.topAnchor.constraint(equalTo: document.topAnchor),
            list.leadingAnchor.constraint(equalTo: document.leadingAnchor),
            list.trailingAnchor.constraint(equalTo: document.trailingAnchor),
            list.bottomAnchor.constraint(equalTo: document.bottomAnchor, constant: -8),
            separator.topAnchor.constraint(equalTo: topAnchor),
            separator.bottomAnchor.constraint(equalTo: bottomAnchor),
            separator.trailingAnchor.constraint(equalTo: trailingAnchor),
            separator.widthAnchor.constraint(equalToConstant: 1),
        ])
        rebuild()
    }

    required init?(coder: NSCoder) { nil }

    func show(rows: [SessionRow]?) {
        let next = rows ?? []
        let nowAvailable = rows != nil
        guard next != self.rows || nowAvailable != available else { return }
        self.rows = next
        available = nowAvailable
        rebuild()
    }

    func select(_ chat: String?) {
        selectedChat = chat
        for case let view as SessionRowView in list.arrangedSubviews {
            view.selected = view.row.chatID == chat
        }
    }

    func controlTextDidChange(_ obj: Notification) {
        rebuild()
    }

    @objc private func newChat(_ sender: Any?) {
        onNew?()
    }

    private func rebuild() {
        list.arrangedSubviews.forEach { $0.removeFromSuperview() }
        guard available else {
            add(hint("Elenco non disponibile con questo motore."))
            return
        }
        let now = Date()
        let sections = sessionSections(rows, now: now, filter: search.stringValue)
        for (index, section) in sections.enumerated() {
            let header = NSStackView()
            header.orientation = .horizontal
            header.spacing = 6
            header.edgeInsets = NSEdgeInsets(top: index == 0 ? 6 : 14, left: 12, bottom: 4, right: 12)
            let mark = NSView()
            mark.wantsLayer = true
            mark.layer?.backgroundColor = EarendelPalette.accent.cgColor
            mark.translatesAutoresizingMaskIntoConstraints = false
            NSLayoutConstraint.activate([mark.widthAnchor.constraint(equalToConstant: 5), mark.heightAnchor.constraint(equalToConstant: 5)])
            header.addArrangedSubview(mark)
            header.addArrangedSubview(smallCaps(section.title, color: EarendelPalette.accent))
            add(header)
            if section.rows.isEmpty, section.title == "FISSATE" {
                add(hint(search.stringValue.isEmpty ? "Tieni premuto ⇧ e fai clic su una conversazione per fissarla." : "Nessuna conversazione fissata trovata."))
            }
            for row in section.rows {
                let view = SessionRowView(row: row, mode: mode, now: now)
                view.selected = row.chatID == selectedChat
                view.onClick = { [weak self] row, shift in
                    if shift { self?.onPin?(row.chatID) } else { self?.onOpen?(row.chatID) }
                }
                add(view)
            }
        }
        if rows.isEmpty {
            add(hint("Nessuna conversazione. Scrivi un messaggio per iniziare."))
        } else if sections.count == 1 && sections[0].rows.isEmpty {
            add(hint("Nessuna conversazione trovata."))
        }
    }

    private func add(_ view: NSView) {
        view.translatesAutoresizingMaskIntoConstraints = false
        list.addArrangedSubview(view)
        view.widthAnchor.constraint(equalTo: list.widthAnchor).isActive = true
    }

    private func hint(_ text: String) -> NSView {
        let label = NSTextField(wrappingLabelWithString: text)
        label.font = .systemFont(ofSize: 12)
        label.textColor = .tertiaryLabelColor
        let box = NSStackView(views: [label])
        box.edgeInsets = NSEdgeInsets(top: 2, left: 24, bottom: 4, right: 12)
        return box
    }
}

// MARK: - Right column (Advanced)

/// Files and Review with the terminal rail below (Hermes's Default layout, design §3.4–3.5),
/// closed until opened. Placeholders for now: they get their data from the journal endpoints
/// documented in docs/architecture.md ("Workspace panels").
final class RightColumnView: NSView {
    private let tabs = NSSegmentedControl(labels: ["File", "Revisione"], trackingMode: .selectOne, target: nil, action: nil)
    private let body = NSTextField(wrappingLabelWithString: "")

    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        wantsLayer = true
        tabs.selectedSegment = 0
        tabs.target = self
        tabs.action = #selector(switchTab(_:))
        tabs.segmentStyle = .automatic
        tabs.controlSize = .small
        body.font = .systemFont(ofSize: 13)
        body.textColor = .secondaryLabelColor
        body.alignment = .center
        let terminalTitle = smallCaps("TERMINALE")
        let terminalBody = NSTextField(wrappingLabelWithString: "Qui vedrai i comandi lanciati da Arc in questo lavoro, con il loro esito. Solo da guardare.")
        terminalBody.font = .systemFont(ofSize: 12)
        terminalBody.textColor = .tertiaryLabelColor
        let edge = NSBox()
        edge.boxType = .separator
        let middle = NSBox()
        middle.boxType = .separator
        [tabs, body, middle, terminalTitle, terminalBody, edge].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; addSubview($0) }
        NSLayoutConstraint.activate([
            edge.topAnchor.constraint(equalTo: topAnchor),
            edge.bottomAnchor.constraint(equalTo: bottomAnchor),
            edge.leadingAnchor.constraint(equalTo: leadingAnchor),
            edge.widthAnchor.constraint(equalToConstant: 1),
            tabs.topAnchor.constraint(equalTo: safeAreaLayoutGuide.topAnchor, constant: 10),
            tabs.centerXAnchor.constraint(equalTo: centerXAnchor),
            body.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 20),
            body.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -20),
            body.centerYAnchor.constraint(equalTo: tabs.bottomAnchor, constant: 120),
            middle.leadingAnchor.constraint(equalTo: leadingAnchor),
            middle.trailingAnchor.constraint(equalTo: trailingAnchor),
            // Hermes's terminal takes about a fifth of the column's height.
            NSLayoutConstraint(item: middle, attribute: .top, relatedBy: .equal, toItem: self, attribute: .bottom, multiplier: 0.78, constant: 0),
            terminalTitle.topAnchor.constraint(equalTo: middle.bottomAnchor, constant: 10),
            terminalTitle.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 14),
            terminalBody.topAnchor.constraint(equalTo: terminalTitle.bottomAnchor, constant: 6),
            terminalBody.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 14),
            terminalBody.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -14),
        ])
        switchTab(nil)
    }

    required init?(coder: NSCoder) { nil }

    @objc private func switchTab(_ sender: Any?) {
        body.stringValue = tabs.selectedSegment == 0
            ? "Qui vedrai i file del progetto di questa conversazione."
            : "Nessuna modifica nell’ultimo lavoro.\nQuando Arc cambia dei file, qui vedrai cosa è cambiato, riga per riga."
    }
}

/// The work window's columns: sessions | chat | right column, over the status bar (design §3.1).
/// The window has no visible title bar (WindowChrome): the sidebar and the right column run to the
/// top edge and keep their controls below the title bar; the chat page starts below it, so the
/// web content never sits under the traffic lights.
struct WorkspaceLayout {
    let chatAtEdge: NSLayoutConstraint
    let sidebarWidth: NSLayoutConstraint
    let rightWidth: NSLayoutConstraint
}

func layoutWorkspace(root: NSView, sidebar: NSView, chat: NSView, right: NSView, status: NSView) -> WorkspaceLayout {
    [sidebar, chat, right, status].forEach(root.addSubview)
    let layout = WorkspaceLayout(chatAtEdge: chat.trailingAnchor.constraint(equalTo: right.leadingAnchor),
                                 sidebarWidth: sidebar.widthAnchor.constraint(equalToConstant: 0),
                                 rightWidth: right.widthAnchor.constraint(equalToConstant: 0))
    NSLayoutConstraint.activate([
        sidebar.leadingAnchor.constraint(equalTo: root.leadingAnchor),
        sidebar.topAnchor.constraint(equalTo: root.topAnchor),
        sidebar.bottomAnchor.constraint(equalTo: status.topAnchor),
        layout.sidebarWidth,
        chat.leadingAnchor.constraint(equalTo: sidebar.trailingAnchor),
        chat.topAnchor.constraint(equalTo: root.safeAreaLayoutGuide.topAnchor),
        chat.bottomAnchor.constraint(equalTo: status.topAnchor),
        layout.chatAtEdge,
        right.topAnchor.constraint(equalTo: root.topAnchor),
        right.bottomAnchor.constraint(equalTo: status.topAnchor),
        right.trailingAnchor.constraint(equalTo: root.trailingAnchor),
        layout.rightWidth,
        status.leadingAnchor.constraint(equalTo: root.leadingAnchor),
        status.trailingAnchor.constraint(equalTo: root.trailingAnchor),
        status.bottomAnchor.constraint(equalTo: root.bottomAnchor),
    ])
    WindowChrome.addDragArea(to: root)
    return layout
}
