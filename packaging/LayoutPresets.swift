import Cocoa

/// Three ways to arrange the work window, for la presentazione and Impostazioni. They are only
/// combinations of the window's own state (Workspace.swift): the view mode, the sessions column
/// (`EarendelSessionsHidden`, as the sidebar toggle) and the project panel with the files, the
/// terminals and Comandi di Arc (`rightColumnOpen`). The column widths stay the person's
/// (PaneWidths). No key of its own: a layout changed by hand is simply none of the three.
enum LayoutPreset: String, CaseIterable {
    case simple, develop, focus

    static let sessionsHiddenKey = "EarendelSessionsHidden"

    var title: String {
        switch self {
        case .simple: return L("Semplice")
        case .develop: return L("Sviluppo")
        case .focus: return L("Concentrato")
        }
    }

    var detail: String {
        switch self {
        case .simple: return L("Sessioni e chat, per parlare con Arc.")
        case .develop: return L("Sessioni, chat, pannello a destra e terminale in basso a tutta larghezza.")
        case .focus: return L("Solo la chat; le sessioni si riaprono dalla barra.")
        }
    }

    var mode: ViewMode { self == .develop ? .advanced : .simple }
    var sessions: Bool { self != .focus }
    var panel: Bool { self == .develop }
    /// Sviluppo puts the terminals at the window's bottom, across its width (⌃⌘T opens and closes).
    var terminalBottom: Bool { self == .develop }

    /// Writes the window's state; the work window then lays itself out (`ChatWindow.applyLayout`).
    func save(_ defaults: UserDefaults = .standard) {
        let prefs = WorkspacePrefs(defaults: defaults)
        prefs.mode = mode
        prefs.rightColumnOpen = panel
        prefs.terminalBottom = terminalBottom
        if terminalBottom { prefs.terminalShown = true }
        defaults.set(!sessions, forKey: Self.sessionsHiddenKey)
    }

    /// The keys a preset writes, as they are now (nil: not set), for putting them back.
    static var keys: [String] { [WorkspacePrefs.modeKey, sessionsHiddenKey, WorkspacePrefs.rightColumnKey, WorkspacePrefs.terminalBottomKey, WorkspacePrefs.terminalShownKey] }

    static func snapshot(_ defaults: UserDefaults = .standard) -> [String: Any?] {
        Dictionary(uniqueKeysWithValues: keys.map { ($0, defaults.object(forKey: $0)) })
    }

    static func restore(_ snapshot: [String: Any?], _ defaults: UserDefaults = .standard) {
        for (key, value) in snapshot {
            if let value { defaults.set(value, forKey: key) } else { defaults.removeObject(forKey: key) }
        }
    }

    /// The preset the saved state matches, nil when arranged by hand.
    static func current(_ defaults: UserDefaults = .standard) -> LayoutPreset? {
        let prefs = WorkspacePrefs(defaults: defaults)
        let sessions = !defaults.bool(forKey: sessionsHiddenKey)
        return allCases.first { $0.mode == prefs.mode && $0.sessions == sessions && $0.panel == prefs.rightColumnOpen
            && $0.terminalBottom == prefs.terminalBottom }
    }
}

/// One drawn preview of a preset: a small window with its zones (sessions, chat with a few
/// messages, the panel with files above and a terminal below), as the real window lays them out.
final class LayoutPreviewView: NSView {
    let preset: LayoutPreset

    /// Drawn at 168 × 104 and scaled to `width`.
    init(_ preset: LayoutPreset, width: CGFloat = 168) {
        self.preset = preset
        super.init(frame: NSRect(x: 0, y: 0, width: width, height: (width * 104 / 168).rounded()))
        translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([widthAnchor.constraint(equalToConstant: width), heightAnchor.constraint(equalToConstant: (width * 104 / 168).rounded())])
        setAccessibilityElement(false)
    }

    required init?(coder: NSCoder) { nil }

    override var isFlipped: Bool { true }

    override func draw(_ dirtyRect: NSRect) {
        let dark = effectiveAppearance.isDark
        let scale = NSAffineTransform()
        scale.scale(by: bounds.width / 168)
        scale.concat()
        let frame = NSRect(x: 0, y: 0, width: 168, height: 104).insetBy(dx: 1, dy: 1)
        let window = NSBezierPath(roundedRect: frame, xRadius: 8, yRadius: 8)
        CapabilitiesPalette.page.setFill(); window.fill()
        CapabilitiesPalette.cardEdge.setStroke(); window.lineWidth = 1; window.stroke()
        // The title bar's three dots.
        for (index, x) in [10.0, 18.0, 26.0].enumerated() {
            (dark ? EarendelPalette.ice : EarendelPalette.night).withAlphaComponent(index == 0 ? 0.45 : 0.25).setFill()
            NSBezierPath(ovalIn: NSRect(x: x, y: 7, width: 5, height: 5)).fill()
        }
        let body = NSRect(x: frame.minX + 4, y: 18, width: frame.width - 8, height: frame.maxY - 22)
        let zone = (dark ? EarendelPalette.ice : EarendelPalette.night).withAlphaComponent(dark ? 0.10 : 0.07)
        let ink = (dark ? EarendelPalette.ice : EarendelPalette.night).withAlphaComponent(0.35)
        var chat = body
        if preset.sessions {
            let side = NSRect(x: body.minX, y: body.minY, width: 34, height: preset.terminalBottom ? body.height - 25 : body.height)
            zone.setFill(); NSBezierPath(roundedRect: side, xRadius: 4, yRadius: 4).fill()
            ink.setFill()
            for row in 0..<5 { NSBezierPath(roundedRect: NSRect(x: side.minX + 5, y: side.minY + 6 + CGFloat(row) * 9, width: row == 1 ? 16 : 22, height: 3), xRadius: 1.5, yRadius: 1.5).fill() }
            chat.origin.x += 38; chat.size.width -= 38
        }
        if preset.panel {
            let panel = NSRect(x: body.maxX - 44, y: body.minY, width: 44, height: preset.terminalBottom ? body.height - 25 : body.height)
            zone.setFill(); NSBezierPath(roundedRect: panel, xRadius: 4, yRadius: 4).fill()
            ink.setFill()
            for row in 0..<4 { NSBezierPath(roundedRect: NSRect(x: panel.minX + 5 + (row % 2 == 1 ? 4 : 0), y: panel.minY + 6 + CGFloat(row) * 7, width: 22, height: 3), xRadius: 1.5, yRadius: 1.5).fill() }
            chat.size.width -= 48
        }
        // Sviluppo: the terminal across the bottom, under sessions, chat and panel.
        if preset.terminalBottom {
            let terminal = NSRect(x: body.minX, y: body.maxY - 22, width: body.width, height: 22)
            EarendelPalette.night.withAlphaComponent(dark ? 0.8 : 0.85).setFill()
            NSBezierPath(roundedRect: terminal, xRadius: 3, yRadius: 3).fill()
            EarendelPalette.ice.withAlphaComponent(0.6).setFill()
            for row in 0..<2 { NSBezierPath(rect: NSRect(x: terminal.minX + 5, y: terminal.minY + 6 + CGFloat(row) * 6, width: row == 0 ? 34 : 18, height: 2)).fill() }
            chat.size.height -= 25
        }
        // The chat: Arc's lines on the left, yours on the right, the composer at the bottom.
        let column = chat.insetBy(dx: 6, dy: 4)
        ink.setFill()
        NSBezierPath(roundedRect: NSRect(x: column.minX, y: column.minY + 4, width: column.width * 0.7, height: 4), xRadius: 2, yRadius: 2).fill()
        NSBezierPath(roundedRect: NSRect(x: column.minX, y: column.minY + 12, width: column.width * 0.5, height: 4), xRadius: 2, yRadius: 2).fill()
        EarendelPalette.accent.withAlphaComponent(0.55).setFill()
        NSBezierPath(roundedRect: NSRect(x: column.maxX - column.width * 0.45, y: column.minY + 24, width: column.width * 0.45, height: 9), xRadius: 4, yRadius: 4).fill()
        ink.setFill()
        NSBezierPath(roundedRect: NSRect(x: column.minX, y: column.minY + 40, width: column.width * 0.62, height: 4), xRadius: 2, yRadius: 2).fill()
        CapabilitiesPalette.card.setFill()
        let composer = NSBezierPath(roundedRect: NSRect(x: column.minX, y: column.maxY - 12, width: column.width, height: 11), xRadius: 5, yRadius: 5)
        composer.fill()
        CapabilitiesPalette.cardEdge.setStroke(); composer.stroke()
    }
}

/// The three presets side by side, each a preview with its name; the chosen one has a ring.
final class LayoutPresetPicker: NSView {
    var onChange: (LayoutPreset) -> Void = { _ in }
    private(set) var selected: LayoutPreset? { didSet { tiles.forEach { $0.chosen = $0.preset == selected } } }
    private(set) var tiles: [LayoutTile] = []

    /// `compact`: narrower tiles, for the settings window's narrowest width. `wraps`: as many tiles
    /// in a row as the width holds (la presentazione, over a chat that may be narrow).
    init(selected: LayoutPreset?, compact: Bool = false, wraps: Bool = false) {
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        let width: CGFloat = compact ? 136 : 184
        tiles = LayoutPreset.allCases.map { preset in
            let tile = LayoutTile(preset, width: width)
            tile.target = self
            tile.action = #selector(pick(_:))
            return tile
        }
        let row: NSView
        if wraps {
            // 8 pt apart: three 184 pt tiles fill the presentation's card (568 pt) exactly.
            let grid = WrappingTiles(tileWidth: width, spacing: 8)
            grid.set(tiles)
            row = grid
        } else {
            let line = NSStackView(views: tiles)
            line.spacing = compact ? 8 : 14
            line.alignment = .top
            row = line
        }
        row.translatesAutoresizingMaskIntoConstraints = false
        addSubview(row)
        NSLayoutConstraint.activate([
            row.topAnchor.constraint(equalTo: topAnchor), row.bottomAnchor.constraint(equalTo: bottomAnchor),
            row.leadingAnchor.constraint(equalTo: leadingAnchor), row.trailingAnchor.constraint(equalTo: trailingAnchor),
        ])
        select(selected)
    }

    required init?(coder: NSCoder) { nil }

    func select(_ preset: LayoutPreset?) { selected = preset }

    @objc func pick(_ sender: LayoutTile) {
        selected = sender.preset
        onChange(sender.preset)
    }
}

/// One choice: the preview, the name and one line; the whole tile is the button.
final class LayoutTile: NSControl {
    let preset: LayoutPreset
    var chosen = false { didSet { needsDisplay = true; setAccessibilityValue(chosen ? L("scelto") : "") } }

    init(_ preset: LayoutPreset, width: CGFloat = 184) {
        self.preset = preset
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        let preview = LayoutPreviewView(preset, width: width - 16)
        let title = SettingsText.label(preset.title, font: .systemFont(ofSize: 13, weight: .semibold), color: CapabilitiesPalette.text)
        let detail = SettingsText.label(preset.detail, font: .systemFont(ofSize: 11), color: CapabilitiesPalette.quiet, wraps: true)
        detail.preferredMaxLayoutWidth = width - 16
        let stack = NSStackView(views: [preview, title, detail])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 6
        stack.translatesAutoresizingMaskIntoConstraints = false
        addSubview(stack)
        NSLayoutConstraint.activate([
            stack.topAnchor.constraint(equalTo: topAnchor, constant: 8), stack.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -8),
            stack.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 8), stack.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -8),
            widthAnchor.constraint(equalToConstant: width),
        ])
        setAccessibilityElement(true)
        setAccessibilityRole(.radioButton)
        setAccessibilityLabel("\(preset.title): \(preset.detail)")
        focusRingType = .exterior
    }

    required init?(coder: NSCoder) { nil }

    override var acceptsFirstResponder: Bool { true }
    override func mouseDown(with event: NSEvent) { press() }
    override func keyDown(with event: NSEvent) {
        if event.charactersIgnoringModifiers == " " { press() } else { super.keyDown(with: event) }
    }
    override func accessibilityPerformPress() -> Bool { press(); return true }
    override func drawFocusRingMask() { NSBezierPath(roundedRect: bounds, xRadius: 12, yRadius: 12).fill() }
    override var focusRingMaskBounds: NSRect { bounds }

    func press() {
        if let action { NSApp.sendAction(action, to: target, from: self) }
    }

    override func draw(_ dirtyRect: NSRect) {
        guard chosen else { return }
        let ring = NSBezierPath(roundedRect: bounds.insetBy(dx: 1, dy: 1), xRadius: 12, yRadius: 12)
        EarendelPalette.accent.withAlphaComponent(0.12).setFill(); ring.fill()
        EarendelPalette.accent.setStroke(); ring.lineWidth = 2; ring.stroke()
    }
}
