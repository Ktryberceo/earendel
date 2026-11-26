import Cocoa
import WebKit

/// The "Agenti" panel: Arc's running job and its subagents as a small tree that follows the host
/// (`GET /earendel/agents`), with a Stop per row (`POST /earendel/agents/{id}/stop`). The host
/// computes every state and every word; this only draws. Finished agents of this session stay
/// listed with their outcome. Opened from the sidebar and from the status stack while a job runs.

// MARK: - What the host says

/// One row of the tree: the job (`Arc`) or one of its subagents.
struct AgentRowModel: Equatable {
    let id: String
    let roleText: String
    let goal: String
    let modelText: String
    let status: String
    let statusText: String
    let elapsedMS: Int
    let lastStep: String
    let summary: String
    let stoppable: Bool
    /// The chat whose turn runs this job (the host's `chat_id`, on a job's own row only).
    var chatID: String? = nil

    init?(_ row: [String: Any]) {
        guard let id = row["id"] as? String, !id.isEmpty, let status = row["status"] as? String else { return nil }
        self.id = id
        self.status = status
        roleText = row["role_text"] as? String ?? ""
        goal = row["goal"] as? String ?? ""
        modelText = row["model_text"] as? String ?? row["model"] as? String ?? ""
        statusText = row["status_text"] as? String ?? ""
        elapsedMS = row["elapsed_ms"] as? Int ?? 0
        lastStep = (row["last_step"] as? [String: Any])?["text"] as? String ?? ""
        summary = row["summary"] as? String ?? ""
        stoppable = row["stoppable"] as? Bool ?? false
        chatID = (row["chat_id"] as? String).flatMap { $0.isEmpty ? nil : $0 }
    }
}

struct AgentTree: Equatable {
    let job: AgentRowModel
    let agents: [AgentRowModel]
}

struct AgentsState: Equatable {
    let active: Bool
    let trees: [AgentTree]
    let emptyText: String
    /// The caller's live chat answers without a job (`chat`): the turns the status bar counts as
    /// «Arc al lavoro», listed in «IN CORSO» so the two agree. Not drawn in the Agenti tree.
    var chat: [AgentRowModel] = []

    static let idle = AgentsState(active: false, trees: [], emptyText: L("Nessun agente al lavoro"))

    /// The host's reply; nil when it is not one (the Python rollback host has no such route).
    static func parse(_ value: [String: Any]?) -> AgentsState? {
        guard let value, let jobs = value["jobs"] as? [[String: Any]] else { return nil }
        let trees = jobs.compactMap { job -> AgentTree? in
            guard let row = AgentRowModel(job) else { return nil }
            let agents = (job["agents"] as? [[String: Any]] ?? []).compactMap(AgentRowModel.init)
            return AgentTree(job: row, agents: agents)
        }
        return AgentsState(active: value["active"] as? Bool ?? false, trees: trees,
                           emptyText: value["empty_text"] as? String ?? AgentsState.idle.emptyText,
                           chat: (value["chat"] as? [[String: Any]] ?? []).compactMap(AgentRowModel.init))
    }
}

/// The chat a job's own Ferma stops, when the host names it: the job's row (not a subagent's)
/// with a chat id the web Stop would send. final2: the native Ferma's `POST /earendel/agents/{id}/stop`
/// stopped nothing and logged nothing, while the chat's Stop goes through
/// `POST /api/tasks/chat/{id}/stop`, which the host logs («stop chat …: N running job(s) matched»).
func agentJobStopChat(_ id: String, trees: [AgentTree]) -> String? {
    guard let job = trees.first(where: { $0.job.id == id })?.job, let chat = job.chatID,
          (1...64).contains(chat.count), chat.allSatisfy({ ($0.isASCII && ($0.isLetter || $0.isNumber)) || $0 == "-" }) else { return nil }
    return chat
}

/// The chat a row's Ferma stops: a job's own row (as above) or a chat answer's row (`chat:` id),
/// which has no job and stops only through the chat Stop.
func agentStopChat(_ id: String, state: AgentsState?) -> String? {
    if let chat = agentJobStopChat(id, trees: state?.trees ?? []) { return chat }
    guard id.hasPrefix("chat:"), let row = (state?.chat ?? []).first(where: { $0.id == id }), let chat = row.chatID,
          (1...64).contains(chat.count), chat.allSatisfy({ ($0.isASCII && ($0.isLetter || $0.isNumber)) || $0 == "-" }) else { return nil }
    return chat
}

/// The web Stop's own request, run in the chat's page: the same `fetch` the page's Stop button
/// sends, so it carries the page's token, cookies and window header (the host stops a job only for
/// the request that matches its turn's). `done` gets the HTTP status, 0 when it did not run.
func runChatStop(in webView: WKWebView?, chat: String, done: @escaping (Int) -> Void) {
    guard let webView else { return done(0) }
    let script = """
    const reply = await window.fetch('/api/tasks/chat/' + encodeURIComponent(chat) + '/stop', {method: 'POST', headers: {
      'Authorization': 'Bearer ' + (localStorage.getItem('token') || ''), 'Content-Type': 'application/json'
    }, body: '{}'});
    return reply.status;
    """
    webView.callAsyncJavaScript(script, arguments: ["chat": chat], in: nil, in: .page) { result in
        let code: Int
        switch result {
        case .success(let value): code = (value as? NSNumber)?.intValue ?? 0
        case .failure: code = 0
        }
        NSLog("Earendel: Ferma sent the chat Stop for \(chat): HTTP \(code)")
        done(code)
    }
}

/// "8 s", "1 min 12 s", "1 h 03 min".
func agentElapsedText(_ ms: Int) -> String {
    let seconds = max(0, ms / 1000)
    if seconds < 60 { return "\(seconds) s" }
    if seconds < 3600 { return L("\(seconds / 60) min \(seconds % 60) s") }
    return String(format: "%d h %02d min", seconds / 3600, (seconds % 3600) / 60)
}

/// The mark beside a row: a shape for each state, so colour is never the only signal.
func agentStatusSymbol(_ status: String) -> String {
    switch status {
    case "queued": return "clock"
    case "working": return "circle.dotted.circle"
    case "done": return "checkmark.circle.fill"
    case "failed": return "exclamationmark.circle.fill"
    case "stopped": return "stop.circle.fill"
    default: return "circle"
    }
}

// MARK: - Colours

/// The logo's colours only (Palette.swift): Paper or Night as the ground, Ice's accent for marks.
enum AgentsPalette {
    static let ground = EarendelPalette.dynamic(light: 0xf2f5f7, dark: 0x081321)
    /// A row card: white on Paper, a lift of Night in the dark.
    static let card = EarendelPalette.dynamic(light: 0xffffff, dark: 0x0f2033)
    static let cardEdge = NSColor(name: nil) { $0.isDark ? NSColor(white: 1, alpha: 0.10) : NSColor(white: 0, alpha: 0.08) }
    /// Secondary text: AA (≥ 4.5:1) on both ground and card (AgentsPanelCheck.swift).
    static let quiet = EarendelPalette.dynamic(light: 0x4f5a63, dark: 0xb3c4cf)
    static let text = EarendelPalette.dynamic(light: 0x081321, dark: 0xf2f5f7)
    /// The line that joins a subagent to its job.
    static let branch = NSColor(name: nil) { appearance in
        appearance.isDark ? EarendelPalette.ice.withAlphaComponent(0.35) : EarendelPalette.rgb(0x1f5f7a).withAlphaComponent(0.35)
    }
}

// MARK: - Views

private final class AgentsFlippedView: NSView {
    override var isFlipped: Bool { true }
}

private func label(_ text: String, size: CGFloat, weight: NSFont.Weight = .regular, color: NSColor, lines: Int = 1) -> NSTextField {
    let field = lines == 1 ? NSTextField(labelWithString: text) : NSTextField(wrappingLabelWithString: text)
    field.font = .systemFont(ofSize: size, weight: weight)
    field.textColor = color
    field.maximumNumberOfLines = lines
    field.lineBreakMode = lines == 1 ? .byTruncatingTail : .byWordWrapping
    field.cell?.truncatesLastVisibleLine = true
    field.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
    field.translatesAutoresizingMaskIntoConstraints = false
    return field
}

/// One row: the state mark, who and how it is doing, the goal, model · time · last step, the
/// outcome, and Ferma while it can still be stopped. A subagent hangs from its job by a line.
final class AgentRowView: NSView {
    let model: AgentRowModel
    let child: Bool
    /// The last subagent of its job: the branch ends at its mark.
    var last = false { didSet { needsDisplay = true } }
    let stopButton: NSButton?
    var onStop: ((String) -> Void)?

    init(_ model: AgentRowModel, child: Bool) {
        self.model = model
        self.child = child
        stopButton = model.stoppable ? NSButton(title: L("Ferma"), target: nil, action: nil) : nil
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false

        let mark = NSImageView(image: NSImage(systemSymbolName: agentStatusSymbol(model.status), accessibilityDescription: nil) ?? NSImage())
        mark.symbolConfiguration = .init(pointSize: 15, weight: .medium)
        mark.contentTintColor = model.status == "working" || model.status == "queued" ? EarendelPalette.accent : AgentsPalette.quiet
        mark.translatesAutoresizingMaskIntoConstraints = false

        let head = label("\(model.roleText) · \(model.statusText)", size: 13, weight: .semibold, color: AgentsPalette.text)
        let goal = label(model.goal, size: 13, color: AgentsPalette.text, lines: 2)
        let meta = label([model.modelText, agentElapsedText(model.elapsedMS), model.lastStep].filter { !$0.isEmpty }.joined(separator: " · "),
                         size: 12, color: AgentsPalette.quiet)
        var lines: [NSView] = [head]
        if !model.goal.isEmpty { lines.append(goal) }
        lines.append(meta)
        if !model.summary.isEmpty { lines.append(label(model.summary, size: 12, color: AgentsPalette.quiet, lines: 2)) }
        let column = NSStackView(views: lines)
        column.orientation = .vertical
        column.alignment = .leading
        column.spacing = 3
        column.translatesAutoresizingMaskIntoConstraints = false
        [mark, column].forEach(addSubview)

        let inset: CGFloat = child ? 34 : 12
        var constraints = [
            mark.leadingAnchor.constraint(equalTo: leadingAnchor, constant: inset),
            mark.topAnchor.constraint(equalTo: topAnchor, constant: 11),
            mark.widthAnchor.constraint(equalToConstant: 18),
            mark.heightAnchor.constraint(equalToConstant: 18),
            column.leadingAnchor.constraint(equalTo: mark.trailingAnchor, constant: 10),
            column.topAnchor.constraint(equalTo: topAnchor, constant: 10),
            column.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -10),
        ]
        lines.forEach { constraints.append($0.widthAnchor.constraint(equalTo: column.widthAnchor)) }
        if let stop = stopButton {
            stop.bezelStyle = .rounded
            stop.controlSize = .small
            stop.target = self
            stop.action = #selector(stopPressed(_:))
            // A helper's Ferma names its goal: builder parts share one role (final28r B-006).
            stop.setAccessibilityLabel(child && !model.goal.isEmpty ? L("Ferma \(model.roleText): \(model.goal)") : L("Ferma \(model.roleText)"))
            stop.toolTip = child ? L("Ferma solo questo aiuto: Arc continua il suo lavoro") : L("Ferma tutto il lavoro di Arc")
            stop.translatesAutoresizingMaskIntoConstraints = false
            stop.setContentHuggingPriority(.required, for: .horizontal)
            stop.setContentCompressionResistancePriority(.required, for: .horizontal)
            addSubview(stop)
            constraints += [
                stop.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -12),
                stop.topAnchor.constraint(equalTo: topAnchor, constant: 9),
                column.trailingAnchor.constraint(equalTo: stop.leadingAnchor, constant: -10),
            ]
        } else {
            constraints.append(column.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -12))
        }
        NSLayoutConstraint.activate(constraints)

        setAccessibilityElement(true)
        setAccessibilityRole(.group)
        setAccessibilityLabel([model.roleText, model.statusText, model.goal, model.summary].filter { !$0.isEmpty }.joined(separator: ", "))
    }

    required init?(coder: NSCoder) { nil }

    override func draw(_ dirtyRect: NSRect) {
        guard child else {
            let card = NSBezierPath(roundedRect: bounds.insetBy(dx: 0.5, dy: 0.5), xRadius: 10, yRadius: 10)
            AgentsPalette.card.setFill()
            card.fill()
            AgentsPalette.cardEdge.setStroke()
            card.stroke()
            return
        }
        // The branch: down from the job, then across to this row's mark.
        AgentsPalette.branch.setFill()
        let x: CGFloat = 20, mid = isFlipped ? 20 : bounds.height - 20
        let reach = last ? (isFlipped ? NSRect(x: x, y: 0, width: 1.5, height: mid) : NSRect(x: x, y: mid, width: 1.5, height: bounds.height - mid))
            : NSRect(x: x, y: 0, width: 1.5, height: bounds.height)
        reach.fill()
        NSRect(x: x, y: mid - 0.75, width: 10, height: 1.5).fill()
    }

    @objc private func stopPressed(_ sender: Any?) {
        stopButton?.isEnabled = false
        onStop?(model.id)
    }
}

/// The panel's content: a title, the state line, and the trees newest first.
final class AgentsView: NSView {
    var onStop: ((String) -> Void)?
    private(set) var state = AgentsState.idle
    private(set) var rowViews: [AgentRowView] = []
    let title = label(L("Agenti"), size: 20, weight: .semibold, color: AgentsPalette.text)
    let subtitle = label("", size: 13, color: AgentsPalette.quiet, lines: 2)
    let emptyLabel = label("", size: 15, weight: .medium, color: AgentsPalette.text)
    private let emptyHint = label(L("Quando Arc affida una parte del lavoro a un aiuto, lo vedi qui e puoi fermarlo."),
                                  size: 13, color: AgentsPalette.quiet, lines: 3)
    private let empty = NSStackView()
    private let list = NSStackView()
    private let scroll = NSScrollView()

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        let icon = NSImageView(image: NSImage(systemSymbolName: "point.3.connected.trianglepath.dotted", accessibilityDescription: nil) ?? NSImage())
        icon.symbolConfiguration = .init(pointSize: 30, weight: .light)
        icon.contentTintColor = EarendelPalette.accent
        emptyHint.alignment = .center
        empty.setViews([icon, emptyLabel, emptyHint], in: .center)
        empty.orientation = .vertical
        empty.alignment = .centerX
        empty.spacing = 10
        list.orientation = .vertical
        list.alignment = .leading
        list.spacing = 6
        list.translatesAutoresizingMaskIntoConstraints = false
        let document = AgentsFlippedView()
        document.translatesAutoresizingMaskIntoConstraints = false
        document.addSubview(list)
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.documentView = document
        [title, subtitle, scroll, empty].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; addSubview($0) }
        NSLayoutConstraint.activate([
            title.topAnchor.constraint(equalTo: safeAreaLayoutGuide.topAnchor, constant: 8),
            title.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 20),
            title.trailingAnchor.constraint(lessThanOrEqualTo: trailingAnchor, constant: -20),
            subtitle.topAnchor.constraint(equalTo: title.bottomAnchor, constant: 2),
            subtitle.leadingAnchor.constraint(equalTo: title.leadingAnchor),
            subtitle.trailingAnchor.constraint(lessThanOrEqualTo: trailingAnchor, constant: -20),
            scroll.topAnchor.constraint(equalTo: subtitle.bottomAnchor, constant: 14),
            scroll.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 12),
            scroll.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -12),
            scroll.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -12),
            document.leadingAnchor.constraint(equalTo: scroll.contentView.leadingAnchor),
            document.trailingAnchor.constraint(equalTo: scroll.contentView.trailingAnchor),
            document.topAnchor.constraint(equalTo: scroll.contentView.topAnchor),
            list.topAnchor.constraint(equalTo: document.topAnchor),
            list.leadingAnchor.constraint(equalTo: document.leadingAnchor),
            list.trailingAnchor.constraint(equalTo: document.trailingAnchor),
            list.bottomAnchor.constraint(equalTo: document.bottomAnchor),
            empty.centerXAnchor.constraint(equalTo: centerXAnchor),
            empty.centerYAnchor.constraint(equalTo: centerYAnchor, constant: 20),
            empty.widthAnchor.constraint(lessThanOrEqualTo: widthAnchor, constant: -64),
            emptyHint.widthAnchor.constraint(lessThanOrEqualToConstant: 300),
        ])
        show(.idle)
    }

    required init?(coder: NSCoder) { nil }

    override var wantsUpdateLayer: Bool { true }

    override func updateLayer() {
        effectiveAppearance.performAsCurrentDrawingAppearance { layer?.backgroundColor = AgentsPalette.ground.cgColor }
    }

    /// Draws `next`; nil means the host did not answer with the agents (shown as unavailable).
    func show(_ next: AgentsState?) {
        let next = next ?? AgentsState(active: false, trees: [], emptyText: L("Stato degli agenti non disponibile"))
        state = next
        emptyLabel.stringValue = next.emptyText
        empty.isHidden = !next.trees.isEmpty
        scroll.isHidden = next.trees.isEmpty
        subtitle.stringValue = next.trees.isEmpty ? "" : next.active
            ? L("Arc e i suoi aiuti, in tempo reale.")
            : L("\(next.emptyText). Qui sotto: gli agenti di questa sessione e com’è andata.")
        subtitle.isHidden = subtitle.stringValue.isEmpty
        list.arrangedSubviews.forEach { $0.removeFromSuperview() }
        rowViews = []
        for tree in next.trees {
            let group = NSStackView()
            group.orientation = .vertical
            group.alignment = .leading
            group.spacing = 0
            let rows = [AgentRowView(tree.job, child: false)] + tree.agents.map { AgentRowView($0, child: true) }
            for row in rows {
                row.onStop = { [weak self] id in self?.onStop?(id) }
                group.addArrangedSubview(row)
                row.widthAnchor.constraint(equalTo: group.widthAnchor).isActive = true
            }
            rows.last?.last = rows.count > 1
            rowViews += rows
            list.addArrangedSubview(group)
            group.widthAnchor.constraint(equalTo: list.widthAnchor).isActive = true
        }
        setAccessibilityLabel(next.trees.isEmpty ? next.emptyText : L("Agenti"))
    }
}

// MARK: - The window

/// The panel window; polls the host once a second while it is open.
final class AgentsPanel: NSObject, NSWindowDelegate {
    let panel = WindowChrome.panel(NSRect(x: 0, y: 0, width: 460, height: 560), style: [.titled, .closable, .resizable])
    let view = AgentsView(frame: .zero)
    private let client = WorkspaceClient()
    private var timer: Timer?
    private var polling = false
    /// The trees of the last answer (what Ferma looks a job's chat up in).
    var trees: [AgentTree] = []
    /// Sends the chat Stop for a job's own row (the window wires it to the chat's page).
    var stopChat: ((String, @escaping (Int) -> Void) -> Void)?

    override init() {
        super.init()
        panel.title = L("Agenti")
        panel.isReleasedWhenClosed = false
        panel.minSize = NSSize(width: 380, height: 320)
        panel.backgroundColor = AgentsPalette.ground
        panel.contentView = view
        panel.delegate = self
        view.onStop = { [weak self] id in self?.stop(id) }
        WindowChrome.place(panel)
    }

    func show(token: String) {
        client.token = token
        panel.makeKeyAndOrderFront(nil)
        if timer == nil {
            timer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in self?.refresh() }
        }
        refresh()
    }

    func windowWillClose(_ notification: Notification) {
        timer?.invalidate()
        timer = nil
    }

    private func refresh() {
        guard !polling, !client.token.isEmpty else { return }
        polling = true
        client.request("GET", "/earendel/agents") { [weak self] code, value in
            guard let self else { return }
            self.polling = false
            let state = code == 200 ? AgentsState.parse(value) : nil
            self.trees = state?.trees ?? []
            self.view.show(state)
        }
    }

    /// Ferma asks first (confirmStop), then the host stops it.
    func stop(_ id: String) {
        confirmStop(panel) { [weak self] in self?.sendStop(id) }
    }

    /// The host's stop; checks replace it.
    lazy var sendStop: (String) -> Void = { [weak self] id in
        guard let self else { return }
        // A job's own row: the chat's Stop, as the page sends it; a subagent's: the panel's route.
        if let chat = agentJobStopChat(id, trees: self.trees), let stopChat = self.stopChat {
            return stopChat(chat) { [weak self] code in
                if code == 200 { self?.refresh() } else { self?.stopByAgents(id) }
            }
        }
        self.stopByAgents(id)
    }

    private func stopByAgents(_ id: String) {
        guard let path = id.addingPercentEncoding(withAllowedCharacters: .alphanumerics.union(CharacterSet(charactersIn: "-"))) else { return }
        client.request("POST", "/earendel/agents/\(path)/stop") { [weak self] _, _ in self?.refresh() }
    }
}
