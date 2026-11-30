import Cocoa

/// The sidebar's own controls (work window, design §3.2): the "Nuova sessione" row with its
/// shortcut as keycaps, the search field and the colours they share. Rows are 36 pt like a
/// regular macOS list row, icons sit in one 20 pt box; focus and selection come from the logo's
/// Ice (Palette.swift).
enum SidebarPalette {
    /// The quiet fills: hover, pressed, the search field at rest.
    static let hover = NSColor(name: nil) { $0.isDark ? NSColor(white: 1, alpha: 0.07) : NSColor(white: 0, alpha: 0.05) }
    static let pressed = NSColor(name: nil) { $0.isDark ? NSColor(white: 1, alpha: 0.12) : NSColor(white: 0, alpha: 0.09) }
    static let field = NSColor(name: nil) { $0.isDark ? NSColor(white: 1, alpha: 0.06) : NSColor(white: 1, alpha: 0.55) }
    static let fieldEdge = NSColor(name: nil) { $0.isDark ? NSColor(white: 1, alpha: 0.10) : NSColor(white: 0, alpha: 0.10) }
    /// Placeholder and icons: AA (≥ 4.5:1) on the sidebar in both appearances (SidebarCheck.swift);
    /// on a theme from Impostazioni › Aspetto, the theme's quiet text (AA on its side, AppearanceCheck).
    static let quiet = NSColor(name: nil) { appearance in
        EarendelLook.theme == .earendel ? EarendelPalette.rgb(appearance.isDark ? 0xb8b2ac : 0x5a5550)
            : EarendelPalette.rgb(EarendelLook.colors(dark: appearance.isDark).muted)
    }
    /// A row's text and its secondary words: the system's on Earendel's theme (the look it had), the
    /// theme's text and quiet text on another.
    static let text = NSColor(name: nil) { appearance in
        EarendelLook.theme == .earendel ? NSColor.labelColor.resolved(for: appearance)
            : EarendelPalette.rgb(EarendelLook.colors(dark: appearance.isDark).text)
    }
    static let secondary = NSColor(name: nil) { appearance in
        EarendelLook.theme == .earendel ? NSColor.tertiaryLabelColor.resolved(for: appearance)
            : EarendelPalette.rgb(EarendelLook.colors(dark: appearance.isDark).muted)
    }
    /// The sidebar's own fill on a theme other than Earendel's (Earendel's is macOS's sidebar material).
    static let background = NSColor(name: nil) { EarendelPalette.rgb(EarendelLook.colors(dark: $0.isDark).side) }
    /// The selected conversation: a soft wash of the logo's Ice; of the theme's accent on another theme.
    static let selection = NSColor(name: nil) { appearance in
        EarendelLook.theme == .earendel ? EarendelPalette.ice.withAlphaComponent(appearance.isDark ? 0.16 : 0.62)
            : EarendelPalette.rgb(EarendelLook.resolved(dark: appearance.isDark).accent).withAlphaComponent(appearance.isDark ? 0.22 : 0.16)
    }
    /// The rule after a section label.
    static let rule = NSColor(name: nil) { $0.isDark ? NSColor(white: 1, alpha: 0.10) : NSColor(white: 0, alpha: 0.09) }
    static let keycapFill = NSColor(name: nil) { $0.isDark ? NSColor(white: 1, alpha: 0.08) : NSColor(white: 1, alpha: 0.7) }
}

extension NSLayoutConstraint.Priority {
    /// A width a view would like but gives up before the window grows: below
    /// `windowSizeStayPut` (500), so a narrow window shrinks the view instead (live on final20,
    /// widths at `defaultHigh` grew the window to 1646 pt while a column edge was dragged).
    static let wish = NSLayoutConstraint.Priority(490)
    /// A page over the chat keeps the chat's right edge unless its content cannot fit: then it runs
    /// past it (clipped by the window) instead of making the chat, and the window, wider (final22).
    static let giveWay = NSLayoutConstraint.Priority(494)
    /// The sidebar's and the panel's widths: above every wish, still below windowSizeStayPut, so a
    /// person can always make the window narrower; the layout then refits the columns (PaneWidths).
    static let column = NSLayoutConstraint.Priority(495)
}

/// A page over the chat column: its right edge on the chat's, giving way (`.giveWay`).
func pageTrailing(_ page: NSView, on chat: NSView) -> NSLayoutConstraint {
    let edge = page.trailingAnchor.constraint(equalTo: chat.trailingAnchor)
    edge.priority = .giveWay
    return edge
}

extension NSAppearance {
    var isDark: Bool { bestMatch(from: [.aqua, .darkAqua]) == .darkAqua }
}

extension NSColor {
    /// This dynamic colour as it draws under `appearance`.
    func resolved(for appearance: NSAppearance) -> NSColor {
        var color = self
        appearance.performAsCurrentDrawingAppearance { color = self.usingColorSpace(.sRGB) ?? self }
        return color
    }
}

/// One key of a shortcut, as a small rounded box: "⌘", "N".
final class KeycapView: NSView {
    let key: String
    private let label: NSTextField

    init(_ key: String) {
        self.key = key
        label = NSTextField(labelWithString: key)
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        wantsLayer = true
        label.font = .systemFont(ofSize: 11, weight: .medium)
        label.textColor = SidebarPalette.quiet
        label.alignment = .center
        label.translatesAutoresizingMaskIntoConstraints = false
        addSubview(label)
        NSLayoutConstraint.activate([
            heightAnchor.constraint(equalToConstant: 19),
            widthAnchor.constraint(greaterThanOrEqualToConstant: 19),
            widthAnchor.constraint(greaterThanOrEqualTo: label.widthAnchor, constant: 8),
            label.centerXAnchor.constraint(equalTo: centerXAnchor),
            label.centerYAnchor.constraint(equalTo: centerYAnchor),
        ])
        let snug = widthAnchor.constraint(equalTo: label.widthAnchor, constant: 8)
        snug.priority = .defaultHigh
        snug.isActive = true
        setContentHuggingPriority(.required, for: .horizontal)
        setAccessibilityElement(false)
    }

    required init?(coder: NSCoder) { nil }

    override var wantsUpdateLayer: Bool { true }

    override func updateLayer() {
        effectiveAppearance.performAsCurrentDrawingAppearance {
            layer?.cornerRadius = 5
            layer?.borderWidth = 1
            layer?.backgroundColor = SidebarPalette.keycapFill.cgColor
            layer?.borderColor = SidebarPalette.fieldEdge.cgColor
        }
    }
}

/// A primary sidebar action: icon, title and the shortcut as keycaps, with hover and pressed
/// fills. A button for VoiceOver; the shortcut is in its help.
final class SidebarActionRow: NSControl {
    let icon: NSImageView
    let title: NSTextField
    private(set) var keycaps: [KeycapView]
    private let caps = NSStackView()
    private let name: String
    private(set) var hovered = false { didSet { needsDisplay = true } }
    private(set) var pressed = false { didSet { needsDisplay = true } }

    /// The primary action (Nuova sessione) has an accent icon and a medium title; the places
    /// below it (Agenti, Artefatti, Capacità…) are quieter: a muted icon, a regular title.
    let prominent: Bool

    init(symbol: String, title text: String, keys: [String], prominent: Bool = false) {
        self.prominent = prominent
        icon = NSImageView(image: NSImage(systemSymbolName: symbol, accessibilityDescription: nil) ?? NSImage())
        title = NSTextField(labelWithString: text)
        keycaps = keys.map(KeycapView.init)
        name = text
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        icon.symbolConfiguration = .init(pointSize: 16, weight: .regular)
        icon.contentTintColor = prominent ? EarendelPalette.accent : SidebarPalette.quiet
        title.font = .systemFont(ofSize: 14, weight: prominent ? .medium : .regular)
        title.textColor = SidebarPalette.text
        title.lineBreakMode = .byTruncatingTail
        title.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        keycaps.forEach(caps.addArrangedSubview)
        caps.spacing = 3
        caps.setHuggingPriority(.required, for: .horizontal)
        [icon, title, caps].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; addSubview($0) }
        NSLayoutConstraint.activate([
            heightAnchor.constraint(equalToConstant: 36),
            icon.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 8),
            icon.centerYAnchor.constraint(equalTo: centerYAnchor),
            icon.widthAnchor.constraint(equalToConstant: 20),
            icon.heightAnchor.constraint(equalToConstant: 20),
            title.leadingAnchor.constraint(equalTo: icon.trailingAnchor, constant: 8),
            title.centerYAnchor.constraint(equalTo: centerYAnchor),
            caps.leadingAnchor.constraint(greaterThanOrEqualTo: title.trailingAnchor, constant: 8),
            caps.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -8),
            caps.centerYAnchor.constraint(equalTo: centerYAnchor),
        ])
        setAccessibilityElement(true)
        setAccessibilityRole(.button)
        setAccessibilityLabel(text)
        describe(keys)
    }

    /// The keys drawn beside the title follow the shortcut in use (Impostazioni › Scorciatoie;
    /// final26: they kept ⌘N after the shortcut changed). None: no keycaps.
    func show(keys: [String]) {
        keycaps.forEach { $0.removeFromSuperview() }
        keycaps = keys.map(KeycapView.init)
        keycaps.forEach(caps.addArrangedSubview)
        describe(keys)
    }

    /// Whose row this is, before the title in the tooltip and help (the person's name on
    /// Impostazioni). Kept when the keys change (final27: show(keys:) dropped it).
    var owner = "" { didSet { describe(keycaps.map(\.key)) } }

    private func describe(_ keys: [String]) {
        let shortcut = keys.joined()
        let lead = owner.isEmpty ? "" : "\(owner) · "
        toolTip = lead + (shortcut.isEmpty ? name : "\(name) (\(shortcut))")
        setAccessibilityHelp(shortcut.isEmpty ? (owner.isEmpty ? nil : owner) : L("\(lead)Scorciatoia \(shortcut)"))
    }

    required init?(coder: NSCoder) { nil }

    override func draw(_ dirtyRect: NSRect) {
        guard hovered || pressed else { return }
        (pressed ? SidebarPalette.pressed : SidebarPalette.hover).setFill()
        NSBezierPath(roundedRect: bounds, xRadius: 8, yRadius: 8).fill()
    }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        trackingAreas.forEach(removeTrackingArea)
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeInActiveApp, .inVisibleRect], owner: self))
    }

    override func mouseEntered(with event: NSEvent) { hovered = true }
    override func mouseExited(with event: NSEvent) { hovered = false }

    override func mouseDown(with event: NSEvent) {
        pressed = true
        while let next = window?.nextEvent(matching: [.leftMouseUp, .leftMouseDragged]) {
            let inside = bounds.contains(convert(next.locationInWindow, from: nil))
            if next.type == .leftMouseUp {
                pressed = false
                if inside { performClick(nil) }
                return
            }
            pressed = inside
        }
        pressed = false
    }

    /// Hover and pressed looks, for checks without a mouse.
    func showHover(_ on: Bool) { hovered = on }
    func showPressed(_ on: Bool) { pressed = on }

    override func performClick(_ sender: Any?) {
        sendAction(action, to: target)
    }

    override func accessibilityPerformPress() -> Bool {
        performClick(nil)
        return true
    }
}

/// The text field inside SidebarSearchField: tells its box when it takes focus.
final class SidebarSearchText: NSTextField {
    var onFocus: ((Bool) -> Void)?

    override func becomeFirstResponder() -> Bool {
        let accepted = super.becomeFirstResponder()
        if accepted { onFocus?(true) }
        return accepted
    }
}

/// Search: a quiet 32 pt field with the magnifier set apart from the text, a clear button while
/// there is text, and an accent ring while it has focus. Escape clears it.
final class SidebarSearchField: NSView, NSTextFieldDelegate {
    let icon = NSImageView(image: NSImage(systemSymbolName: "magnifyingglass", accessibilityDescription: nil) ?? NSImage())
    let text = SidebarSearchText(string: "")
    let clear = NSButton()
    var onChange: ((String) -> Void)?
    /// Invio in the field (Impostazioni: open the first result).
    var onSubmit: (() -> Void)?
    private(set) var focused = false { didSet { needsDisplay = true } }

    var stringValue: String {
        get { text.stringValue }
        set { text.stringValue = newValue; clear.isHidden = newValue.isEmpty }
    }

    init(placeholder: String) {
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        icon.symbolConfiguration = .init(pointSize: 13, weight: .medium)
        icon.contentTintColor = SidebarPalette.quiet
        text.isBordered = false
        text.drawsBackground = false
        text.focusRingType = .none
        text.font = .systemFont(ofSize: 14)
        text.textColor = .labelColor
        text.cell?.isScrollable = true
        text.cell?.wraps = false
        text.placeholderAttributedString = NSAttributedString(string: placeholder, attributes: [
            .font: NSFont.systemFont(ofSize: 14), .foregroundColor: SidebarPalette.quiet,
        ])
        text.delegate = self
        text.onFocus = { [weak self] in self?.focused = $0 }
        text.setAccessibilityLabel(placeholder.trimmingCharacters(in: CharacterSet(charactersIn: "…")))
        clear.image = NSImage(systemSymbolName: "xmark.circle.fill", accessibilityDescription: L("Cancella la ricerca"))
        clear.isBordered = false
        clear.contentTintColor = SidebarPalette.quiet
        clear.toolTip = L("Cancella la ricerca")
        clear.target = self
        clear.action = #selector(clearSearch(_:))
        clear.isHidden = true
        icon.setAccessibilityElement(false)
        [icon, text, clear].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; addSubview($0) }
        NSLayoutConstraint.activate([
            heightAnchor.constraint(equalToConstant: 32),
            icon.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 10),
            icon.centerYAnchor.constraint(equalTo: centerYAnchor),
            icon.widthAnchor.constraint(equalToConstant: 16),
            icon.heightAnchor.constraint(equalToConstant: 16),
            text.leadingAnchor.constraint(equalTo: icon.trailingAnchor, constant: 10),
            text.centerYAnchor.constraint(equalTo: centerYAnchor),
            text.trailingAnchor.constraint(equalTo: clear.leadingAnchor, constant: -4),
            clear.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -8),
            clear.centerYAnchor.constraint(equalTo: centerYAnchor),
            clear.widthAnchor.constraint(equalToConstant: 16),
            clear.heightAnchor.constraint(equalToConstant: 16),
        ])
    }

    required init?(coder: NSCoder) { nil }

    override func draw(_ dirtyRect: NSRect) {
        let shape = NSBezierPath(roundedRect: bounds.insetBy(dx: 1, dy: 1), xRadius: 8, yRadius: 8)
        SidebarPalette.field.setFill()
        shape.fill()
        shape.lineWidth = focused ? 2 : 1
        (focused ? EarendelPalette.accent : SidebarPalette.fieldEdge).setStroke()
        shape.stroke()
    }

    override func mouseDown(with event: NSEvent) {
        window?.makeFirstResponder(text)
    }

    func controlTextDidChange(_ obj: Notification) {
        clear.isHidden = text.stringValue.isEmpty
        onChange?(text.stringValue)
    }

    func controlTextDidEndEditing(_ obj: Notification) {
        focused = false
    }

    func control(_ control: NSControl, textView: NSTextView, doCommandBy selector: Selector) -> Bool {
        if selector == #selector(NSResponder.insertNewline(_:)), let onSubmit {
            onSubmit()
            return true
        }
        guard selector == #selector(NSResponder.cancelOperation(_:)), !text.stringValue.isEmpty else { return false }
        clearSearch(nil)
        return true
    }

    @objc func clearSearch(_ sender: Any?) {
        stringValue = ""
        onChange?("")
    }
}

/// Actions that cannot be undone ask first (Elimina una sessione, Ferma): a sheet with the consequence
/// in one sentence and the button named for what it does; Annulla (Esc) is the safe answer.
enum ConfirmAction {
    /// Replaced by checks: answers without showing a sheet.
    static var answer: ((String) -> Bool)?

    static func ask(_ window: NSWindow?, title: String, text: String, action: String, then run: @escaping () -> Void) {
        if let answer {
            if answer(title) { run() }
            return
        }
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = text
        alert.alertStyle = .warning
        alert.addButton(withTitle: action).hasDestructiveAction = true
        alert.addButton(withTitle: L("Annulla")).keyEquivalent = "\u{1b}"
        present(alert, on: window) { if $0 == .alertFirstButtonReturn { run() } }
    }

    static func present(_ alert: NSAlert, on parent: NSWindow?, completion: @escaping (NSApplication.ModalResponse) -> Void) {
        alert.buttons.first?.keyEquivalent = "\r"
        if alert.buttons.count > 1 { alert.buttons.last?.keyEquivalent = "\u{1b}" }
        NSApp.activate(ignoringOtherApps: true)
        guard let window = parent ?? NSApp.mainWindow else {
            return completion(alert.runModal())
        }
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(nil)
        alert.beginSheetModal(for: window, completionHandler: completion)
    }
}

/// Ferma, in Agenti and in Attività di Arc: asks first (final26), then stops.
func confirmStop(_ window: NSWindow?, then run: @escaping () -> Void) {
    ConfirmAction.ask(window, title: L("Fermare questo lavoro di Arc?"),
                      text: L("Arc si ferma qui: quello che ha già scritto resta, e puoi riprendere con un nuovo messaggio. Fermare un sotto-agente non ferma il resto."),
                      action: L("Ferma"), then: run)
}

/// A control meant for the title bar (the sidebar and panel toggles, the session tabs): it, and
/// everything inside it, may sit in the bar, clear of the traffic lights (WindowChromeCheck).
protocol TitlebarControl: NSView {}

func shortcutHelp(_ title: String, _ shortcut: String) -> String {
    shortcut.isEmpty ? title : "\(title) (\(shortcut))"
}

/// The button beside the traffic lights that hides and shows the sessions column (⌃⌘S, Vista >
/// Nascondi/Mostra barra laterale). A title bar control (WindowChromeCheck).
final class SidebarToggleButton: NSButton, TitlebarControl {
    var shortcut = "⌃⌘S" { didSet { describe() } }
    var shown = true { didSet { describe() } }

    init() {
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        image = NSImage(systemSymbolName: "sidebar.left", accessibilityDescription: nil)
        symbolConfiguration = .init(pointSize: 14, weight: .regular)
        imagePosition = .imageOnly
        isBordered = false
        contentTintColor = SidebarPalette.quiet
        setButtonType(.momentaryChange)
        describe()
    }

    required init?(coder: NSCoder) { nil }

    static func title(shown: Bool) -> String { shown ? L("Nascondi barra laterale") : L("Mostra barra laterale") }

    private func describe() {
        let title = Self.title(shown: shown)
        toolTip = shortcutHelp(title, shortcut)
        setAccessibilityLabel(title)
    }
}

/// The mark before a section label: a ring of eight particles in the accent colour, larger ones at
/// the quarters, the way Earendel's sky is made of points. Static, 9 pt, drawn as vectors so it
/// stays crisp at any scale; the accent is ≥ 5:1 on the sidebar (WCAG asks 3:1 for graphics).
final class ParticleRing: NSView {
    static let count = 8
    static let size: CGFloat = 9

    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([widthAnchor.constraint(equalToConstant: Self.size), heightAnchor.constraint(equalToConstant: Self.size)])
        setContentHuggingPriority(.required, for: .horizontal)
        setAccessibilityElement(false)
    }

    required init?(coder: NSCoder) { nil }

    /// Each particle's centre and diameter, starting at the top and going clockwise.
    var particles: [(center: NSPoint, diameter: CGFloat)] {
        let radius = Self.size / 2 - 1
        return (0..<Self.count).map { index in
            let angle = CGFloat.pi / 2 - CGFloat(index) * 2 * .pi / CGFloat(Self.count)
            return (NSPoint(x: bounds.midX + radius * cos(angle), y: bounds.midY + radius * sin(angle)), index % 2 == 0 ? 1.8 : 1.3)
        }
    }

    override func draw(_ dirtyRect: NSRect) {
        EarendelPalette.accent.setFill()
        for particle in particles {
            let d = particle.diameter
            NSBezierPath(ovalIn: NSRect(x: particle.center.x - d / 2, y: particle.center.y - d / 2, width: d, height: d)).fill()
        }
    }
}

/// The sessions sidebar's fill on a theme other than Earendel's: SidebarPalette.background.
final class SidebarFill: NSView {
    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
    }

    required init?(coder: NSCoder) { nil }

    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() {
        effectiveAppearance.performAsCurrentDrawingAppearance { layer?.backgroundColor = SidebarPalette.background.cgColor }
    }
}
