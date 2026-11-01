import Cocoa

/// Terminale: the commands Arc runs and the work it has in the background, live, with Ferma.
/// Sources, both existing: the jobs' journals in the account's folder (WorkspaceLocal.swift), read
/// every second while the page shows, and `GET /earendel/agents` for the running job and its
/// helpers, stopped through `POST /earendel/agents/{id}/stop` as in the Agenti panel. A running
/// command has no output yet: the journal writes it when the command ends.
struct TerminalState: Equatable {
    var background: [AgentRowModel]
    var jobs: [TerminalJob]
    /// Nil until the host answered; the page then says it could not ask.
    var agentsKnown: Bool
}

/// The running rows of the Agenti tree: the job and each helper still queued or working.
func terminalBackground(_ agents: AgentsState?) -> [AgentRowModel] {
    (agents?.trees ?? []).flatMap { [$0.job] + $0.agents }.filter { $0.status == "working" || $0.status == "queued" }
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
    let heading = NSTextField(labelWithString: "Terminale")
    let summary = NSTextField(wrappingLabelWithString: "I comandi che Arc esegue e il lavoro che ha in background, aggiornati dal vivo.")
    let close = NSButton(title: "Torna alla conversazione", target: nil, action: nil)
    var onClose: (() -> Void)?
    var onStop: ((String) -> Void)?
    var output: (URL) -> String = { JournalReader.output($0) }
    private let list = NSStackView()
    private(set) var shown: TerminalState?
    private(set) var opened: Set<String> = []
    private(set) var stopButtons: [String: NSButton] = [:]
    private var trees: [AgentTree] = []
    private var scrollTop: NSLayoutConstraint?
    private var listInset: NSLayoutConstraint?
    private var listWidth: NSLayoutConstraint?
    private weak var header: NSView?

    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        wantsLayer = true
        heading.font = .systemFont(ofSize: 24, weight: .semibold)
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
        width.priority = .defaultHigh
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
        showMessage("Caricamento…")
    }

    required init?(coder: NSCoder) { nil }

    /// As the project panel's Arc tab: no title, no way back (it is not over the chat), the list
    /// from edge to edge.
    private(set) var embedded = false

    func embed() {
        guard !embedded, let header else { return }
        embedded = true
        header.isHidden = true
        summary.isHidden = true
        scrollTop?.isActive = false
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

    /// Redraws only when something changed, except the running durations, which tick.
    func show(_ state: TerminalState, trees: [AgentTree], now: Date = Date()) {
        let running = state.jobs.contains { $0.commands.contains(where: \.running) }
        guard state != shown || running else { return }
        shown = state
        self.trees = trees
        clear()
        add(sectionTitle("IN BACKGROUND"))
        if !state.agentsKnown {
            add(quiet("Il modulo locale non risponde: lavori in background non disponibili."))
        } else if state.background.isEmpty {
            add(quiet("Nessun lavoro in background."))
        }
        for row in state.background {
            add(card(title: row.roleText.isEmpty ? "Arc" : row.roleText, detail: [row.goal, row.lastStep].filter { !$0.isEmpty }.joined(separator: " · "),
                     state: [row.statusText, agentElapsedText(row.elapsedMS)].filter { !$0.isEmpty }.joined(separator: " · "),
                     stop: row.stoppable ? row.id : nil, key: "agent:" + row.id))
        }
        add(sectionTitle("COMANDI"))
        if state.jobs.allSatisfy({ $0.commands.isEmpty }) {
            add(quiet("Arc non ha ancora eseguito comandi."))
        }
        for job in state.jobs where !job.commands.isEmpty {
            let request = job.request.split(separator: "\n").first.map(String.init) ?? ""
            add(quiet([job.project, request].filter { !$0.isEmpty }.joined(separator: " · "), size: 12, weight: .semibold))
            for command in job.commands.reversed() {
                let key = command.jobID + "/" + command.callID
                let progress = [command.stateText, terminalDuration(command, now: now)].filter { !$0.isEmpty }.joined(separator: " · ")
                add(card(title: "$ " + command.line, detail: "", state: progress, mono: true,
                         stop: terminalStopID(for: command, jobs: trees), key: key,
                         toggles: command.stream != nil))
                if opened.contains(key), let stream = command.stream {
                    add(outputView(output(stream)))
                }
            }
        }
    }

    /// Opens or closes a finished command's output.
    func toggle(_ key: String) {
        if opened.contains(key) { opened.remove(key) } else { opened.insert(key) }
        if let state = shown {
            shown = nil
            show(state, trees: trees)
        }
    }

    private func clear() {
        stopButtons = [:]
        list.arrangedSubviews.forEach { $0.removeFromSuperview() }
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
            let button = NSButton(title: "Ferma", target: card, action: #selector(TerminalCard.stopPressed(_:)))
            button.bezelStyle = .rounded
            button.controlSize = .small
            button.setAccessibilityLabel("Ferma " + title)
            button.toolTip = "Ferma il lavoro di Arc che esegue questo comando"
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
        let label = NSTextField(wrappingLabelWithString: text.isEmpty ? "Nessuna uscita." : text)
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
}

/// Puts the page over the chat and refreshes it every second while it shows.
final class TerminalPresenter {
    let view = TerminalPageView()
    let client = WorkspaceClient()
    private var timer: Timer?
    private var account: URL?
    private var agents: AgentsState?
    private var agentsAnswered = false
    private let disk = DispatchQueue(label: "earendel.terminal", qos: .utility)

    init() {
        view.onClose = { [weak self] in self?.hide() }
        view.onStop = { [weak self] id in self?.stop(id) }
    }

    func show(over chat: NSView, token: String) {
        client.token = token
        if view.superview == nil, let parent = chat.superview {
            parent.addSubview(view, positioned: .above, relativeTo: chat)
            NSLayoutConstraint.activate([
                view.leadingAnchor.constraint(equalTo: chat.leadingAnchor), view.trailingAnchor.constraint(equalTo: chat.trailingAnchor),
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

    private func refresh() {
        client.request("GET", "/earendel/agents") { [weak self] code, value in
            guard let self else { return }
            self.agentsAnswered = code == 200
            self.agents = code == 200 ? AgentsState.parse(value) : nil
        }
        guard let account else {
            client.request("GET", "/api/v1/auths/") { [weak self] code, value in
                guard let self, code == 200, let id = value?["id"] as? String else {
                    self?.view.showMessage("Accedi alla chat per vedere i comandi di Arc.")
                    return
                }
                self.account = WorkspaceLocal.accountFolder(userID: id)
                self.refresh()
            }
            return
        }
        disk.async { [weak self] in
            let jobs = WorkspaceLocal.journals(account: account).compactMap(JournalReader.job(at:))
            DispatchQueue.main.async {
                guard let self else { return }
                let state = TerminalState(background: terminalBackground(self.agents), jobs: jobs, agentsKnown: self.agentsAnswered)
                self.view.show(state, trees: self.agents?.trees ?? [])
            }
        }
    }

    private func stop(_ id: String) {
        let path = id.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? id
        client.request("POST", "/earendel/agents/\(path)/stop") { [weak self] _, _ in self?.refresh() }
    }
}

/// The scroll view's document: rows from the top.
private final class TerminalFlipped: NSView {
    override var isFlipped: Bool { true }
}
