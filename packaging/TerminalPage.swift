import Cocoa

/// Attività di Arc: what Arc did in every session, as a readable history grouped by project, with
/// the work in progress on top and Ferma; the same view, embedded and narrowed to one project, is the
/// project panel's «Comandi di Arc» tab. Each job: its request, state, date, duration, helpers, and
/// its steps in plain words ("Ha eseguito i test: 22 passati"); the raw command and its output open
/// only on request. Sources, both existing: the jobs' journals in the account's folder (WorkspaceLocal.swift), read
/// every second while the page shows, and `GET /earendel/agents` for the running job and its
/// helpers, stopped through `POST /earendel/agents/{id}/stop` as in the Agenti panel. A running
/// command has no output yet: the journal writes it when the command ends.
struct TerminalState: Equatable {
    var background: [AgentRowModel]
    var jobs: [TerminalJob]
    /// Nil until the host answered; the page then says it could not ask.
    var agentsKnown: Bool
}

/// The running rows of the Agenti tree: the job and each helper still queued or working, then the
/// chat answers in progress (the turns the status bar counts).
func terminalBackground(_ agents: AgentsState?) -> [AgentRowModel] {
    (agents?.trees ?? []).flatMap { [$0.job] + $0.agents }.filter { $0.status == "working" || $0.status == "queued" } + (agents?.chat ?? [])
}

/// A chat answer's row (the host's `chat:` id): it belongs to no job, so no project narrows it away.
func terminalChatRow(_ row: AgentRowModel) -> Bool { row.id.hasPrefix("chat:") }

/// The panel's «IN CORSO»: chat answers, the rows of this project's jobs, and the job running in the
/// open chat (the host names its chat). Live on de314b63 a job's first minutes showed «Arc non sta
/// lavorando.»: the session had no project yet for the panel, so its running job was filtered away.
func panelBackground(_ background: [AgentRowModel], trees: [AgentTree], jobIDs: Set<String>, openChat: String?) -> [AgentRowModel] {
    background.filter { row in
        terminalChatRow(row) || trees.contains { tree in
            (jobIDs.contains(tree.job.id) || (openChat != nil && tree.job.chatID == openChat)) && ([tree.job] + tree.agents).contains(row)
        }
    }
}

/// What a running job does now, as the host says it on the job's row in plain words («Thinking…»,
/// «Running npm test…»; the card shows the time); the journal has nothing between the request and the
/// first tool call. Nil when the job is not running.
func runningNow(_ job: TerminalJob, trees: [AgentTree]) -> String? {
    guard let row = trees.first(where: { $0.job.id == job.jobID })?.job,
          row.status == "working" || row.status == "queued", !row.lastStep.isEmpty else { return nil }
    return row.lastStep
}

/// The side panel's Background activity is the open chat's only (founder, 2026-11-30): its running
/// rows (its job's own row and its chat answers; the job's helpers count in the job's steps), and
/// its finished jobs, newest first. No chat: nothing. The «+» menu's «N in corso» is `running.count`.
struct ChatActivity: Equatable {
    var running: [AgentRowModel] = []
    var finished: [TerminalJob] = []
    var failed: Int { finished.filter { activityState($0, working: [], now: .distantFuture) == .failed }.count }
}

func chatActivity(background: [AgentRowModel], trees: [AgentTree], jobs: [TerminalJob], chat: String?, now: Date) -> ChatActivity {
    // No chat open yet: a request just sent from a new chat, whose row names no chat until the host
    // makes one (live 2026-11-30: «Running 0 · Open a chat…» at second 1).
    guard let chat else { return ChatActivity(running: background.filter { terminalChatRow($0) && $0.chatID == nil }, finished: []) }
    let running = background.filter { row in
        row.chatID == chat && (terminalChatRow(row) || trees.contains { $0.job == row })
    }
    let working = Set(trees.filter { $0.job.status == "working" || $0.job.status == "queued" }.map(\.job.id))
    let finished = jobs.filter { $0.chatID == chat && activityState($0, working: working, now: now) != .running }
        .sorted { ($0.started ?? $0.lastSeen ?? .distantPast) > ($1.started ?? $1.lastSeen ?? .distantPast) }
    return ChatActivity(running: running, finished: finished)
}

/// «37 passi, 4 in corso, 5 non riusciti»: a running job's steps folded in one line (zero parts left out).
func stepsSummary(_ steps: [ActivityStep], helpersRunning: Int) -> String {
    let count = steps.reduce(0) { $0 + $1.times }
    let running = steps.filter { $0.ok == nil && $0.command?.running == true }.count + helpersRunning
    let failed = steps.filter { $0.ok == false }.count
    var parts = [count == 1 ? L("1 passo") : L("\(count) passi")]
    if running > 0 { parts.append(L("\(running) in corso")) }
    if failed > 0 { parts.append(failed == 1 ? L("1 non riuscito") : L("\(failed) non riusciti")) }
    return parts.joined(separator: ", ")
}

/// A running job's card under its title: its steps folded in one line once there is one, then what
/// happens now in the host's plain words («Running npm test…»), «Thinking…» before it has said anything
/// (founder, 2026-11-30: «0 steps» under a job whose model was thinking read as nothing happening).
func runningLines(_ steps: [ActivityStep], helpersRunning: Int, now: String?) -> (steps: String?, now: String) {
    let none = steps.isEmpty && helpersRunning == 0
    let said = now?.trimmingCharacters(in: .whitespaces) ?? ""
    return (none ? nil : stepsSummary(steps, helpersRunning: helpersRunning), said.isEmpty ? L("Sto pensando…") : said)
}

/// The chat the «■ Stop» on Arc's tab stops: the open chat when Arc works in it (a job or a chat
/// answer), else the one chat Arc works in; nil when nothing runs or the choice is not one chat.
/// Build d3769b0d (2026-11-25): that Stop only interrupted a shell, so on Arc's tab it was disabled
/// and the founder pressed it about a hundred times while a job ran, with nothing sent.
func arcStopChat(_ agents: AgentsState?, openChat: String?) -> String? {
    let jobs = (agents?.trees ?? []).map(\.job).filter { $0.stoppable && ($0.status == "working" || $0.status == "queued") }
    let chats = (jobs + (agents?.chat ?? [])).compactMap(\.chatID).filter(validStopChat)
    if let openChat, chats.contains(openChat) { return openChat }
    let distinct = Array(Set(chats))
    return distinct.count == 1 ? distinct[0] : nil
}

/// A chat id the page's Stop may put in its path.
func validStopChat(_ chat: String) -> Bool {
    (1...64).contains(chat.count) && chat.allSatisfy { ($0.isASCII && ($0.isLetter || $0.isNumber)) || $0 == "-" }
}

/// The Ferma of a running command: its job's row when the host lists it, else the only running job.
func terminalStopID(for command: TerminalCommand, jobs: [AgentTree]) -> String? {
    guard command.running else { return nil }
    if let tree = jobs.first(where: { $0.job.id == command.jobID }), tree.job.stoppable { return tree.job.id }
    let running = jobs.filter { $0.job.stoppable && ($0.job.status == "working" || $0.job.status == "queued") }
    return running.count == 1 ? running[0].job.id : nil
}

/// "12 s", "1 min 04 s": how long a command ran, or has been running.
func terminalDuration(_ command: TerminalCommand, now: Date) -> String {
    guard let started = command.started else { return "" }
    let end = command.running ? now : (command.ended ?? started)
    return agentElapsedText(Int(max(0, end.timeIntervalSince(started)) * 1000))
}

final class TerminalPageView: NSView {
    let heading = NSTextField(labelWithString: L("Attività di Arc"))
    let summary = NSTextField(wrappingLabelWithString: L("Cosa ha fatto Arc in tutte le sessioni, per progetto, con il lavoro in corso in alto."))
    let close = NSButton(title: L("Torna alla conversazione"), target: nil, action: nil)
    var onClose: (() -> Void)?
    var onStop: ((String) -> Void)?
    var output: (URL) -> String = { JournalReader.output($0) }
    /// Opens a session's chat (a job's «Apri la chat»).
    var onOpenChat: ((String) -> Void)?
    /// The sidebar's sessions: which chat a project belongs to.
    var sessions: [SessionRow] = [] { didSet { if sessions != oldValue { redraw() } } }
    /// The projects' readable names by folder, as Nuova routine shows them (final27: the folder's code).
    var projectNames: [String: String] = [:] { didSet { if projectNames != oldValue { redraw() } } }
    /// Only this project's work (the panel's tab sets it; the page's filter too).
    var projectFilter: String? { didSet { if projectFilter != oldValue { redraw() } } }
    var stateFilter: ActivityState? { didSet { if stateFilter != oldValue { redraw() } } }
    let statePopup = NSPopUpButton()
    let projectPopup = NSPopUpButton()
    private lazy var filters: NSStackView = {
        let label = NSTextField(labelWithString: L("Mostra"))
        label.font = .systemFont(ofSize: 12)
        label.textColor = CapabilitiesPalette.quiet
        for popup in [statePopup, projectPopup] {
            popup.controlSize = .small
            popup.font = .systemFont(ofSize: 12)
            popup.target = self
            popup.action = #selector(filterChosen(_:))
        }
        statePopup.setAccessibilityLabel(L("Filtra per stato"))
        projectPopup.setAccessibilityLabel(L("Filtra per progetto"))
        return NSStackView(views: [label, statePopup, projectPopup])
    }()
    private var now = Date()
    private let list = NSStackView()
    private(set) var shown: TerminalState?
    private(set) var opened: Set<String> = []
    private(set) var stopButtons: [String: NSButton] = [:]
    private var trees: [AgentTree] = []
    /// Chats whose Stop was sent while they still run: their rows say «Fermo in corso», without Ferma.
    var stoppingChats: Set<String> = [] { didSet { if stoppingChats != oldValue { redraw() } } }
    private var scrollTop: NSLayoutConstraint?
    private var listInset: NSLayoutConstraint?
    private var listWidth: NSLayoutConstraint?
    private weak var header: NSView?

    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        wantsLayer = true
        heading.font = .systemFont(ofSize: 24, weight: .semibold)
        // In a narrow chat column the title truncates rather than widen the window.
        heading.lineBreakMode = .byTruncatingTail
        heading.setContentCompressionResistancePriority(.wish, for: .horizontal)
        heading.textColor = CapabilitiesPalette.text
        summary.font = .systemFont(ofSize: 13)
        summary.textColor = CapabilitiesPalette.quiet
        close.bezelStyle = .rounded
        close.image = NSImage(systemSymbolName: "arrow.uturn.backward", accessibilityDescription: nil)
        close.imagePosition = .imageLeading
        close.contentTintColor = EarendelPalette.accent
        close.keyEquivalent = "\u{1b}"
        close.target = self
        close.action = #selector(goBack(_:))
        list.orientation = .vertical
        list.alignment = .leading
        list.spacing = 6
        list.translatesAutoresizingMaskIntoConstraints = false
        let document = TerminalFlipped()
        document.translatesAutoresizingMaskIntoConstraints = false
        document.addSubview(list)
        let scroll = NSScrollView()
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.documentView = document
        let top = NSStackView(views: [heading, NSView(), close])
        [top, summary, scroll].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; addSubview($0) }
        let width = list.widthAnchor.constraint(equalToConstant: 760)
        width.priority = .wish
        let scrollTop = scroll.topAnchor.constraint(equalTo: summary.bottomAnchor, constant: 12)
        let listInset = list.leadingAnchor.constraint(greaterThanOrEqualTo: document.leadingAnchor, constant: 32)
        (self.scrollTop, self.listInset, listWidth, header) = (scrollTop, listInset, width, top)
        NSLayoutConstraint.activate([
            top.topAnchor.constraint(equalTo: topAnchor, constant: 24),
            top.leadingAnchor.constraint(equalTo: list.leadingAnchor),
            top.trailingAnchor.constraint(equalTo: list.trailingAnchor),
            summary.topAnchor.constraint(equalTo: top.bottomAnchor, constant: 6),
            summary.leadingAnchor.constraint(equalTo: list.leadingAnchor),
            summary.trailingAnchor.constraint(equalTo: list.trailingAnchor),
            scrollTop,
            scroll.leadingAnchor.constraint(equalTo: leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: trailingAnchor),
            scroll.bottomAnchor.constraint(equalTo: bottomAnchor),
            document.leadingAnchor.constraint(equalTo: scroll.contentView.leadingAnchor),
            document.trailingAnchor.constraint(equalTo: scroll.contentView.trailingAnchor),
            document.topAnchor.constraint(equalTo: scroll.contentView.topAnchor),
            list.topAnchor.constraint(equalTo: document.topAnchor, constant: 8),
            list.bottomAnchor.constraint(equalTo: document.bottomAnchor, constant: -32),
            list.centerXAnchor.constraint(equalTo: document.centerXAnchor),
            listInset,
            width,
        ])
        showMessage(L("Caricamento…"))
    }

    required init?(coder: NSCoder) { nil }

    /// As the project panel's Arc tab: no title, no way back (it is not over the chat), the list
    /// from edge to edge.
    private(set) var embedded = false

    func embed() {
        guard !embedded, let header else { return }
        embedded = true
        // Hidden views keep their constraints: the title row would still ask for its width.
        header.isHidden = true
        summary.isHidden = true
        scrollTop?.isActive = false
        header.removeFromSuperview()
        summary.removeFromSuperview()
        if let scroll = list.enclosingScrollView { scroll.topAnchor.constraint(equalTo: topAnchor, constant: 2).isActive = true }
        listInset?.constant = 12
        listWidth?.constant = 4_000
        close.keyEquivalent = ""
        needsDisplay = true
    }

    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() {
        effectiveAppearance.performAsCurrentDrawingAppearance {
            layer?.backgroundColor = embedded ? NSColor.clear.cgColor : CapabilitiesPalette.page.cgColor
        }
    }

    @objc private func goBack(_ sender: Any?) { onClose?() }

    func showMessage(_ text: String) {
        shown = nil
        clear()
        add(quiet(text))
    }

    /// Redraws only when something changed, except while something runs (durations tick).
    func show(_ state: TerminalState, trees: [AgentTree], now: Date = Date()) {
        let working = Set(trees.filter { $0.job.status == "working" || $0.job.status == "queued" }.map(\.job.id))
        let running = state.jobs.contains { activityState($0, working: working, now: now) == .running }
        guard state != shown || running || trees != self.trees else { return }
        shown = state
        self.trees = trees
        self.now = now
        render()
    }

    private func redraw() {
        guard shown != nil else { return }
        render()
    }

    var transcriptDetail = "" { didSet { if oldValue != transcriptDetail { redraw() } } }
    /// The side panel's Background activity: only this chat's jobs, running on top (`compact`).
    var chatFilter: String? { didSet { if chatFilter != oldValue { opened = opened.filter { !$0.hasPrefix("steps:") && $0 != "finished" }; redraw() } } }
    private(set) var compact = false
    /// What the compact page shows now, for the «+» menu's count.
    private(set) var chatShown = ChatActivity()

    /// The side panel's Background activity: embedded, then drawn as the open chat's cards.
    func compactInPanel() {
        embed()
        compact = true
        redraw()
    }
    /// The chat the window shows: in the panel its running job is listed before it has a project.
    var openChat: String? { didSet { if openChat != oldValue { redraw() } } }
    private var pendingFocus: (chat: String, job: String?)?

    func focus(chat: String, job: String?) {
        // The panel's page keeps its scope (the chat's project): clearing it would empty its list.
        if !compact {
            stateFilter = nil
            projectFilter = nil
        }
        pendingFocus = (chat, job)
        revealFocusedJob()
    }

    private func revealFocusedJob() {
        guard let focus = pendingFocus, let state = shown else { return }
        let match = state.jobs.filter { $0.chatID == focus.chat && (focus.job == nil || $0.jobID == focus.job) }
            .sorted(by: newestFirst).first
        let live = trees.first { $0.job.chatID == focus.chat && (focus.job == nil || $0.job.id == focus.job) }
        let keys = [match.map { "job:" + $0.jobID }, live.map { "agent:" + $0.job.id }].compactMap { $0 }
        guard let card = list.arrangedSubviews.compactMap({ $0 as? TerminalCard }).first(where: { keys.contains($0.key) }) else { return }
        list.layoutSubtreeIfNeeded()
        card.scrollToVisible(card.bounds)
        pendingFocus = nil
    }

    private func render() {
        defer { revealFocusedJob() }
        guard let state = shown else { return }
        clear()
        let working = Set(trees.filter { $0.job.status == "working" || $0.job.status == "queued" }.map(\.job.id))
        if compact { return renderChat(state, working: working) }
        // In the panel a session without a project has no work of Arc's yet.
        let scoped = embedded && projectFilter == nil ? [] : state.jobs
        var jobs = scoped.filter { projectFilter == nil || $0.project == projectFilter }
        if !embedded {
            fillFilters(projects: orderedProjects(state.jobs))
            if filters.superview == nil { add(filters) }
        }
        if let stateFilter { jobs = jobs.filter { activityState($0, working: working, now: now) == stateFilter } }
        // The work in progress, on top, with Ferma (in the panel: this project's only).
        let ids = Set(jobs.map(\.jobID))
        let background = embedded ? panelBackground(state.background, trees: trees, jobIDs: ids, openChat: openChat) : state.background
        if !transcriptDetail.isEmpty { add(outputView(transcriptDetail)) }
        if stateFilter == nil || stateFilter == .running {
            add(sectionTitle(L("IN CORSO")))
            if !state.agentsKnown {
                add(quiet(L("Il modulo locale non risponde: lavori in corso non disponibili.")))
            } else if background.isEmpty {
                add(quiet(L("Arc non sta lavorando.")))
            }
            for row in background {
                let halting = row.chatID.map(stoppingChats.contains) ?? false
                add(card(title: row.roleText.isEmpty ? "Arc" : row.roleText, detail: [row.goal, row.lastStep].filter { !$0.isEmpty }.joined(separator: " · "),
                         state: [halting ? L("Fermo in corso") : row.statusText, agentElapsedText(row.elapsedMS)].filter { !$0.isEmpty }.joined(separator: " · "),
                         stop: row.stoppable && !halting ? row.id : nil, key: "agent:" + row.id))
            }
        }
        if jobs.isEmpty {
            add(sectionTitle(embedded ? L("LAVORI DI QUESTA SESSIONE") : L("CRONOLOGIA")))
            add(quiet(embedded && projectFilter == nil ? L("Questa sessione non ha ancora un progetto: i lavori di Arc compaiono qui.")
                      : stateFilter != nil || projectFilter != nil ? L("Nessun lavoro con questi filtri.") : L("Arc non ha ancora lavorato a un progetto.")))
            return
        }
        if embedded {
            add(sectionTitle(L("LAVORI DI QUESTA SESSIONE")))
            for job in jobs.sorted(by: newestFirst) { add(jobCard(job, state: activityState(job, working: working, now: now))) }
            return
        }
        for project in orderedProjects(jobs) {
            let name = (projectNames[project] ?? project).uppercased()
            let title = sessionTitle(project).map { name + " · " + $0 } ?? name
            add(sectionTitle(title))
            for job in jobs.filter({ $0.project == project }).sorted(by: newestFirst) {
                add(jobCard(job, state: activityState(job, working: working, now: now)))
            }
        }
    }

    /// The open chat's page: «In corso N», a card per running job (title, time, ■), its steps folded
    /// in one line that opens them; then «Finiti N · K non riusciti», which opens the finished jobs.
    private func renderChat(_ state: TerminalState, working: Set<String>) {
        let activity = chatActivity(background: state.background, trees: trees, jobs: state.jobs, chat: chatFilter, now: now)
        chatShown = activity
        if !transcriptDetail.isEmpty { add(outputView(transcriptDetail)) }
        let heading = NSTextField(labelWithString: L("In corso \(activity.running.count)"))
        heading.font = .systemFont(ofSize: 13, weight: .semibold)
        heading.textColor = CapabilitiesPalette.text
        heading.setAccessibilityRole(.staticText)
        add(heading)
        if chatFilter == nil {
            if activity.running.isEmpty { add(quiet(L("Apri una chat: qui compaiono i suoi lavori."))) }
            for row in activity.running { add(runningCard(row, jobs: state.jobs)) }
            return
        }
        if !state.agentsKnown {
            add(quiet(L("Il modulo locale non risponde: lavori in corso non disponibili.")))
        } else if activity.running.isEmpty {
            add(quiet(L("Arc non sta lavorando in questa chat.")))
        }
        for row in activity.running { add(runningCard(row, jobs: state.jobs)) }
        guard !activity.finished.isEmpty else { return }
        let failed = activity.failed
        let line = L("Finiti \(activity.finished.count)") + (failed > 0 ? " · " + (failed == 1 ? L("1 non riuscito") : L("\(failed) non riusciti")) : "")
        add(disclosure(line, key: "finished", size: 12.5))
        if opened.contains("finished") {
            for job in activity.finished { add(jobCard(job, state: activityState(job, working: working, now: now))) }
        }
    }

    /// A line with a chevron that opens or closes what is under it (kept across the redraws).
    private func disclosure(_ text: String, key: String, size: CGFloat) -> NSView {
        let open = opened.contains(key)
        let button = NSButton(title: text, target: nil, action: nil)
        button.isBordered = false
        button.image = NSImage(systemSymbolName: open ? "chevron.down" : "chevron.right", accessibilityDescription: nil)
        button.symbolConfiguration = .init(pointSize: 9, weight: .semibold)
        button.imagePosition = .imageLeading
        button.alignment = .left
        button.font = .systemFont(ofSize: size)
        button.contentTintColor = CapabilitiesPalette.quiet
        button.setAccessibilityLabel(text)
        button.setAccessibilityExpanded(open)
        button.lineBreakMode = .byTruncatingTail
        button.setContentCompressionResistancePriority(.init(1), for: .horizontal)
        let holder = TerminalCard()
        holder.onClick = { [weak self] in self?.toggle(key) }
        button.target = holder
        button.action = #selector(TerminalCard.clickPressed(_:))
        objc_setAssociatedObject(button, &Self.holderKey, holder, .OBJC_ASSOCIATION_RETAIN)
        return button
    }

    /// A running job of the open chat: its title, the time on the right and a square Stop; its steps
    /// in one folded line.
    private func runningCard(_ row: AgentRowModel, jobs: [TerminalJob]) -> NSView {
        let card = TerminalCard()
        card.key = "agent:" + row.id
        let job = jobs.first { $0.jobID == row.id }
        let request = job.flatMap { $0.request.split(separator: "\n").first.map { String($0).trimmingCharacters(in: .whitespaces) } } ?? ""
        let text = !request.isEmpty ? request : !row.goal.isEmpty ? row.goal : row.roleText.isEmpty ? "Arc" : row.roleText
        let title = NSTextField(labelWithString: text)
        title.font = .systemFont(ofSize: 13, weight: .semibold)
        title.textColor = CapabilitiesPalette.text
        title.lineBreakMode = .byTruncatingTail
        title.toolTip = job?.request ?? row.goal
        title.setContentCompressionResistancePriority(.init(1), for: .horizontal)
        let halting = row.chatID.map(stoppingChats.contains) ?? false
        let time = NSTextField(labelWithString: halting ? L("Fermo in corso") : agentElapsedText(row.elapsedMS))
        time.font = .monospacedDigitSystemFont(ofSize: 12, weight: .regular)
        time.textColor = CapabilitiesPalette.quiet
        time.setContentHuggingPriority(.required, for: .horizontal)
        time.setContentCompressionResistancePriority(.required, for: .horizontal)
        var top: [NSView] = [title, time]
        if row.stoppable && !halting {
            let stop = NSButton(image: NSImage(systemSymbolName: "stop.fill", accessibilityDescription: nil) ?? NSImage(), target: card,
                                action: #selector(TerminalCard.stopPressed(_:)))
            stop.bezelStyle = .smallSquare
            stop.symbolConfiguration = .init(pointSize: 9, weight: .regular)
            stop.contentTintColor = CapabilitiesPalette.text
            stop.toolTip = L("Ferma questo lavoro")
            stop.setAccessibilityLabel(L("Ferma ") + text)
            stop.widthAnchor.constraint(equalToConstant: 24).isActive = true
            card.onStop = { [weak self, weak stop] in
                stop?.isEnabled = false
                self?.onStop?(row.id)
            }
            stopButtons[card.key] = stop
            top.append(stop)
        }
        let head = NSStackView(views: top)
        head.spacing = 8
        head.alignment = .centerY
        var views: [NSView] = [head]
        let tree = trees.first { $0.job.id == row.id }
        let helpers = (tree?.agents ?? []).filter { $0.status == "working" || $0.status == "queued" }.count
        if let job {
            let steps = activitySteps(job, output: output)
            let key = "steps:" + row.id
            let lines = runningLines(steps, helpersRunning: helpers, now: runningNow(job, trees: trees))
            if let folded = lines.steps { views.append(disclosure(folded, key: key, size: 12)) }
            if lines.steps != nil && opened.contains(key) {
                for step in steps { views += stepViews(step) }
                for agent in tree?.agents ?? [] {
                    let line = AgentRowView(agent, child: true)
                    line.onStop = { [weak self] id in self?.onStop?(id) }
                    views.append(line)
                }
            }
            views += stepViews(ActivityStep(text: lines.now, ok: nil, command: nil))
        } else if !row.lastStep.isEmpty {
            views.append(quiet(row.lastStep, size: 12))
        }
        let column = NSStackView(views: views)
        column.orientation = .vertical
        column.alignment = .leading
        column.spacing = 4
        column.translatesAutoresizingMaskIntoConstraints = false
        card.addSubview(column)
        NSLayoutConstraint.activate([
            column.topAnchor.constraint(equalTo: card.topAnchor, constant: 9),
            column.bottomAnchor.constraint(equalTo: card.bottomAnchor, constant: -9),
            column.leadingAnchor.constraint(equalTo: card.leadingAnchor, constant: 12),
            column.trailingAnchor.constraint(equalTo: card.trailingAnchor, constant: -10),
            head.widthAnchor.constraint(equalTo: column.widthAnchor),
        ])
        card.setAccessibilityElement(true)
        card.setAccessibilityRole(.group)
        card.setAccessibilityLabel([text, time.stringValue].joined(separator: ", "))
        return card
    }

    private func newestFirst(_ a: TerminalJob, _ b: TerminalJob) -> Bool {
        (a.started ?? a.lastSeen ?? .distantPast) > (b.started ?? b.lastSeen ?? .distantPast)
    }

    /// Projects by their newest job.
    private func orderedProjects(_ jobs: [TerminalJob]) -> [String] {
        var names: [String] = []
        for job in jobs.sorted(by: newestFirst) where !names.contains(job.project) { names.append(job.project) }
        return names
    }

    /// The newest session working on `project`, the one a click opens.
    private func session(_ project: String) -> SessionRow? {
        sessions.filter { $0.project == project }.max { $0.updatedAt < $1.updatedAt }
    }

    private func sessionTitle(_ project: String) -> String? { session(project)?.title }

    /// The menus change only when their items do: the page redraws every second while a job runs,
    /// and rebuilding them then lost a choice made in an open menu (B-074/B-075).
    private func fillFilters(projects: [String]) {
        if statePopup.numberOfItems == 0 {
            statePopup.addItem(withTitle: L("Tutti gli stati"))
            ActivityState.allCases.forEach { statePopup.addItem(withTitle: $0.filterTitle) }
        }
        let state = stateFilter.flatMap { ActivityState.allCases.firstIndex(of: $0) }.map { $0 + 1 } ?? 0
        if statePopup.indexOfSelectedItem != state { statePopup.selectItem(at: state) }
        let titles = [L("Tutti i progetti")] + projects.map { projectNames[$0] ?? $0 }
        let ids = projectPopup.itemArray.dropFirst().map { $0.representedObject as? String }
        if projectPopup.itemTitles != titles || ids != projects.map(Optional.some) {
            projectPopup.removeAllItems()
            projectPopup.addItem(withTitle: titles[0])
            for (project, title) in zip(projects, titles.dropFirst()) {
                projectPopup.addItem(withTitle: title)
                projectPopup.lastItem?.representedObject = project
            }
        }
        let project = projectFilter.flatMap { projects.firstIndex(of: $0) }.map { $0 + 1 } ?? 0
        if projectPopup.indexOfSelectedItem != project { projectPopup.selectItem(at: project) }
    }

    @objc private func filterChosen(_ sender: NSPopUpButton) {
        if sender === statePopup {
            stateFilter = sender.indexOfSelectedItem > 0 ? ActivityState.allCases[sender.indexOfSelectedItem - 1] : nil
        } else {
            projectFilter = sender.indexOfSelectedItem > 0 ? sender.selectedItem?.representedObject as? String : nil
        }
    }

    private static let when: DateFormatter = {
        let format = DateFormatter()
        format.locale = L10n.locale
        format.dateFormat = "d MMM, HH:mm"
        return format
    }()

    /// One job: state icon, request, «Apri la chat»; state, date, duration, helpers; its steps.
    private func jobCard(_ job: TerminalJob, state: ActivityState) -> NSView {
        let card = TerminalCard()
        card.key = "job:" + job.jobID
        let icon = NSImageView(image: NSImage(systemSymbolName: state.symbol, accessibilityDescription: state.title) ?? NSImage())
        icon.symbolConfiguration = .init(pointSize: 13, weight: .semibold)
        icon.contentTintColor = [.running: EarendelPalette.accent, .done: NSColor.systemGreen, .stopped: CapabilitiesPalette.quiet, .failed: NSColor.systemRed,
                                 .undone: CapabilitiesPalette.quiet][state]
        let request = job.request.split(separator: "\n").first.map { String($0).trimmingCharacters(in: .whitespaces) } ?? ""
        let title = NSTextField(labelWithString: request.isEmpty ? L("Lavoro senza richiesta") : request)
        title.font = .systemFont(ofSize: 13, weight: .semibold)
        title.textColor = CapabilitiesPalette.text
        title.lineBreakMode = .byTruncatingTail
        title.toolTip = job.request
        title.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        var top: [NSView] = [icon, title]
        // The job's own session (its journal names it), else the project's newest.
        if !embedded, let chatID = job.chatID ?? session(job.project)?.chatID {
            let open = NSButton(title: L("Apri la chat"), target: card, action: #selector(TerminalCard.openPressed(_:)))
            open.bezelStyle = .rounded
            open.controlSize = .small
            open.setAccessibilityLabel(L("Apri la chat ") + (sessions.first { $0.chatID == chatID }?.title ?? job.project))
            card.onOpen = { [weak self] in self?.onOpenChat?(chatID) }
            top.append(open)
        }
        let row = NSStackView(views: top)
        row.spacing = 8
        row.alignment = .centerY
        var meta = [state.title]
        if let started = job.started { meta.append(Self.when.string(from: started)) }
        let duration = activityDuration(job, state: state, now: now)
        if !duration.isEmpty { meta.append(duration) }
        if job.helpers > 0 { meta.append(job.helpers == 1 ? L("1 sotto-agente") : L("\(job.helpers) sotto-agenti")) }
        var views: [NSView] = [row, quiet(meta.joined(separator: " · "), size: 12)]
        let steps = activitySteps(job, output: output)
        let shownSteps = embedded ? steps.suffix(8) : steps[...]
        if steps.count > shownSteps.count {
            let earlier = steps.count - shownSteps.count
            views.append(quiet(earlier == 1 ? L("1 passo prima di questi") : L("\(earlier) passi prima di questi"), size: 11))
        }
        for step in shownSteps { views += stepViews(step) }
        if state == .running, let now = runningNow(job, trees: trees) {
            views += stepViews(ActivityStep(text: now, ok: nil, command: nil))
        }
        if !embedded, let tree = trees.first(where: { $0.job.id == job.jobID }) {
            for agent in tree.agents {
                let row = AgentRowView(agent, child: true)
                row.onStop = { [weak self] id in self?.onStop?(id) }
                views.append(row)
            }
        }
        let column = NSStackView(views: views)
        column.orientation = .vertical
        column.alignment = .leading
        column.spacing = 3
        column.setCustomSpacing(6, after: views[1])
        column.translatesAutoresizingMaskIntoConstraints = false
        card.addSubview(column)
        NSLayoutConstraint.activate([
            column.topAnchor.constraint(equalTo: card.topAnchor, constant: 10),
            column.bottomAnchor.constraint(equalTo: card.bottomAnchor, constant: -10),
            column.leadingAnchor.constraint(equalTo: card.leadingAnchor, constant: 12),
            column.trailingAnchor.constraint(equalTo: card.trailingAnchor, constant: -12),
            row.widthAnchor.constraint(equalTo: column.widthAnchor),
        ])
        card.setAccessibilityElement(true)
        card.setAccessibilityRole(.group)
        card.setAccessibilityLabel([request, meta.joined(separator: ", ")].joined(separator: ". "))
        return card
    }

    /// A step: its mark and words, «comando» to see the raw command and its output, Ferma while
    /// it runs.
    private func stepViews(_ step: ActivityStep) -> [NSView] {
        let mark = NSImageView(image: NSImage(systemSymbolName: step.ok == true ? "checkmark" : step.ok == false ? "xmark" : "circle.fill",
                                              accessibilityDescription: nil) ?? NSImage())
        mark.symbolConfiguration = .init(pointSize: step.ok == nil ? 5 : 10, weight: .semibold)
        mark.contentTintColor = step.ok == true ? .systemGreen : step.ok == false ? .systemRed : CapabilitiesPalette.quiet
        mark.widthAnchor.constraint(equalToConstant: 14).isActive = true
        let words = NSTextField(labelWithString: step.times > 1 ? step.text + L(" (\(step.times) volte)") : step.text)
        words.font = .systemFont(ofSize: 12)
        words.textColor = CapabilitiesPalette.text
        words.lineBreakMode = .byTruncatingTail
        words.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        var row: [NSView] = [mark, words]
        var below: [NSView] = []
        if let command = step.command {
            let key = command.jobID + "/" + command.callID
            let raw = NSButton(title: opened.contains(key) ? L("nascondi comando") : L("comando"), target: nil, action: nil)
            raw.isBordered = false
            raw.font = .systemFont(ofSize: 11)
            raw.contentTintColor = EarendelPalette.accent
            raw.setAccessibilityLabel(L("Mostra il comando di: ") + step.text)
            let holder = TerminalCard()
            holder.onClick = { [weak self] in self?.toggle(key) }
            raw.target = holder
            raw.action = #selector(TerminalCard.clickPressed(_:))
            objc_setAssociatedObject(raw, &Self.holderKey, holder, .OBJC_ASSOCIATION_RETAIN)
            row.append(raw)
            if let stop = terminalStopID(for: command, jobs: trees) {
                let button = NSButton(title: L("Ferma"), target: holder, action: #selector(TerminalCard.stopPressed(_:)))
                button.bezelStyle = .rounded
                button.controlSize = .small
                button.setAccessibilityLabel(L("Ferma ") + step.text)
                button.toolTip = L("Ferma il lavoro di Arc che esegue questo comando")
                holder.onStop = { [weak self, weak button] in
                    button?.isEnabled = false
                    self?.onStop?(stop)
                }
                stopButtons[key] = button
                row.append(button)
            }
            if opened.contains(key) {
                // The saved output starts with its own "$ command" line.
                below.append(outputView(command.stream.map(output) ?? "$ " + command.line))
            }
        }
        let line = NSStackView(views: row)
        line.spacing = 6
        line.alignment = .centerY
        return [line] + below
    }

    private static var holderKey = 0

    /// Opens or closes a step's raw command and output.
    func toggle(_ key: String) {
        if opened.contains(key) { opened.remove(key) } else { opened.insert(key) }
        redraw()
    }

    /// Everything but the filter bar, which stays in place so an open menu is not taken away.
    private func clear() {
        stopButtons = [:]
        list.arrangedSubviews.filter { $0 !== filters }.forEach { $0.removeFromSuperview() }
    }

    private func add(_ view: NSView) {
        view.translatesAutoresizingMaskIntoConstraints = false
        list.addArrangedSubview(view)
        view.widthAnchor.constraint(equalTo: list.widthAnchor).isActive = true
    }

    private func sectionTitle(_ text: String) -> NSView {
        let label = NSTextField(labelWithString: "")
        label.attributedStringValue = NSAttributedString(string: text, attributes: [
            .font: NSFont.systemFont(ofSize: 11, weight: .semibold), .kern: 1.2, .foregroundColor: EarendelPalette.accent,
        ])
        let box = NSView()
        label.translatesAutoresizingMaskIntoConstraints = false
        box.addSubview(label)
        NSLayoutConstraint.activate([
            label.leadingAnchor.constraint(equalTo: box.leadingAnchor),
            label.topAnchor.constraint(equalTo: box.topAnchor, constant: 14),
            label.bottomAnchor.constraint(equalTo: box.bottomAnchor, constant: -2),
        ])
        return box
    }

    private func quiet(_ text: String, size: CGFloat = 13, weight: NSFont.Weight = .regular) -> NSTextField {
        let label = NSTextField(wrappingLabelWithString: text)
        label.font = .systemFont(ofSize: size, weight: weight)
        label.textColor = CapabilitiesPalette.quiet
        return label
    }

    private func card(title: String, detail: String, state: String, mono: Bool = false, stop: String?, key: String, toggles: Bool = false) -> NSView {
        let card = TerminalCard()
        card.key = key
        card.onClick = toggles ? { [weak self] in self?.toggle(key) } : nil
        let titleLabel = NSTextField(labelWithString: title)
        titleLabel.font = mono ? .monospacedSystemFont(ofSize: 12, weight: .medium) : .systemFont(ofSize: 13, weight: .semibold)
        titleLabel.textColor = CapabilitiesPalette.text
        titleLabel.lineBreakMode = .byTruncatingMiddle
        titleLabel.toolTip = title
        titleLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        let stateLabel = NSTextField(labelWithString: state)
        stateLabel.font = .systemFont(ofSize: 12)
        stateLabel.textColor = CapabilitiesPalette.quiet
        stateLabel.setContentHuggingPriority(.required, for: .horizontal)
        var views: [NSView] = [titleLabel, stateLabel]
        if let stop {
            let button = NSButton(title: L("Ferma"), target: card, action: #selector(TerminalCard.stopPressed(_:)))
            button.bezelStyle = .rounded
            button.controlSize = .small
            button.setAccessibilityLabel(L("Ferma ") + title)
            button.toolTip = L("Ferma il lavoro di Arc che esegue questo comando")
            card.onStop = { [weak self, weak button] in
                button?.isEnabled = false
                self?.onStop?(stop)
            }
            stopButtons[key] = button
            views.append(button)
        }
        let row = NSStackView(views: views)
        row.spacing = 10
        row.alignment = .centerY
        let column = NSStackView(views: detail.isEmpty ? [row] : [row, quiet(detail, size: 12)])
        column.orientation = .vertical
        column.alignment = .leading
        column.spacing = 2
        column.translatesAutoresizingMaskIntoConstraints = false
        card.addSubview(column)
        NSLayoutConstraint.activate([
            column.topAnchor.constraint(equalTo: card.topAnchor, constant: 9),
            column.bottomAnchor.constraint(equalTo: card.bottomAnchor, constant: -9),
            column.leadingAnchor.constraint(equalTo: card.leadingAnchor, constant: 12),
            column.trailingAnchor.constraint(equalTo: card.trailingAnchor, constant: -12),
            row.widthAnchor.constraint(equalTo: column.widthAnchor),
        ])
        card.setAccessibilityElement(true)
        card.setAccessibilityRole(toggles ? .button : .group)
        card.setAccessibilityLabel([title, state].joined(separator: ", "))
        return card
    }

    private func outputView(_ text: String) -> NSView {
        let label = NSTextField(wrappingLabelWithString: text.isEmpty ? L("Nessuna uscita.") : text)
        label.font = .monospacedSystemFont(ofSize: 11, weight: .regular)
        label.textColor = CapabilitiesPalette.text
        label.isSelectable = true
        let box = TerminalCard()
        box.inset = true
        label.translatesAutoresizingMaskIntoConstraints = false
        box.addSubview(label)
        NSLayoutConstraint.activate([
            label.topAnchor.constraint(equalTo: box.topAnchor, constant: 8),
            label.bottomAnchor.constraint(equalTo: box.bottomAnchor, constant: -8),
            label.leadingAnchor.constraint(equalTo: box.leadingAnchor, constant: 12),
            label.trailingAnchor.constraint(equalTo: box.trailingAnchor, constant: -12),
        ])
        return box
    }
}

/// A row card in Capacità's colours; `inset` is the darker well of a command's output.
final class TerminalCard: NSView {
    var key = ""
    var inset = false
    var onClick: (() -> Void)?
    var onStop: (() -> Void)?
    var onOpen: (() -> Void)?

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.cornerRadius = 8
        layer?.borderWidth = 1
    }

    required init?(coder: NSCoder) { nil }

    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() {
        effectiveAppearance.performAsCurrentDrawingAppearance {
            layer?.backgroundColor = (inset ? CapabilitiesPalette.chip : CapabilitiesPalette.card).cgColor
            layer?.borderColor = CapabilitiesPalette.cardEdge.cgColor
        }
    }

    override func mouseUp(with event: NSEvent) {
        if let onClick, bounds.contains(convert(event.locationInWindow, from: nil)) { onClick() } else { super.mouseUp(with: event) }
    }

    override func accessibilityPerformPress() -> Bool {
        onClick?()
        return onClick != nil
    }

    @objc func stopPressed(_ sender: Any?) { onStop?() }
    @objc func openPressed(_ sender: Any?) { onOpen?() }
    @objc func clickPressed(_ sender: Any?) { onClick?() }
}

/// Puts the page over the chat and refreshes it every second while it shows.
final class TerminalPresenter {
    let view = TerminalPageView()
    let client = WorkspaceClient()
    private var timer: Timer?

    deinit { timer?.invalidate() }
    private var account: URL?
    private var agents: AgentsState?
    private var agentsAnswered = false
    private let disk = DispatchQueue(label: "earendel.terminal", qos: .utility)

    /// The panel's tab: the session's project (nil while it has none).
    var project: String? {
        get { view.projectFilter }
        set {
            guard newValue != view.projectFilter else { return }
            view.projectFilter = newValue
            if !view.isHiddenOrHasHiddenAncestor { refresh() }
        }
    }

    init() {
        view.onClose = { [weak self] in self?.hide() }
        view.onStop = { [weak self] id in self?.stop(id) }
    }

    func show(over chat: NSView, token: String) {
        client.token = token
        if view.superview == nil, let parent = chat.superview {
            parent.addSubview(view, positioned: .above, relativeTo: chat)
            NSLayoutConstraint.activate([
                view.leadingAnchor.constraint(equalTo: chat.leadingAnchor), pageTrailing(view, on: chat),
                view.topAnchor.constraint(equalTo: chat.topAnchor), view.bottomAnchor.constraint(equalTo: chat.bottomAnchor),
            ])
        }
        view.isHidden = false
        view.window?.makeFirstResponder(view.close)
        refresh()
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in
            guard let self, !self.view.isHidden, self.view.window?.isVisible == true else { return }
            self.refresh()
        }
    }

    func hide() {
        view.isHidden = true
        timer?.invalidate()
        timer = nil
    }

    /// The project panel's Arc tab: the same page, embedded, refreshed every second while the tab
    /// shows (the panel open and the tab chosen).
    func embed(token: String) -> NSView {
        client.token = token
        view.embed()
        guard timer == nil else { return view }
        refresh()
        timer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in
            guard let self, !self.view.isHiddenOrHasHiddenAncestor, self.view.window?.isVisible == true else { return }
            self.refresh()
        }
        return view
    }

    /// The side panel's Background activity: the open chat's jobs (TerminalPageView.compact). The
    /// host's job list is read every second even while another tab shows, so the «+» menu's count
    /// stays the chat's own.
    func panel(token: String) -> NSView {
        client.token = token
        view.compactInPanel()
        guard timer == nil else { return view }
        refresh()
        var ticks = 0
        timer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in
            guard let self else { return }
            ticks += 1
            // Shown: the whole page each second. Another tab, or the panel closed: the host's job
            // list every two seconds, so «+»'s «N in corso» stays the open chat's.
            if self.view.window?.isVisible == true && !self.view.isHiddenOrHasHiddenAncestor { self.refresh() }
            else if ticks % 2 == 0 { self.refreshAgents() }
        }
        return view
    }

    /// The open chat's running jobs as the host last listed them.
    func running(in chat: String?) -> Int {
        chatActivity(background: terminalBackground(agents), trees: agents?.trees ?? [], jobs: [], chat: chat, now: Date()).running.count
    }

    private func refreshAgents() {
        client.request("GET", "/earendel/agents") { [weak self] code, value in
            guard let self else { return }
            self.agentsAnswered = code == 200
            self.agents = code == 200 ? AgentsState.parse(value) : nil
            self.noteRunning()
            if self.view.compact, let shown = self.view.shown {
                self.view.show(TerminalState(background: terminalBackground(self.agents), jobs: shown.jobs, agentsKnown: self.agentsAnswered),
                               trees: self.agents?.trees ?? [])
            }
        }
    }

    private func refresh() {
        view.openChat = openChat()
        refreshAgents()
        guard let account else {
            client.request("GET", "/api/v1/auths/") { [weak self] code, value in
                guard let self, code == 200, let id = value?["id"] as? String else {
                    self?.view.showMessage(L("Accedi alla chat per vedere i comandi di Arc."))
                    return
                }
                self.account = WorkspaceLocal.accountFolder(userID: id)
                self.refresh()
            }
            return
        }
        // The panel's tab reads its project's journals; the page reads them all and filters itself.
        let project = view.embedded ? view.projectFilter : nil
        if view.embedded && project == nil {
            view.show(TerminalState(background: terminalBackground(agents), jobs: [], agentsKnown: agentsAnswered), trees: agents?.trees ?? [])
            return
        }
        let limit = view.compact ? 60 : view.embedded ? 10 : 40
        disk.async { [weak self] in
            let jobs = WorkspaceLocal.journals(account: account, limit: limit, project: project).compactMap(JournalReader.job(at:))
            DispatchQueue.main.async {
                guard let self else { return }
                let state = TerminalState(background: terminalBackground(self.agents), jobs: jobs, agentsKnown: self.agentsAnswered)
                self.view.show(state, trees: self.agents?.trees ?? [])
            }
        }
    }

    /// The open chat (the window's), which Arc's «■ Stop» prefers when Arc works in several.
    var openChat: () -> String? = { nil }
    /// After each answer of the host: the chat Arc's «■ Stop» stops now (nil: nothing runs).
    var onArcStopChat: ((String?) -> Void)?
    /// The chats whose Stop was sent and that still run: their rows say «Fermo in corso».
    private(set) var stopping: Set<String> = [] { didSet { view.stoppingChats = stopping } }

    private func noteRunning() {
        let running = Set(((agents?.trees ?? []).map(\.job).filter { $0.status == "working" || $0.status == "queued" } + (agents?.chat ?? [])).compactMap(\.chatID))
        if agentsAnswered { stopping = stopping.intersection(running) }
        onArcStopChat?(arcStopChat(agents, openChat: openChat()))
    }

    /// Ferma asks first (confirmStop), then the host stops it.
    func stop(_ id: String) {
        if view.compact, let row = view.chatShown.running.first(where: { $0.id == id }),
           let chat = row.chatID, validStopChat(chat), let stopChat {
            guard stopping.insert(chat).inserted else { return }
            stopChat(chat) { [weak self] code in
                if code == 200 { self?.refresh() }
                else { self?.stopping.remove(chat) }
            }
            return
        }
        confirmStop(view.window) { [weak self] in self?.sendStop(id) }
    }

    /// Arc's «■ Stop» (the terminals' tab bar): asks first, then the chat Stop; `started` runs once
    /// the person confirms, `done` gets whether the host took it.
    func stopArc(chat: String, window: NSWindow?, started: @escaping () -> Void, done: @escaping (Bool) -> Void) {
        guard let stopChat else { return done(false) }
        confirmStop(window) { [weak self] in
            started()
            self?.stopping.insert(chat)
            stopChat(chat) { [weak self] code in
                if code != 200 { self?.stopping.remove(chat) }
                done(code == 200)
                self?.refresh()
            }
        }
    }

    /// The host's stop; checks replace it.
    lazy var sendStop: (String) -> Void = { [weak self] id in
        guard let self else { return }
        // A job's own row or a chat answer's: the chat's Stop, as the page sends it (AgentsPanel.swift).
        if let chat = agentStopChat(id, state: self.agents), let stopChat = self.stopChat {
            self.stopping.insert(chat)
            return stopChat(chat) { [weak self] code in
                if code == 200 { self?.refresh(); return }
                self?.stopping.remove(chat)
                if !id.hasPrefix("chat:") { self?.stopByAgents(id) }
            }
        }
        self.stopByAgents(id)
    }

    /// Sends the chat Stop for a job's own row (the window wires it to the chat's page).
    var stopChat: ((String, @escaping (Int) -> Void) -> Void)?

    private func stopByAgents(_ id: String) {
        let path = id.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? id
        client.request("POST", "/earendel/agents/\(path)/stop") { [weak self] _, _ in self?.refresh() }
    }
}

/// The scroll view's document: rows from the top.
private final class TerminalFlipped: NSView {
    override var isFlipped: Bool { true }
}
