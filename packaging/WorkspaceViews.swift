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
    /// The same with a JSON body (`POST`).
    func send(_ method: String, _ path: String, body: [String: Any], completion: @escaping (Int, [String: Any]?) -> Void) {
        guard let url = URL(string: path, relativeTo: hostURL), let data = try? JSONSerialization.data(withJSONObject: body) else { return completion(0, nil) }
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.httpBody = data
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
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
    /// The chat's project was clicked: its menu (Annulla questo lavoro…), shown at that view.
    var onProject: ((NSView) -> Void)?
    var onDownloads: (() -> Void)?
    /// true pauses, false resumes.
    var onPauseDownloads: ((Bool) -> Void)?
    /// False once the host answers 404 to pause (Ollama, no engine): the button stays hidden.
    var pauseAvailable = true { didSet { renderDownloads() } }
    /// The person chose this chat's model: a cloud name, or nil for the Mac (design
    /// docs/design/cloud-models.md: per chat, local unless chosen).
    var onChooseCloud: ((String?) -> Void)?
    /// Where data goes: "Sul Mac", the chat's cloud model with today's spending, or, while a request
    /// is out, "Dati in uscita dal Mac". Hidden while the cloud is off and nothing leaves.
    let cloudChip = NSButton(title: "", target: nil, action: nil)
    private(set) var cloud: CloudState?
    private var cloudChat: String?
    let downloadsChip = NSButton(title: "", target: nil, action: nil)
    let downloadsPause = NSButton(title: "", target: nil, action: nil)
    private(set) var downloads: DownloadsStatus?
    private let dot = DotView(size: 8)
    private let line = NSTextField(labelWithString: "")
    private let folder = NSImageView()
    private let project = NSTextField(labelWithString: "")
    /// Over the folder and the project's name, like the health button over the dot and the line.
    private let projectButton = NSButton(title: "", target: nil, action: nil)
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
        projectButton.isBordered = false
        projectButton.target = self
        projectButton.action = #selector(projectMenu(_:))
        projectButton.translatesAutoresizingMaskIntoConstraints = false
        projectButton.toolTip = "Progetto della chat: annulla l’ultimo lavoro di Arc"
        projectButton.setAccessibilityLabel("Progetto della chat: annulla l’ultimo lavoro di Arc")
        let separator = NSBox()
        separator.boxType = .separator
        separator.translatesAutoresizingMaskIntoConstraints = false
        downloadsChip.isBordered = false
        downloadsChip.image = NSImage(systemSymbolName: "arrow.down.circle", accessibilityDescription: nil)
        downloadsChip.imagePosition = .imageLeading
        downloadsChip.symbolConfiguration = .init(pointSize: 11, weight: .regular)
        downloadsChip.contentTintColor = EarendelPalette.accent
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
        cloudChip.isBordered = false
        cloudChip.imagePosition = .imageLeading
        cloudChip.symbolConfiguration = .init(pointSize: 11, weight: .regular)
        cloudChip.font = .monospacedDigitSystemFont(ofSize: 12, weight: .regular)
        cloudChip.lineBreakMode = .byTruncatingTail
        cloudChip.target = self
        cloudChip.action = #selector(showCloudMenu(_:))
        cloudChip.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        cloudChip.isHidden = true
        let trailing = NSStackView(views: [cloudChip, downloadsChip, downloadsPause, right])
        trailing.orientation = .horizontal
        trailing.spacing = 8
        trailing.setCustomSpacing(14, after: downloadsPause)
        trailing.detachesHiddenViews = true
        trailing.translatesAutoresizingMaskIntoConstraints = false
        [separator, dot, line, health, folder, project, projectButton, trailing].forEach(addSubview)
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
            projectButton.leadingAnchor.constraint(equalTo: folder.leadingAnchor, constant: -4),
            projectButton.trailingAnchor.constraint(equalTo: project.trailingAnchor, constant: 4),
            projectButton.topAnchor.constraint(equalTo: topAnchor),
            projectButton.bottomAnchor.constraint(equalTo: bottomAnchor),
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
        cloud = CloudState(status?["cloud"])
        cloudChat = chat
        renderCloud()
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
        dot.color = ["ready": .systemGreen, "loading": EarendelPalette.accent, "down": .systemRed][tone] ?? .tertiaryLabelColor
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
        downloadsChip.contentTintColor = failed ? .systemOrange : downloads.paused ? .secondaryLabelColor : EarendelPalette.accent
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

    private func renderCloud() {
        guard let text = cloudChipText(cloud, chat: cloudChat) else {
            cloudChip.isHidden = true
            return
        }
        cloudChip.isHidden = false
        cloudChip.title = text
        cloudChip.toolTip = cloudChipHelp(cloud, chat: cloudChat)
        cloudChip.setAccessibilityLabel(text + ". " + cloudChipHelp(cloud, chat: cloudChat))
        let leaving = (cloud?.active ?? 0) > 0
        let chosen = cloud?.choice(for: cloudChat) != nil
        cloudChip.image = NSImage(systemSymbolName: leaving ? "arrow.up.forward.circle.fill" : chosen ? "cloud" : "desktopcomputer", accessibilityDescription: nil)
        cloudChip.contentTintColor = leaving ? .systemOrange : chosen ? EarendelPalette.accent : .secondaryLabelColor
    }

    @objc private func showCloudMenu(_ sender: NSButton) {
        guard let cloud, cloud.choosable else { return }
        let menu = NSMenu()
        let current = cloud.choice(for: cloudChat)?.name
        for item in cloudMenuItems(cloud) {
            let entry = NSMenuItem(title: item.title, action: #selector(chooseCloud(_:)), keyEquivalent: "")
            entry.target = self
            entry.representedObject = item.name
            entry.state = item.name == current ? .on : .off
            menu.addItem(entry)
        }
        menu.popUp(positioning: nil, at: NSPoint(x: 0, y: sender.bounds.height + 4), in: sender)
    }

    @objc private func chooseCloud(_ sender: NSMenuItem) {
        onChooseCloud?(sender.representedObject as? String)
    }

    @objc private func pauseDownloads(_ sender: Any?) {
        guard let downloads else { return }
        onPauseDownloads?(!downloads.canResume)
    }

    private func showProject(_ name: String?) {
        project.stringValue = name ?? ""
        folder.isHidden = name == nil
        project.isHidden = name == nil
        projectButton.isHidden = name == nil
    }

    @objc private func projectMenu(_ sender: NSButton) {
        onProject?(sender)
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
    private var hovered = false { didSet { needsDisplay = true } }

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
            dot.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 22),
            dot.centerYAnchor.constraint(equalTo: title.centerYAnchor),
            title.leadingAnchor.constraint(equalTo: dot.trailingAnchor, constant: 10),
            title.topAnchor.constraint(equalTo: topAnchor, constant: 8),
            age.leadingAnchor.constraint(greaterThanOrEqualTo: title.trailingAnchor, constant: 8),
            age.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -20),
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
                label.trailingAnchor.constraint(lessThanOrEqualTo: trailingAnchor, constant: -20),
                label.topAnchor.constraint(equalTo: title.bottomAnchor, constant: 1),
                label.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -8),
            ]
        } else {
            constraints.append(title.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -8))
        }
        NSLayoutConstraint.activate(constraints)
        toolTip = [row.title, row.stateText].filter { !$0.isEmpty }.joined(separator: "\n")
        setAccessibilityElement(true)
        setAccessibilityRole(.button)
        setAccessibilityLabel([row.title, row.stateText].filter { !$0.isEmpty }.joined(separator: ", "))
    }

    required init?(coder: NSCoder) { nil }

    /// The fill's rectangle: the same 8 pt inset and radius as the sidebar's action row.
    var fillRect: NSRect { bounds.insetBy(dx: 8, dy: 1) }

    override func draw(_ dirtyRect: NSRect) {
        guard selected || hovered else { return }
        (selected ? SidebarPalette.selection : SidebarPalette.hover).setFill()
        NSBezierPath(roundedRect: fillRect, xRadius: 8, yRadius: 8).fill()
    }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        trackingAreas.forEach(removeTrackingArea)
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeInActiveApp, .inVisibleRect], owner: self))
    }

    override func mouseEntered(with event: NSEvent) { hovered = true }
    override func mouseExited(with event: NSEvent) { hovered = false }

    override func mouseDown(with event: NSEvent) {
        onClick?(row, event.modifierFlags.contains(.shift))
    }

    override func accessibilityPerformPress() -> Bool {
        onClick?(row, false)
        return true
    }
}

/// The hairline after a sidebar section label.
final class SectionRule: NSView {
    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        heightAnchor.constraint(equalToConstant: 1).isActive = true
        setContentHuggingPriority(.defaultLow, for: .horizontal)
        setAccessibilityElement(false)
    }

    required init?(coder: NSCoder) { nil }

    override func draw(_ dirtyRect: NSRect) {
        SidebarPalette.rule.setFill()
        bounds.fill()
    }
}

/// Conversations with the host's state dot, pinned first, then by recency (design §3.2).
final class SessionsSidebarView: NSView {
    var onOpen: ((String) -> Void)?
    var onPin: ((String) -> Void)?
    var onNew: (() -> Void)?
    var onAgents: (() -> Void)?
    var onArtifacts: (() -> Void)?
    var onCapabilities: (() -> Void)?
    var onRoutines: (() -> Void)?
    var onMemory: (() -> Void)?
    var onTerminal: (() -> Void)?
    var onSettings: (() -> Void)?
    var onConnectors: (() -> Void)?
    var mode: ViewMode = .simple { didSet { if mode != oldValue { rebuild() } } }
    private(set) var rows: [SessionRow] = []
    private var available = true
    private var selectedChat: String?
    private let list = NSStackView()
    let newRow = SidebarActionRow(symbol: "square.and.pencil", title: "Nuova sessione", keys: ["⌘", "N"], prominent: true)
    /// Arc's job and its subagents (AgentsPanel.swift).
    let agentsRow = SidebarActionRow(symbol: "point.3.connected.trianglepath.dotted", title: "Agenti", keys: [])
    let artifactsRow = SidebarActionRow(symbol: "square.stack.3d.up", title: "Artefatti", keys: [])
    let capabilitiesRow = SidebarActionRow(symbol: "square.grid.2x2", title: "Capacità", keys: [])
    let routinesRow = SidebarActionRow(symbol: "clock.arrow.circlepath", title: "Routine", keys: [])
    /// The personal profile Arc keeps (MemoryPage.swift).
    let memoryRow = SidebarActionRow(symbol: "brain.head.profile", title: "Memoria", keys: [])
    /// The commands Arc runs and its background work (TerminalPage.swift).
    let terminalRow = SidebarActionRow(symbol: "terminal", title: "Terminale", keys: [])
    /// At the bottom: the person's avatar and Impostazioni (SettingsWindow.swift).
    let settingsRow = SidebarActionRow(symbol: "gearshape", title: "Impostazioni", keys: ["⌘", ","])
    var avatars = AvatarPrefs() { didSet { showAvatars() } }
    private var avatarObserver: NSObjectProtocol?
    /// The services Arc reads from (ConnectorsPage.swift).
    let connectorsRow = SidebarActionRow(symbol: "link", title: "Connettori", keys: [])
    let search = SidebarSearchField(placeholder: "Cerca…")

    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        let background = NSVisualEffectView()
        background.material = .sidebar
        background.blendingMode = .behindWindow
        background.translatesAutoresizingMaskIntoConstraints = false
        addSubview(background)

        newRow.target = self
        newRow.action = #selector(newChat(_:))
        agentsRow.target = self
        agentsRow.action = #selector(showAgents(_:))
        artifactsRow.target = self
        artifactsRow.action = #selector(showArtifacts(_:))
        capabilitiesRow.target = self
        capabilitiesRow.action = #selector(openCapabilities(_:))
        routinesRow.target = self
        routinesRow.action = #selector(openRoutines(_:))
        memoryRow.target = self
        memoryRow.action = #selector(openMemory(_:))
        terminalRow.target = self
        terminalRow.action = #selector(openTerminal(_:))
        settingsRow.target = self
        settingsRow.action = #selector(openSettings(_:))
        connectorsRow.target = self
        connectorsRow.action = #selector(openConnectors(_:))
        search.onChange = { [weak self] _ in self?.rebuild() }
        list.orientation = .vertical
        list.alignment = .leading
        list.spacing = 0
        list.distribution = .fill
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
        // The action rows in one column, 2 pt apart: the primary action first, then the places. A new
        // place is one more arranged view here.
        let actions = NSStackView(views: [newRow, agentsRow, artifactsRow, capabilitiesRow, routinesRow, memoryRow, terminalRow, connectorsRow])
        actions.orientation = .vertical
        actions.alignment = .width
        actions.distribution = .fill
        actions.spacing = 2
        actions.setHuggingPriority(.defaultHigh - 1, for: .vertical)
        let footerRule = NSBox()
        footerRule.boxType = .separator
        [actions, search, scroll, footerRule, settingsRow, separator].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; addSubview($0) }
        NSLayoutConstraint.activate([
            background.topAnchor.constraint(equalTo: topAnchor),
            background.bottomAnchor.constraint(equalTo: bottomAnchor),
            background.leadingAnchor.constraint(equalTo: leadingAnchor),
            background.trailingAnchor.constraint(equalTo: trailingAnchor),
            actions.topAnchor.constraint(equalTo: safeAreaLayoutGuide.topAnchor, constant: 8),
            actions.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 8),
            actions.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -8),
            search.topAnchor.constraint(equalTo: actions.bottomAnchor, constant: 8),
            search.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 8),
            search.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -8),
            scroll.topAnchor.constraint(equalTo: search.bottomAnchor, constant: 8),
            scroll.leadingAnchor.constraint(equalTo: leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: trailingAnchor),
            scroll.bottomAnchor.constraint(equalTo: footerRule.topAnchor),
            footerRule.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 8),
            footerRule.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -8),
            settingsRow.topAnchor.constraint(equalTo: footerRule.bottomAnchor, constant: 6),
            settingsRow.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 8),
            settingsRow.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -8),
            settingsRow.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -8),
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
        showAvatars()
        avatarObserver = NotificationCenter.default.addObserver(forName: AvatarPrefs.changed, object: nil, queue: .main) { [weak self] _ in
            self?.showAvatars()
        }
        rebuild()
    }

    required init?(coder: NSCoder) { nil }

    deinit {
        if let avatarObserver { NotificationCenter.default.removeObserver(avatarObserver) }
    }

    /// Arc's avatar on Agenti (its job and helpers), the person's on Impostazioni. Only the image
    /// changes: the row keeps its 20 pt icon box and symbol configuration (SidebarCheck), which an
    /// avatar, not a template image, ignores.
    func showAvatars() {
        for (row, image) in [(agentsRow, AvatarArt.arc(avatars.arc, side: 20)), (settingsRow, AvatarArt.person(avatars, side: 20))] {
            image.isTemplate = false
            row.icon.image = image
        }
        agentsRow.icon.setAccessibilityLabel("Avatar di Arc")
        settingsRow.icon.setAccessibilityLabel("Il tuo avatar")
        let name = avatars.name
        settingsRow.toolTip = name.isEmpty ? "Impostazioni (⌘,)" : "\(name) · Impostazioni (⌘,)"
    }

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

    @objc private func newChat(_ sender: Any?) {
        onNew?()
    }

    @objc private func showAgents(_ sender: Any?) {
        onAgents?()
    }

    @objc private func showArtifacts(_ sender: Any?) {
        onArtifacts?()
    }

    @objc private func openCapabilities(_ sender: Any?) {
        onCapabilities?()
    }

    @objc private func openRoutines(_ sender: Any?) {
        onRoutines?()
    }

    @objc private func openMemory(_ sender: Any?) {
        onMemory?()
    }

    @objc private func openTerminal(_ sender: Any?) {
        onTerminal?()
    }

    @objc private func openSettings(_ sender: Any?) {
        onSettings?()
    }

    @objc private func openConnectors(_ sender: Any?) {
        onConnectors?()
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
            header.edgeInsets = NSEdgeInsets(top: index == 0 ? 10 : 18, left: 18, bottom: 6, right: 18)
            let ring = ParticleRing()
            header.addArrangedSubview(ring)
            let label = smallCaps(section.title, color: EarendelPalette.accent)
            label.setContentHuggingPriority(.required, for: .horizontal)
            header.addArrangedSubview(label)
            // A faint rule runs from the label to the edge.
            header.distribution = .fill
            header.alignment = .centerY
            header.setHuggingPriority(.defaultHigh - 1, for: .vertical)
            header.setCustomSpacing(8, after: label)
            let rule = SectionRule()
            header.addArrangedSubview(rule)
            rule.centerYAnchor.constraint(equalTo: label.centerYAnchor).isActive = true
            ring.centerYAnchor.constraint(equalTo: label.centerYAnchor).isActive = true
            add(header)
            if section.rows.isEmpty, section.title == "FISSATE" {
                add(hint(search.stringValue.isEmpty ? "Tieni premuto ⇧ e fai clic su una sessione per fissarla." : "Nessuna sessione fissata trovata."))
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
            add(hint("Nessuna sessione. Scrivi un messaggio per iniziare."))
        } else if sections.count == 1 && sections[0].rows.isEmpty {
            add(hint("Nessuna sessione trovata."))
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
        box.edgeInsets = NSEdgeInsets(top: 2, left: 33, bottom: 6, right: 18)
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
            ? "Qui vedrai i file del progetto di questa sessione."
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
    /// sidebar.left in the title bar, beside the traffic lights (alignToggle places it).
    let toggle: SidebarToggleButton
    let toggleLeading: NSLayoutConstraint
    static let sidebarWidth: CGFloat = 260

    /// Puts the toggle 8 pt after the zoom button, once the window holds the root view.
    func alignToggle(in window: NSWindow) {
        guard let zoom = window.standardWindowButton(.zoomButton), let root = toggle.superview else { return }
        toggleLeading.constant = zoom.convert(zoom.bounds, to: root).maxX + 8
    }

    /// Shows or hides the sessions column; the chat takes the freed width. Animated (0.22 s)
    /// unless asked not to, for example with reduced motion.
    func showSidebar(_ shown: Bool, _ sidebar: NSView, animated: Bool) {
        toggle.shown = shown
        let width = shown ? Self.sidebarWidth : 0
        guard animated, sidebar.window != nil, sidebarWidth.constant != width else {
            sidebarWidth.constant = width
            sidebar.isHidden = !shown
            return
        }
        sidebar.isHidden = false
        NSAnimationContext.runAnimationGroup({ context in
            context.duration = 0.22
            context.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
            context.allowsImplicitAnimation = true
            sidebarWidth.animator().constant = width
            sidebar.superview?.superview?.layoutSubtreeIfNeeded()
        }, completionHandler: {
            if self.sidebarWidth.constant == 0 { sidebar.isHidden = true }
        })
    }
}

/// The chat page's colour across the title bar, above the chat column.
final class ChatTitleStrip: NSView {
    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        setAccessibilityElement(false)
    }

    required init?(coder: NSCoder) { nil }

    override func draw(_ dirtyRect: NSRect) {
        EarendelPalette.page.setFill()
        bounds.fill()
    }
}

func layoutWorkspace(root: NSView, sidebar: NSView, chat: NSView, right: NSView, status: NSView) -> WorkspaceLayout {
    // The column keeps its 260 pt inside a clipping strip whose width animates: it slides out to
    // the left instead of squeezing its rows.
    let clip = NSView()
    clip.translatesAutoresizingMaskIntoConstraints = false
    clip.wantsLayer = true
    clip.layer?.masksToBounds = true
    clip.addSubview(sidebar)
    [clip, chat, right, status].forEach(root.addSubview)
    let toggle = SidebarToggleButton()
    let layout = WorkspaceLayout(chatAtEdge: chat.trailingAnchor.constraint(equalTo: right.leadingAnchor),
                                 sidebarWidth: clip.widthAnchor.constraint(equalToConstant: 0),
                                 rightWidth: right.widthAnchor.constraint(equalToConstant: 0),
                                 toggle: toggle, toggleLeading: toggle.leadingAnchor.constraint(equalTo: root.leadingAnchor, constant: 78))
    NSLayoutConstraint.activate([
        clip.leadingAnchor.constraint(equalTo: root.leadingAnchor),
        clip.topAnchor.constraint(equalTo: root.topAnchor),
        clip.bottomAnchor.constraint(equalTo: status.topAnchor),
        layout.sidebarWidth,
        sidebar.trailingAnchor.constraint(equalTo: clip.trailingAnchor),
        sidebar.topAnchor.constraint(equalTo: clip.topAnchor),
        sidebar.bottomAnchor.constraint(equalTo: clip.bottomAnchor),
        sidebar.widthAnchor.constraint(equalToConstant: WorkspaceLayout.sidebarWidth),
        chat.leadingAnchor.constraint(equalTo: clip.trailingAnchor),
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
    // Under the title bar the chat's own colour continues, so the top of the window shows no band
    // of window background (live test on final5); the drag strip lies above it.
    let strip = ChatTitleStrip()
    root.addSubview(strip)
    NSLayoutConstraint.activate([
        strip.topAnchor.constraint(equalTo: root.topAnchor),
        strip.bottomAnchor.constraint(equalTo: root.safeAreaLayoutGuide.topAnchor),
        strip.leadingAnchor.constraint(equalTo: chat.leadingAnchor),
        strip.trailingAnchor.constraint(equalTo: chat.trailingAnchor),
    ])
    WindowChrome.addDragArea(to: root)
    // Above the drag strip, so a click on it reaches the button; the bar's height, 28 pt wide.
    root.addSubview(toggle)
    NSLayoutConstraint.activate([
        layout.toggleLeading,
        toggle.topAnchor.constraint(equalTo: root.topAnchor),
        toggle.bottomAnchor.constraint(equalTo: root.safeAreaLayoutGuide.topAnchor),
        toggle.widthAnchor.constraint(equalToConstant: 28),
    ])
    return layout
}
