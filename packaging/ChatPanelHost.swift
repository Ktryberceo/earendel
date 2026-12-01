import Cocoa

/// The side panel's sections (founder, 2026-11-30): one panel where every open section is a tab
/// beside the others, switched in place, never a window of its own and never over the chat.
enum ChatSidePanel: String, CaseIterable {
    case changes, browser, files, terminal, activity

    var title: String {
        switch self {
        case .changes: return L("Modifiche")
        case .browser: return L("Browser")
        case .files: return L("File")
        case .terminal: return L("Terminale")
        case .activity: return L("Attività in background")
        }
    }

    var symbol: String {
        switch self {
        case .changes: return "plus.forwardslash.minus"
        case .browser: return "globe"
        case .files: return "folder"
        case .terminal: return "terminal"
        case .activity: return "clock.arrow.circlepath"
        }
    }

    /// The id of its View menu item and of its row in Impostazioni › Scorciatoie (AppShortcuts).
    var shortcutID: String { "panel" + rawValue.prefix(1).uppercased() + rawValue.dropFirst() }

    /// ⌥⌘1…⌥⌘5 in the «+» menu's order, until the person picks other keys.
    var defaultKey: String { String((Self.allCases.firstIndex(of: self) ?? 0) + 1) }
}

/// What the «+» menu says beside two sections: the changes' added and removed lines, the jobs running.
struct ChatPanelCounts: Equatable {
    var added = 0
    var removed = 0
    var running = 0
    /// The open chat has a project: its changes have a total, +0 −0 included.
    var project = false
}

/// The open tabs, in order, and the shown one; remembered across launches.
struct ChatPanelTabs: Equatable {
    static let openKey = "EarendelPanelTabs"
    static let selectedKey = "EarendelPanelSelected"
    private(set) var open: [ChatSidePanel] = []
    private(set) var selected: ChatSidePanel?

    init(open: [ChatSidePanel] = [], selected: ChatSidePanel? = nil) {
        for panel in open where !self.open.contains(panel) { self.open.append(panel) }
        self.selected = selected.flatMap { self.open.contains($0) ? $0 : nil } ?? self.open.first
    }

    /// The saved tabs; an unknown or malformed value is left out, with one log line.
    init(_ defaults: UserDefaults) {
        var panels: [ChatSidePanel] = []
        if let stored = defaults.object(forKey: Self.openKey) {
            if let names = stored as? [String] {
                for name in names {
                    if let panel = ChatSidePanel(rawValue: name) { panels.append(panel) } else { NSLog("Earendel: unknown side panel section %@ left out", name) }
                }
            } else {
                NSLog("Earendel: malformed side panel tabs, starting with none")
            }
        }
        self.init(open: panels, selected: defaults.string(forKey: Self.selectedKey).flatMap(ChatSidePanel.init(rawValue:)))
    }

    func save(_ defaults: UserDefaults) {
        defaults.set(open.map(\.rawValue), forKey: Self.openKey)
        if let selected { defaults.set(selected.rawValue, forKey: Self.selectedKey) } else { defaults.removeObject(forKey: Self.selectedKey) }
    }

    /// Opens `panel` after the others (or keeps its place) and shows it.
    mutating func show(_ panel: ChatSidePanel) {
        if !open.contains(panel) { open.append(panel) }
        selected = panel
    }

    /// Closes `panel`'s tab; the shown one becomes its right neighbour, else its left, else none.
    mutating func close(_ panel: ChatSidePanel) {
        guard let index = open.firstIndex(of: panel) else { return }
        open.remove(at: index)
        if selected == panel { selected = open.isEmpty ? nil : open[min(index, open.count - 1)] }
    }
}

/// The side panel: a bar of tabs (one per open section, then «+»), at its right end clear (where it
/// applies), expand and hide, and below it the shown section. The window owns the sections' views,
/// so switching keeps the shells and the browser alive.
final class ChatPanelHost: NSView {
    let strip = SessionTabsBar(frame: .zero)
    let clear = NSButton()
    let expand = NSButton()
    let hide = NSButton()
    let content = NSView()
    private(set) var tabs = ChatPanelTabs()
    /// A tab chosen in the bar.
    var onSelect: ((ChatSidePanel) -> Void)?
    /// A tab's ×: the window closes the section (and the panel with the last one).
    var onClose: ((ChatSidePanel) -> Void)?
    /// «+»: the window's menu of the sections, with their live counts.
    var onMenu: ((NSView) -> Void)?
    var onClear: (() -> Void)?
    var onExpand: (() -> Void)?
    var onHide: (() -> Void)?
    /// Clear shows only where it applies (a shell in the Terminal tab).
    var clearable = false { didSet { clear.isHidden = !clearable } }
    var expanded = false { didSet { describeExpand() } }
    /// Sections with unsaved edits (Files' editor): a dot after the tab's title.
    var unsaved: Set<ChatSidePanel> = [] { didSet { if unsaved != oldValue { render() } } }

    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        let background = NSVisualEffectView()
        background.material = .sidebar
        background.blendingMode = .behindWindow
        let edge = NSBox()
        edge.boxType = .separator
        let rule = NSBox()
        rule.boxType = .separator
        // A separator box takes its direction from its frame. The rule had no height: laid out taller
        // than wide while the panel was closed, it turned vertical and hugged its 1 pt width at 750,
        // above the panel's width (495), so the panel opened as a 67-87 pt strip no drag could widen
        // (live 2026-12-01). It is 1 pt high and never holds the panel's width; the edge the same way.
        for (box, axis) in [(rule, NSLayoutConstraint.Orientation.horizontal), (edge, .vertical)] {
            box.setContentHuggingPriority(.init(1), for: axis)
            box.setContentCompressionResistancePriority(.init(1), for: axis)
        }
        strip.fitsTitles = true
        strip.minTab = 64
        strip.maxTab = 220
        strip.setAccessibilityLabel(L("Sezioni del pannello"))
        strip.newTab.toolTip = L("Apri una sezione")
        strip.newTab.setAccessibilityLabel(L("Apri una sezione"))
        strip.onSelect = { [weak self] index in
            guard let self, self.tabs.open.indices.contains(index) else { return }
            self.onSelect?(self.tabs.open[index])
        }
        strip.onClose = { [weak self] index in
            guard let self, self.tabs.open.indices.contains(index) else { return }
            self.onClose?(self.tabs.open[index])
        }
        strip.onNew = { [weak self] in
            guard let self else { return }
            self.onMenu?(self.strip.newTab)
        }
        for (button, symbol, help, action) in [(clear, "eraser", L("Pulisci il terminale"), #selector(clearPressed(_:))),
                                               (expand, "arrow.up.left.and.arrow.down.right", L("Allarga il pannello"), #selector(expandPressed(_:))),
                                               (hide, "sidebar.right", L("Nascondi il pannello laterale"), #selector(hidePressed(_:)))] {
            button.image = NSImage(systemSymbolName: symbol, accessibilityDescription: help)
            button.symbolConfiguration = .init(pointSize: 12, weight: .regular)
            button.isBordered = false
            button.imagePosition = .imageOnly
            button.contentTintColor = SidebarPalette.quiet
            button.toolTip = help
            button.setAccessibilityLabel(help)
            button.target = self
            button.action = action
            button.setContentHuggingPriority(.required, for: .horizontal)
            button.setContentCompressionResistancePriority(.required, for: .horizontal)
        }
        clear.isHidden = true
        let buttons = NSStackView(views: [clear, expand, hide])
        buttons.spacing = 10
        [background, edge, strip, buttons, rule, content].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; addSubview($0) }
        NSLayoutConstraint.activate([
            background.topAnchor.constraint(equalTo: topAnchor), background.bottomAnchor.constraint(equalTo: bottomAnchor),
            background.leadingAnchor.constraint(equalTo: leadingAnchor), background.trailingAnchor.constraint(equalTo: trailingAnchor),
            edge.topAnchor.constraint(equalTo: topAnchor), edge.bottomAnchor.constraint(equalTo: bottomAnchor),
            edge.leadingAnchor.constraint(equalTo: leadingAnchor), edge.widthAnchor.constraint(equalToConstant: 1),
            // Below the title bar: the window's three toggles sit in the bar above the panel.
            strip.topAnchor.constraint(equalTo: safeAreaLayoutGuide.topAnchor, constant: 2),
            strip.heightAnchor.constraint(equalToConstant: 30),
            strip.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 6),
            strip.trailingAnchor.constraint(equalTo: buttons.leadingAnchor, constant: -8),
            buttons.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -12),
            buttons.centerYAnchor.constraint(equalTo: strip.centerYAnchor),
            rule.topAnchor.constraint(equalTo: strip.bottomAnchor, constant: 2), rule.heightAnchor.constraint(equalToConstant: 1),
            rule.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 1), rule.trailingAnchor.constraint(equalTo: trailingAnchor),
            content.topAnchor.constraint(equalTo: rule.bottomAnchor),
            content.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 1), content.trailingAnchor.constraint(equalTo: trailingAnchor),
            content.bottomAnchor.constraint(equalTo: bottomAnchor),
        ])
        describeExpand()
        render()
    }

    required init?(coder: NSCoder) { nil }

    /// The tabs as the window decided them.
    func show(_ tabs: ChatPanelTabs) {
        self.tabs = tabs
        render()
    }

    private func render() {
        let shown = tabs.open.map { SessionTabsBar.Tab(title: $0.title + (unsaved.contains($0) ? " ●" : ""), state: "idle", symbol: $0.symbol, compactTitle: $0 == .activity ? L("Attività") : nil) }
        strip.show(shown, active: tabs.selected.flatMap { tabs.open.firstIndex(of: $0) } ?? -1)
        for view in strip.tabViews {
            view.close.toolTip = L("Chiudi la sezione")
            view.close.setAccessibilityLabel(L("Chiudi la sezione"))
        }
        strip.needsLayout = true
    }

    /// Puts the shown section's view under the tabs, filling the panel; the one before leaves.
    func place(_ view: NSView) {
        if view.superview === content && content.subviews.count == 1 { return }
        content.subviews.filter { $0 !== view }.forEach { $0.removeFromSuperview() }
        guard view.superview !== content else { return }
        view.removeFromSuperview()
        view.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(view)
        NSLayoutConstraint.activate([
            view.leadingAnchor.constraint(equalTo: content.leadingAnchor), view.trailingAnchor.constraint(equalTo: content.trailingAnchor),
            view.topAnchor.constraint(equalTo: content.topAnchor), view.bottomAnchor.constraint(equalTo: content.bottomAnchor),
        ])
    }

    /// The view the shown section placed, if any.
    var placed: NSView? { content.subviews.first }

    /// «+»: every section with its icon and keys; Modifiche with its +added −removed, the
    /// background activity with how many jobs run. An open section has a check mark.
    static func menu(counts: ChatPanelCounts, open: [ChatSidePanel], select: @escaping (ChatSidePanel) -> Void) -> NSMenu {
        let menu = NSMenu()
        for panel in ChatSidePanel.allCases {
            if panel == .activity { menu.addItem(.separator()) }
            let item = FilterMenuItem(title: panel.title) { select(panel) }
            item.identifier = NSUserInterfaceItemIdentifier(panel.shortcutID)
            item.image = NSImage(systemSymbolName: panel.symbol, accessibilityDescription: nil)
            item.keyEquivalent = panel.defaultKey
            item.keyEquivalentModifierMask = [.command, .option]
            item.state = open.contains(panel) ? .on : .off
            let title = NSMutableAttributedString(string: panel.title, attributes: [.font: NSFont.menuFont(ofSize: 0)])
            let small: [NSAttributedString.Key: Any] = [.font: NSFont.menuFont(ofSize: NSFont.smallSystemFontSize)]
            switch panel {
            case .changes where counts.project:
                title.append(NSAttributedString(string: "   +\(counts.added)", attributes: small.merging([.foregroundColor: undoAddedColor]) { $1 }))
                title.append(NSAttributedString(string: " −\(counts.removed)", attributes: small.merging([.foregroundColor: undoRemovedColor]) { $1 }))
            case .activity:
                title.append(NSAttributedString(string: "   " + L("\(counts.running) in corso"), attributes: small.merging([.foregroundColor: NSColor.secondaryLabelColor]) { $1 }))
            default: break
            }
            // What accessibility and VoiceOver read (the plain title): the same words.
            item.title = title.string
            item.attributedTitle = title
            menu.addItem(item)
        }
        return menu
    }

    private func describeExpand() {
        let title = expanded ? L("Riduci il pannello") : L("Allarga il pannello")
        expand.image = NSImage(systemSymbolName: expanded ? "arrow.down.right.and.arrow.up.left" : "arrow.up.left.and.arrow.down.right",
                               accessibilityDescription: title)
        expand.toolTip = title
        expand.setAccessibilityLabel(title)
        expand.contentTintColor = expanded ? EarendelPalette.accent : SidebarPalette.quiet
    }

    @objc private func clearPressed(_ sender: Any?) { onClear?() }
    @objc private func expandPressed(_ sender: Any?) { onExpand?() }
    @objc private func hidePressed(_ sender: Any?) { onHide?() }
}
