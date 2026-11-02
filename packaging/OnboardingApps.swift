import Cocoa

/// «Collega le tue app» in la presentazione. Only with the person's yes, the app reads the names
/// of the apps in /Applications (and ~/Applications) and whether git, gh and docker are installed:
/// no file content, nothing kept, nothing sent anywhere. The grid shows only the connectors the host
/// really has (`GET /earendel/connectors`, ConnectorsPage.swift); a click opens the Connettori page,
/// whose flow (Keychain, consents, sandbox) does the rest.

struct MacInventory: Equatable {
    var apps: [String] = []
    var tools: [String] = []

    static let toolNames = ["git", "gh", "docker"]
    /// Where an installed tool lives; /usr/bin/git alone is only the stub that asks to install it.
    static let toolFolders = ["/opt/homebrew/bin", "/usr/local/bin", "/Library/Developer/CommandLineTools/usr/bin",
                              "/Applications/Xcode.app/Contents/Developer/usr/bin", "/Applications/Docker.app/Contents/Resources/bin"]

    /// Names only: the `.app` folders, without opening them.
    static func read(_ files: FileManager = .default) -> MacInventory {
        let folders = ["/Applications", "/Applications/Utilities", files.homeDirectoryForCurrentUser.appendingPathComponent("Applications").path]
        let apps = folders.flatMap { (try? files.contentsOfDirectory(atPath: $0)) ?? [] }
            .filter { $0.hasSuffix(".app") }.map { String($0.dropLast(4)) }
        let tools = toolNames.filter { name in toolFolders.contains { files.isExecutableFile(atPath: "\($0)/\(name)") } }
        return MacInventory(apps: Array(Set(apps)).sorted(), tools: tools)
    }
}

enum ConnectorSuggestions {
    /// What else points to a connector besides its own name: tools and apps of the same service.
    static let aliases: [String: [String]] = [
        "github": ["git", "gh", "github desktop", "sourcetree", "tower", "fork"],
        "atlassian": ["jira", "confluence", "sourcetree"],
        "sentry": ["sentry-cli"],
    ]

    /// The words that name a connector: its id, the words of its title, its aliases.
    static func words(id: String, title: String) -> [String] {
        let titleWords = title.lowercased().split { !$0.isLetter && !$0.isNumber }.map(String.init).filter { $0.count >= 4 }
        return [id.lowercased()] + titleWords + (aliases[id] ?? [])
    }

    /// The connectors (in their order) that something found on the Mac points to.
    static func suggested(_ connectors: [(id: String, title: String)], _ inventory: MacInventory) -> [String] {
        let found = inventory.apps.map { $0.lowercased() } + inventory.tools.map { $0.lowercased() }
        return connectors.filter { connector in
            let names = words(id: connector.id, title: connector.title)
            return found.contains { item in
                names.contains { name in item == name || item.hasPrefix(name + " ") || item.hasSuffix(" " + name) || item.contains(" \(name) ") }
            }
        }.map(\.id)
    }
}

/// The grid: «Suggeriti» first (only after a yes), then «Tutte», with a search field.
final class OnboardingAppsView: NSView, NSTextFieldDelegate {
    var onOpen: (String) -> Void = { _ in }
    let search = SettingsField(string: "")
    private let stack = NSStackView()
    /// The tiles under the search field: redrawn at every key, while the field itself stays, keeping
    /// its text and the keyboard (final26: rebuilding it too left only the last key typed).
    private let results = NSStackView()
    private(set) var connectors: [ConnectorRow] = []
    private(set) var suggested: [String] = []
    private(set) var tiles: [ConnectorTile] = []
    private var message: String?

    init() {
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        search.placeholderString = L("Cerca un servizio")
        search.delegate = self
        search.translatesAutoresizingMaskIntoConstraints = false
        search.widthAnchor.constraint(equalToConstant: 260).isActive = true
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 10
        stack.translatesAutoresizingMaskIntoConstraints = false
        results.orientation = .vertical
        results.alignment = .leading
        results.spacing = 10
        stack.addArrangedSubview(search)
        stack.addArrangedSubview(results)
        addSubview(stack)
        results.widthAnchor.constraint(equalTo: stack.widthAnchor).isActive = true
        // As wide as the card lets it be: the tiles below wrap to that width.
        let wish = widthAnchor.constraint(equalToConstant: 10_000)
        wish.priority = .init(200)
        wish.isActive = true
        NSLayoutConstraint.activate([
            stack.topAnchor.constraint(equalTo: topAnchor), stack.bottomAnchor.constraint(equalTo: bottomAnchor),
            stack.leadingAnchor.constraint(equalTo: leadingAnchor), stack.trailingAnchor.constraint(equalTo: trailingAnchor),
        ])
    }

    required init?(coder: NSCoder) { nil }

    func show(_ connectors: [ConnectorRow]?, suggested: [String]) {
        self.connectors = connectors ?? []
        self.suggested = suggested
        message = connectors == nil ? L("Il modulo locale non risponde ancora: puoi collegare le app più tardi da Impostazioni › Connessioni.") : nil
        render()
    }

    func controlTextDidChange(_ obj: Notification) { render() }

    /// The tiles shown for the current search (for the check).
    var shownIDs: (suggested: [String], all: [String]) {
        let query = search.stringValue.trimmingCharacters(in: .whitespaces).lowercased()
        let matching = connectors.filter { query.isEmpty || $0.title.lowercased().contains(query) || $0.id.contains(query) || $0.detail.lowercased().contains(query) }
        return (matching.filter { suggested.contains($0.id) }.map(\.id), matching.map(\.id))
    }

    private func render() {
        results.arrangedSubviews.forEach { $0.removeFromSuperview() }
        tiles = []
        search.isHidden = message != nil
        if let message {
            results.addArrangedSubview(SettingsText.label(message, font: .systemFont(ofSize: 12), color: CapabilitiesPalette.quiet, wraps: true))
            return
        }
        let shown = shownIDs
        if !shown.suggested.isEmpty { section(L("Suggeriti"), shown.suggested) }
        if shown.all.isEmpty {
            results.addArrangedSubview(SettingsText.label(L("Nessun servizio con questo nome."), font: .systemFont(ofSize: 12), color: CapabilitiesPalette.quiet))
        } else {
            section(L("Tutte"), shown.all)
        }
    }

    private func section(_ title: String, _ ids: [String]) {
        results.addArrangedSubview(SettingsText.label(title.uppercased(), font: .systemFont(ofSize: 11, weight: .semibold), color: CapabilitiesPalette.quiet))
        let views: [NSView] = ids.compactMap { id in connectors.first { $0.id == id } }.map { connector in
            let tile = ConnectorTile(connector)
            tile.target = self
            tile.action = #selector(open(_:))
            tiles.append(tile)
            return tile
        }
        // As many in a row as the chat holds (final26: three fixed ones pushed a narrow chat wider).
        let grid = WrappingTiles(tileWidth: ConnectorTile.width, spacing: 10)
        grid.set(views)
        results.addArrangedSubview(grid)
        grid.widthAnchor.constraint(equalTo: results.widthAnchor).isActive = true
    }

    @objc func open(_ sender: ConnectorTile) { onOpen(sender.connector.id) }
}

/// A service: a monogram in the accent (no brand marks), its name and its state.
final class ConnectorTile: NSControl {
    static let width: CGFloat = 180
    let connector: ConnectorRow

    init(_ connector: ConnectorRow) {
        self.connector = connector
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        let mark = SettingsText.label(String(connector.title.prefix(1)).uppercased(), font: .systemFont(ofSize: 15, weight: .semibold), color: EarendelPalette.accent)
        mark.alignment = .center
        let badge = NSView()
        badge.wantsLayer = true
        badge.layer?.cornerRadius = 8
        badge.layer?.backgroundColor = CapabilitiesPalette.chip.cgColor
        badge.translatesAutoresizingMaskIntoConstraints = false
        mark.translatesAutoresizingMaskIntoConstraints = false
        badge.addSubview(mark)
        let name = SettingsText.label(connector.title, font: .systemFont(ofSize: 13, weight: .medium), color: CapabilitiesPalette.text)
        let state = SettingsText.label(connector.stateText, font: .systemFont(ofSize: 11), color: connector.state == "connected" ? EarendelPalette.accent : CapabilitiesPalette.quiet)
        let words = NSStackView(views: [name, state])
        words.orientation = .vertical
        words.alignment = .leading
        words.spacing = 1
        let row = NSStackView(views: [badge, words])
        row.spacing = 10
        row.translatesAutoresizingMaskIntoConstraints = false
        addSubview(row)
        wantsLayer = true
        layer?.cornerRadius = 10
        layer?.borderWidth = 1
        NSLayoutConstraint.activate([
            badge.widthAnchor.constraint(equalToConstant: 32), badge.heightAnchor.constraint(equalToConstant: 32),
            mark.centerXAnchor.constraint(equalTo: badge.centerXAnchor), mark.centerYAnchor.constraint(equalTo: badge.centerYAnchor),
            row.topAnchor.constraint(equalTo: topAnchor, constant: 8), row.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -8),
            row.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 10), row.trailingAnchor.constraint(lessThanOrEqualTo: trailingAnchor, constant: -10),
            widthAnchor.constraint(equalToConstant: Self.width),
        ])
        setAccessibilityElement(true)
        setAccessibilityRole(.button)
        setAccessibilityLabel(L("Collega \(connector.title), \(connector.stateText)"))
        toolTip = connector.detail
    }

    required init?(coder: NSCoder) { nil }

    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() { layer?.borderColor = CapabilitiesPalette.cardEdge.cgColor }
    override var acceptsFirstResponder: Bool { true }
    override func mouseDown(with event: NSEvent) { press() }
    override func keyDown(with event: NSEvent) {
        if event.charactersIgnoringModifiers == " " { press() } else { super.keyDown(with: event) }
    }
    override func accessibilityPerformPress() -> Bool { press(); return true }
    override func drawFocusRingMask() { NSBezierPath(roundedRect: bounds, xRadius: 10, yRadius: 10).fill() }
    override var focusRingMaskBounds: NSRect { bounds }

    func press() {
        if let action { NSApp.sendAction(action, to: target, from: self) }
    }
}
