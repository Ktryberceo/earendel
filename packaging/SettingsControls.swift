import Cocoa

/// Impostazioni's measures, colours, text and own controls (switch, pills, menu, button, field,
/// number field): the parts every settings page and every page embedded in it (Connettori, Memoria,
/// App collegate) is built from. Depends only on Palette.swift, SidebarControls.swift and
/// CapabilitiesPage.swift, so those pages can use it without the rest of SettingsKit.swift.
/// Rules: docs/ui-settings.md.

// MARK: - Measures and colours

enum SettingsStyle {
    static let sidebarWidth: CGFloat = 232
    static let pageInset: CGFloat = 32
    /// The page's column at most: centred in the window, as wide as reading stays easy.
    static let contentWidth: CGFloat = 860
    static let groupSpacing: CGFloat = 24
    static let rowMinHeight: CGFloat = 44
    static let rowInset = NSEdgeInsets(top: 10, left: 16, bottom: 10, right: 16)
    static let controlGap: CGFloat = 16
    static let cornerRadius: CGFloat = 10
    static let separatorInset: CGFloat = 16
    static let fieldWidth: CGFloat = 220
    static let shortFieldWidth: CGFloat = 72
    /// Every row's control sits in this column at the right; the words wrap before it.
    static let controlColumn: CGFloat = 240
    /// Impostazioni's smallest content size; the window takes the main window's size less
    /// `windowMargin` on each side (SettingsWindowController.size), never less than this.
    static let windowSize = NSSize(width: 1100, height: 760)
    static let windowMargin: CGFloat = 50

    static let pageTitle = NSFont.systemFont(ofSize: 22, weight: .semibold)
    static let pageSummary = NSFont.systemFont(ofSize: 13)
    static let header = NSFont.systemFont(ofSize: 11, weight: .semibold)
    static let rowTitle = NSFont.systemFont(ofSize: 13, weight: .medium)
    static let rowDetail = NSFont.systemFont(ofSize: 12)
    static let crumb = NSFont.systemFont(ofSize: 12, weight: .medium)
}

/// Earendel's palette for Impostazioni, light and dark (Palette.swift, CapabilitiesPalette).
enum SettingsPalette {
    static let page = CapabilitiesPalette.page
    static let card = CapabilitiesPalette.card
    static let edge = CapabilitiesPalette.cardEdge
    static let text = CapabilitiesPalette.text
    static let quiet = CapabilitiesPalette.quiet
    static let accent = EarendelPalette.accent
    static let selection = SidebarPalette.selection
    static let hover = SidebarPalette.hover
    static let separator = SidebarPalette.rule
    static let danger = EarendelPalette.dynamic(light: 0xb3261e, dark: 0xff8a80)
    static let warning = EarendelPalette.dynamic(light: 0x8a5300, dark: 0xffc46b)
    static let sidebar = NSColor(name: nil) { appearance in
        var color = NSColor.clear
        appearance.performAsCurrentDrawingAppearance {
            color = CapabilitiesPalette.card.blended(withFraction: 0.45, of: CapabilitiesPalette.page) ?? CapabilitiesPalette.card
        }
        return color
    }
    /// Text pairs the check measures (AA, ≥ 4.5:1) in both appearances.
    static let pairs: [(String, NSColor, NSColor)] = [
        ("testo su scheda", text, card), ("descrizione su scheda", quiet, card), ("intestazione su pagina", accent, page),
        ("rosso su scheda", danger, card), ("descrizione su pagina", quiet, page), ("avviso su scheda", warning, card),
    ]
}

// MARK: - Text

enum SettingsText {
    static func label(_ text: String, font: NSFont, color: NSColor, wraps: Bool = false) -> NSTextField {
        let field = wraps ? NSTextField(wrappingLabelWithString: text) : NSTextField(labelWithString: text)
        field.font = font
        field.textColor = color
        field.isSelectable = false
        field.translatesAutoresizingMaskIntoConstraints = false
        return field
    }

    /// The small-caps header of a group.
    static func header(_ text: String) -> NSTextField {
        let field = label("", font: SettingsStyle.header, color: SettingsPalette.accent)
        field.attributedStringValue = NSAttributedString(string: text.uppercased(), attributes: [
            .font: SettingsStyle.header, .kern: 1.2, .foregroundColor: SettingsPalette.accent,
        ])
        field.setAccessibilityLabel(text)
        return field
    }
}

// MARK: - Controls

/// normal, primary (the accent's fill), danger (red text), link (the accent's text, no pill).
enum SettingsButtonRole { case normal, primary, danger, link }

enum SettingsControl {
    static func toggle(_ target: AnyObject?, _ action: Selector?) -> SettingsSwitch {
        let control = SettingsSwitch()
        control.target = target
        control.action = action
        return control
    }

    static func popup(_ titles: [String], _ target: AnyObject?, _ action: Selector?) -> SettingsPopUp {
        let control = SettingsPopUp(frame: .zero, pullsDown: false)
        control.addItems(withTitles: titles)
        control.target = target
        control.action = action
        return control
    }

    /// A choice among two to four short words, side by side.
    static func pills(_ titles: [String], _ target: AnyObject? = nil, _ action: Selector? = nil) -> SettingsPills {
        SettingsPills(labels: titles, trackingMode: .selectOne, target: target, action: action)
    }

    static func field(_ placeholder: String, short: Bool = false) -> NSTextField {
        let field = SettingsField(string: "")
        field.placeholderString = placeholder
        field.translatesAutoresizingMaskIntoConstraints = false
        field.widthAnchor.constraint(equalToConstant: short ? SettingsStyle.shortFieldWidth : SettingsStyle.fieldWidth).isActive = true
        return field
    }

    /// A whole number between `min` and `max`: a short field, − and +, and its unit after them.
    static func number(_ value: Int, min: Int, max: Int, step: Int = 1, unit: String = "", _ target: AnyObject? = nil, _ action: Selector? = nil) -> SettingsNumberField {
        let control = SettingsNumberField(min: min, max: max, step: step, unit: unit)
        control.intValue = Int32(value)
        control.target = target
        control.action = action
        return control
    }

    /// A pill button; primary filled in the accent's fill, danger in red text.
    static func button(_ title: String, role: SettingsButtonRole = .normal, _ target: AnyObject? = nil, _ action: Selector? = nil) -> NSButton {
        let button = SettingsButton(title: title, target: target, action: action)
        style(button, role: role)
        return button
    }

    static func style(_ button: NSButton, role: SettingsButtonRole) {
        if let own = button as? SettingsButton {
            own.role = role
        } else {
            // A button made elsewhere (the presentation) keeps the system bezel, in the accent.
            button.bezelStyle = .rounded
            button.controlSize = .regular
            if role == .primary { button.bezelColor = SettingsPalette.accent; button.keyEquivalent = "" }
        }
        if role == .danger { button.setAccessibilityHelp(L("Azione da confermare")) }
        button.identifier = NSUserInterfaceItemIdentifier("role-\(role)")
    }
}

/// Tiles of one width in rows holding as many as fit (at most `most`): three in a wide chat, fewer
/// in a narrow one, so a narrow chat is never pushed wider by them (final26, G-130). It takes the
/// width its container gives it, never less than one tile.
final class WrappingTiles: NSView {
    private let rows = NSStackView()
    private let tileWidth: CGFloat
    private let spacing: CGFloat
    private let most: Int
    private(set) var tiles: [NSView] = []
    /// The tiles per row now (0 before the first arrangement).
    private(set) var perRow = 0

    init(tileWidth: CGFloat, spacing: CGFloat, most: Int = 3) {
        self.tileWidth = tileWidth
        self.spacing = spacing
        self.most = most
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        rows.orientation = .vertical
        rows.alignment = .leading
        rows.spacing = spacing
        rows.translatesAutoresizingMaskIntoConstraints = false
        addSubview(rows)
        let wish = widthAnchor.constraint(equalToConstant: 10_000)
        wish.priority = .init(200)
        NSLayoutConstraint.activate([
            rows.topAnchor.constraint(equalTo: topAnchor), rows.bottomAnchor.constraint(equalTo: bottomAnchor),
            rows.leadingAnchor.constraint(equalTo: leadingAnchor), rows.trailingAnchor.constraint(lessThanOrEqualTo: trailingAnchor),
            widthAnchor.constraint(greaterThanOrEqualToConstant: tileWidth), wish,
        ])
    }

    required init?(coder: NSCoder) { nil }

    func set(_ tiles: [NSView]) {
        self.tiles = tiles
        perRow = 0
        arrange()
    }

    /// How many tiles a row `width` wide holds.
    func fits(_ width: CGFloat) -> Int {
        guard width > 0 else { return 1 }
        return max(1, min(most, Int((width + spacing) / (tileWidth + spacing))))
    }

    private func arrange() {
        let count = fits(bounds.width)
        guard count != perRow else { return }
        perRow = count
        rows.arrangedSubviews.forEach { $0.removeFromSuperview() }
        tiles.forEach { $0.removeFromSuperview() }
        for start in stride(from: 0, to: tiles.count, by: count) {
            let line = NSStackView(views: Array(tiles[start..<min(start + count, tiles.count)]))
            line.spacing = spacing
            line.alignment = .top
            rows.addArrangedSubview(line)
        }
    }

    override func layout() {
        super.layout()
        let before = perRow
        arrange()
        if perRow != before { needsLayout = true }
    }
}

// MARK: - Own controls

/// The surfaces of Impostazioni's controls: a quiet fill with a hairline edge, the accent when on.
enum SettingsControlPalette {
    static let fill = NSColor(name: nil) { $0.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? NSColor(white: 1, alpha: 0.08) : NSColor(white: 0, alpha: 0.045) }
    static let pressed = NSColor(name: nil) { $0.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? NSColor(white: 1, alpha: 0.14) : NSColor(white: 0, alpha: 0.09) }
    static let edge = NSColor(name: nil) { $0.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? NSColor(white: 1, alpha: 0.12) : NSColor(white: 0, alpha: 0.12) }
    static let off = NSColor(name: nil) { $0.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? NSColor(white: 1, alpha: 0.22) : NSColor(white: 0, alpha: 0.16) }
    static let height: CGFloat = 28
    static let font = NSFont.systemFont(ofSize: 13)

    /// The focus ring every own control draws: 2 pt of the accent, outside the shape.
    static func focus(_ view: NSView, _ path: NSBezierPath) {
        guard view.window?.firstResponder === view, view.window?.isKeyWindow == true else { return }
        SettingsPalette.accent.withAlphaComponent(0.55).setStroke()
        path.lineWidth = 2
        path.stroke()
    }
}

/// On/off: a pill with a round knob, the accent when on.
final class SettingsSwitch: NSControl {
    var state: NSControl.StateValue = .off { didSet { needsDisplay = true; setAccessibilityValue(state == .on ? 1 : 0) } }
    private var pressed = false { didSet { needsDisplay = true } }

    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        setAccessibilityElement(true)
        setAccessibilityRole(.checkBox)
        setAccessibilitySubrole(.switch)
    }

    required init?(coder: NSCoder) { nil }

    override var intrinsicContentSize: NSSize { NSSize(width: 38, height: 22) }
    override var acceptsFirstResponder: Bool { isEnabled }
    override var focusRingType: NSFocusRingType { get { .none } set {} }
    override var isEnabled: Bool { didSet { needsDisplay = true } }

    override func draw(_ dirtyRect: NSRect) {
        let track = NSRect(x: 0, y: (bounds.height - 22) / 2, width: 38, height: 22).insetBy(dx: 1, dy: 1)
        let path = NSBezierPath(roundedRect: track, xRadius: track.height / 2, yRadius: track.height / 2)
        NSGraphicsContext.saveGraphicsState()
        if !isEnabled { NSGraphicsContext.current?.cgContext.setAlpha(0.4) }
        (state == .on ? EarendelPalette.fill : SettingsControlPalette.off).setFill()
        path.fill()
        let side = track.height - 4
        let knob = NSRect(x: state == .on ? track.maxX - side - 2 : track.minX + 2, y: track.minY + 2, width: side, height: side)
        (state == .on ? EarendelPalette.onFill : NSColor.white).setFill()
        NSBezierPath(ovalIn: pressed ? knob.insetBy(dx: -1, dy: 0) : knob).fill()
        NSGraphicsContext.restoreGraphicsState()
        SettingsControlPalette.focus(self, NSBezierPath(roundedRect: track.insetBy(dx: -2, dy: -2), xRadius: track.height / 2 + 2, yRadius: track.height / 2 + 2))
    }

    /// A click or Space: on becomes off and back, then the action.
    func flip() {
        guard isEnabled else { return }
        state = state == .on ? .off : .on
        sendAction(action, to: target)
    }

    override func mouseDown(with event: NSEvent) { if isEnabled { pressed = true } }
    override func mouseUp(with event: NSEvent) {
        guard pressed else { return }
        pressed = false
        if bounds.contains(convert(event.locationInWindow, from: nil)) { flip() }
    }
    override func keyDown(with event: NSEvent) {
        if event.charactersIgnoringModifiers == " " { flip() } else { super.keyDown(with: event) }
    }
    override func becomeFirstResponder() -> Bool { needsDisplay = true; return true }
    override func resignFirstResponder() -> Bool { needsDisplay = true; return true }
    override func accessibilityPerformPress() -> Bool { flip(); return true }
}

/// A menu of choices: a pill with the chosen title and a small chevron. The menu itself is the
/// system's (the list that opens), the control is ours.
final class SettingsPopUp: NSPopUpButton {
    override init(frame: NSRect, pullsDown flag: Bool) {
        super.init(frame: frame, pullsDown: flag)
        isBordered = false
        font = SettingsControlPalette.font
        translatesAutoresizingMaskIntoConstraints = false
        heightAnchor.constraint(equalToConstant: SettingsControlPalette.height).isActive = true
    }

    required init?(coder: NSCoder) { nil }

    override var intrinsicContentSize: NSSize {
        let widest = itemTitles.map { ($0 as NSString).size(withAttributes: [.font: SettingsControlPalette.font]).width }.max() ?? 60
        return NSSize(width: min(SettingsStyle.controlColumn, max(96, ceil(widest) + 44)), height: SettingsControlPalette.height)
    }

    override func addItems(withTitles itemTitles: [String]) { super.addItems(withTitles: itemTitles); invalidateIntrinsicContentSize() }

    override func draw(_ dirtyRect: NSRect) {
        let shape = bounds.insetBy(dx: 1, dy: 1)
        let path = NSBezierPath(roundedRect: shape, xRadius: 7, yRadius: 7)
        NSGraphicsContext.saveGraphicsState()
        if !isEnabled { NSGraphicsContext.current?.cgContext.setAlpha(0.45) }
        (isHighlighted ? SettingsControlPalette.pressed : SettingsControlPalette.fill).setFill()
        path.fill()
        SettingsControlPalette.edge.setStroke()
        path.lineWidth = 1
        path.stroke()
        let title = NSAttributedString(string: (pullsDown ? itemTitles.first : titleOfSelectedItem) ?? "", attributes: [.font: SettingsControlPalette.font, .foregroundColor: SettingsPalette.text])
        let size = title.size()
        title.draw(with: NSRect(x: shape.minX + 10, y: shape.midY - size.height / 2, width: shape.width - 34, height: size.height),
                   options: [.usesLineFragmentOrigin, .truncatesLastVisibleLine])
        if let chevron = NSImage(systemSymbolName: "chevron.up.chevron.down", accessibilityDescription: nil)?
            .withSymbolConfiguration(.init(pointSize: 9, weight: .semibold)) {
            let tinted = NSImage(size: chevron.size, flipped: false) { rect in
                chevron.draw(in: rect)
                SettingsPalette.quiet.set()
                rect.fill(using: .sourceAtop)
                return true
            }
            tinted.draw(in: NSRect(x: shape.maxX - 12 - chevron.size.width, y: shape.midY - chevron.size.height / 2, width: chevron.size.width, height: chevron.size.height))
        }
        NSGraphicsContext.restoreGraphicsState()
        SettingsControlPalette.focus(self, NSBezierPath(roundedRect: shape.insetBy(dx: -1, dy: -1), xRadius: 8, yRadius: 8))
    }
}

/// Two to four short choices side by side: the chosen one is a raised pill with the accent's text.
final class SettingsPills: NSSegmentedControl {
    override init(frame: NSRect) {
        super.init(frame: frame)
        segmentStyle = .rounded
        font = SettingsControlPalette.font
        translatesAutoresizingMaskIntoConstraints = false
        heightAnchor.constraint(equalToConstant: SettingsControlPalette.height).isActive = true
    }

    convenience init(labels: [String], trackingMode: NSSegmentedControl.SwitchTracking, target: AnyObject?, action: Selector?) {
        self.init(frame: .zero)
        segmentCount = labels.count
        self.trackingMode = trackingMode
        self.target = target
        self.action = action
        let widest = labels.map { ($0 as NSString).size(withAttributes: [.font: SettingsControlPalette.font]).width }.max() ?? 40
        let each = min((SettingsStyle.controlColumn - 4) / CGFloat(max(1, labels.count)), ceil(widest) + 22)
        for (index, label) in labels.enumerated() {
            setLabel(label, forSegment: index)
            setWidth(each, forSegment: index)
        }
    }

    required init?(coder: NSCoder) { nil }

    override var intrinsicContentSize: NSSize {
        NSSize(width: (0..<segmentCount).reduce(4) { $0 + width(forSegment: $1) }, height: SettingsControlPalette.height)
    }

    /// The rectangle of one segment, as drawn.
    func rect(forSegment index: Int) -> NSRect {
        let inner = bounds.insetBy(dx: 2, dy: 2)
        let each = inner.width / CGFloat(max(1, segmentCount))
        return NSRect(x: inner.minX + CGFloat(index) * each, y: inner.minY, width: each, height: inner.height)
    }

    override func draw(_ dirtyRect: NSRect) {
        let shape = bounds.insetBy(dx: 1, dy: 1)
        let path = NSBezierPath(roundedRect: shape, xRadius: 8, yRadius: 8)
        NSGraphicsContext.saveGraphicsState()
        if !isEnabled { NSGraphicsContext.current?.cgContext.setAlpha(0.45) }
        SettingsControlPalette.fill.setFill()
        path.fill()
        SettingsControlPalette.edge.setStroke()
        path.lineWidth = 1
        path.stroke()
        for index in 0..<segmentCount {
            let cell = rect(forSegment: index)
            let chosen = isSelected(forSegment: index)
            if chosen {
                SettingsPalette.card.setFill()
                NSBezierPath(roundedRect: cell.insetBy(dx: 1, dy: 1), xRadius: 6, yRadius: 6).fill()
                SettingsControlPalette.edge.setStroke()
                NSBezierPath(roundedRect: cell.insetBy(dx: 1, dy: 1), xRadius: 6, yRadius: 6).stroke()
            }
            let title = NSAttributedString(string: label(forSegment: index) ?? "", attributes: [
                .font: NSFont.systemFont(ofSize: 13, weight: chosen ? .semibold : .regular),
                .foregroundColor: chosen ? SettingsPalette.accent : SettingsPalette.text,
            ])
            let size = title.size()
            title.draw(with: NSRect(x: cell.midX - min(size.width, cell.width - 8) / 2, y: cell.midY - size.height / 2, width: min(size.width, cell.width - 8), height: size.height),
                       options: [.usesLineFragmentOrigin, .truncatesLastVisibleLine])
        }
        NSGraphicsContext.restoreGraphicsState()
        SettingsControlPalette.focus(self, NSBezierPath(roundedRect: shape.insetBy(dx: -1, dy: -1), xRadius: 9, yRadius: 9))
    }

    /// A click picks the segment under it, as drawn (the cell's own widths may differ by a point).
    override func mouseDown(with event: NSEvent) {
        guard isEnabled else { return }
        let point = convert(event.locationInWindow, from: nil)
        guard let index = (0..<segmentCount).first(where: { rect(forSegment: $0).insetBy(dx: 0, dy: -4).contains(point) }) else { return }
        pick(index)
    }

    func pick(_ index: Int) {
        guard index != selectedSegment else { return }
        selectedSegment = index
        needsDisplay = true
        sendAction(action, to: target)
    }
}

/// A pill button: normal (quiet fill, text colour), primary (the accent's fill), danger (red text).
final class SettingsButton: NSButton {
    var role: SettingsButtonRole = .normal { didSet { needsDisplay = true } }
    /// A symbol before the title (↓ for a download); alone when the title is empty (the close ✕).
    var symbol: String? { didSet { invalidateIntrinsicContentSize(); needsDisplay = true } }

    override init(frame: NSRect) {
        super.init(frame: frame)
        isBordered = false
        font = SettingsControlPalette.font
        setButtonType(.momentaryPushIn)
        translatesAutoresizingMaskIntoConstraints = false
        heightAnchor.constraint(equalToConstant: SettingsControlPalette.height).isActive = true
    }

    convenience init(title: String, target: AnyObject?, action: Selector?) {
        self.init(frame: .zero)
        self.title = title
        self.target = target
        self.action = action
    }

    required init?(coder: NSCoder) { nil }

    override var intrinsicContentSize: NSSize {
        let width = (title as NSString).size(withAttributes: [.font: NSFont.systemFont(ofSize: 13, weight: .medium)]).width
        if symbol != nil, title.isEmpty { return NSSize(width: SettingsControlPalette.height, height: SettingsControlPalette.height) }
        return NSSize(width: ceil(width) + 28 + (symbol == nil ? 0 : symbolWidth + 6), height: SettingsControlPalette.height)
    }

    /// The symbol's own width at the button's size (a wide one, such as folder.badge.plus, needs more).
    private var symbolWidth: CGFloat {
        symbol.flatMap { NSImage(systemSymbolName: $0, accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: 12, weight: .medium))?.size.width }.map(ceil) ?? 0
    }

    override var title: String { didSet { invalidateIntrinsicContentSize(); needsDisplay = true } }

    private func drawSymbol(_ name: String, color: NSColor, at origin: NSPoint) -> CGFloat {
        guard let image = NSImage(systemSymbolName: name, accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: 12, weight: .medium)) else { return 0 }
        let tinted = NSImage(size: image.size, flipped: false) { rect in
            image.draw(in: rect)
            color.set()
            rect.fill(using: .sourceAtop)
            return true
        }
        tinted.draw(in: NSRect(x: origin.x, y: origin.y - image.size.height / 2, width: image.size.width, height: image.size.height))
        return image.size.width
    }

    override func draw(_ dirtyRect: NSRect) {
        let shape = bounds.insetBy(dx: 1, dy: 1)
        if role == .link, isHighlighted { NSGraphicsContext.current?.cgContext.setAlpha(0.6) }
        let path = NSBezierPath(roundedRect: shape, xRadius: shape.height / 2, yRadius: shape.height / 2)
        NSGraphicsContext.saveGraphicsState()
        if !isEnabled { NSGraphicsContext.current?.cgContext.setAlpha(0.45) }
        let pressed = isHighlighted
        switch role {
        case .link:
            break
        case .primary:
            EarendelPalette.fill.setFill()
            path.fill()
            if pressed { NSColor(white: 0, alpha: 0.15).setFill(); path.fill() }
        case .normal, .danger:
            (pressed ? SettingsControlPalette.pressed : SettingsControlPalette.fill).setFill()
            path.fill()
            SettingsControlPalette.edge.setStroke()
            path.lineWidth = 1
            path.stroke()
        }
        let color: NSColor = role == .primary ? EarendelPalette.onFill
            : role == .danger ? SettingsPalette.danger : role == .link ? SettingsPalette.accent : SettingsPalette.text
        let text = NSAttributedString(string: title, attributes: [.font: NSFont.systemFont(ofSize: 13, weight: .medium), .foregroundColor: color])
        let size = text.size()
        if let symbol, title.isEmpty {
            let width = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: 12, weight: .medium))?.size.width ?? 0
            _ = drawSymbol(symbol, color: color, at: NSPoint(x: shape.midX - width / 2, y: shape.midY))
        } else if let symbol {
            let start = shape.midX - (size.width + symbolWidth + 6) / 2
            _ = drawSymbol(symbol, color: color, at: NSPoint(x: start, y: shape.midY))
            text.draw(at: NSPoint(x: start + symbolWidth + 6, y: shape.midY - size.height / 2))
        } else {
            text.draw(at: NSPoint(x: shape.midX - size.width / 2, y: shape.midY - size.height / 2))
        }
        NSGraphicsContext.restoreGraphicsState()
        SettingsControlPalette.focus(self, NSBezierPath(roundedRect: shape.insetBy(dx: -1, dy: -1), xRadius: shape.height / 2 + 1, yRadius: shape.height / 2 + 1))
    }
}

/// A whole number: a short field you can type in, − and + pills beside it, then the unit. Typing
/// a value outside the bounds brings it back to the nearest one; every change sends the action.
final class SettingsNumberField: NSControl, NSTextFieldDelegate {
    let field = SettingsField(string: "")
    let minus = SettingsButton(title: "−", target: nil, action: nil)
    let plus = SettingsButton(title: "+", target: nil, action: nil)
    let unit: NSTextField
    let bounds_: ClosedRange<Int>
    let step: Int
    private var value = 0

    init(min: Int, max: Int, step: Int, unit: String) {
        bounds_ = min...Swift.max(min, max)
        self.step = Swift.max(1, step)
        self.unit = SettingsText.label(unit, font: SettingsStyle.rowDetail, color: SettingsPalette.quiet)
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        field.alignment = .right
        field.delegate = self
        field.widthAnchor.constraint(equalToConstant: 64).isActive = true
        for (button, sign) in [(minus, -1), (plus, 1)] {
            button.tag = sign
            button.target = self
            button.action = #selector(stepped(_:))
            button.widthAnchor.constraint(equalToConstant: 30).isActive = true
            button.setAccessibilityLabel(sign < 0 ? L("Diminuisci") : L("Aumenta"))
        }
        let row = NSStackView(views: [field, minus, plus, self.unit])
        row.spacing = 6
        row.translatesAutoresizingMaskIntoConstraints = false
        self.unit.isHidden = unit.isEmpty
        addSubview(row)
        NSLayoutConstraint.activate([
            row.leadingAnchor.constraint(equalTo: leadingAnchor), row.trailingAnchor.constraint(equalTo: trailingAnchor),
            row.topAnchor.constraint(equalTo: topAnchor), row.bottomAnchor.constraint(equalTo: bottomAnchor),
        ])
        setAccessibilityElement(false)
    }

    required init?(coder: NSCoder) { nil }

    override var intValue: Int32 {
        get { Int32(value) }
        set { show(Int(newValue)) }
    }

    override var isEnabled: Bool {
        didSet { [field, minus, plus].forEach { $0.isEnabled = isEnabled } }
    }

    private func show(_ number: Int) {
        value = Swift.min(bounds_.upperBound, Swift.max(bounds_.lowerBound, number))
        field.stringValue = String(value)
        minus.isEnabled = isEnabled && value > bounds_.lowerBound
        plus.isEnabled = isEnabled && value < bounds_.upperBound
    }

    /// A new value from − / + or the field: kept inside the bounds, then the action.
    func set(_ number: Int) {
        let before = value
        show(number)
        if value != before { sendAction(action, to: target) }
    }

    @objc private func stepped(_ sender: NSButton) { set(value + sender.tag * step) }

    func controlTextDidEndEditing(_ notification: Notification) {
        set(Int(field.stringValue.trimmingCharacters(in: .whitespaces)) ?? value)
        show(value)
    }
}

/// A text field with its own rounded fill and padding; the accent's edge while typing.
final class SettingsField: NSTextField {
    final class Cell: NSTextFieldCell {
        /// Focused before it has a size, the inset would be a negative rect, which AppKit traps on.
        func inset(_ rect: NSRect) -> NSRect {
            let inner = rect.insetBy(dx: 8, dy: 5)
            return inner.width > 0 && inner.height > 0 ? inner : rect
        }
        override func drawingRect(forBounds rect: NSRect) -> NSRect { super.drawingRect(forBounds: inset(rect)) }
        override func edit(withFrame rect: NSRect, in view: NSView, editor: NSText, delegate: Any?, event: NSEvent?) {
            super.edit(withFrame: inset(rect), in: view, editor: editor, delegate: delegate, event: event)
        }
        override func select(withFrame rect: NSRect, in view: NSView, editor: NSText, delegate: Any?, start: Int, length: Int) {
            super.select(withFrame: inset(rect), in: view, editor: editor, delegate: delegate, start: start, length: length)
        }
    }

    override class var cellClass: AnyClass? { get { Cell.self } set {} }

    convenience init(string: String) {
        self.init(frame: .zero)
        stringValue = string
        isEditable = true
        isSelectable = true
        isBezeled = false
        isBordered = false
        drawsBackground = false
        focusRingType = .none
        font = SettingsControlPalette.font
        textColor = SettingsPalette.text
        usesSingleLineMode = true
        cell?.isScrollable = true
        cell?.wraps = false
        heightAnchor.constraint(equalToConstant: SettingsControlPalette.height).isActive = true
    }

    override func draw(_ dirtyRect: NSRect) {
        let shape = bounds.insetBy(dx: 1, dy: 1)
        let path = NSBezierPath(roundedRect: shape, xRadius: 7, yRadius: 7)
        SettingsControlPalette.fill.setFill()
        path.fill()
        let editing = currentEditor() != nil
        (editing ? SettingsPalette.accent : SettingsControlPalette.edge).setStroke()
        path.lineWidth = editing ? 1.5 : 1
        path.stroke()
        super.draw(dirtyRect)
    }
}

/// Several lines of plain text (the terminal's variables): a scrolling text view inside the
/// controls' fill and edge, the accent's edge while typing, monospaced.
final class SettingsTextArea: NSView {
    let textView: NSTextView
    let scroll = NSScrollView()
    private var editing = false { didSet { needsDisplay = true } }
    private var observers: [NSObjectProtocol] = []

    init(_ textView: NSTextView = NSTextView(), width: CGFloat = SettingsStyle.fieldWidth, height: CGFloat = 72) {
        self.textView = textView
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        textView.isRichText = false
        textView.drawsBackground = false
        textView.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
        textView.textColor = SettingsPalette.text
        textView.insertionPointColor = SettingsPalette.accent
        textView.textContainerInset = NSSize(width: 4, height: 5)
        textView.autoresizingMask = [.width]
        scroll.documentView = textView
        scroll.drawsBackground = false
        scroll.borderType = .noBorder
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.translatesAutoresizingMaskIntoConstraints = false
        addSubview(scroll)
        NSLayoutConstraint.activate([
            widthAnchor.constraint(equalToConstant: width), heightAnchor.constraint(equalToConstant: height),
            scroll.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 3), scroll.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -3),
            scroll.topAnchor.constraint(equalTo: topAnchor, constant: 2), scroll.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -2),
        ])
        for (name, on) in [(NSText.didBeginEditingNotification, true), (NSText.didEndEditingNotification, false)] {
            observers.append(NotificationCenter.default.addObserver(forName: name, object: textView, queue: .main) { [weak self] _ in self?.editing = on })
        }
    }

    required init?(coder: NSCoder) { nil }

    deinit { observers.forEach(NotificationCenter.default.removeObserver) }

    override func draw(_ dirtyRect: NSRect) {
        let path = NSBezierPath(roundedRect: bounds.insetBy(dx: 0.5, dy: 0.5), xRadius: 7, yRadius: 7)
        SettingsControlPalette.fill.setFill()
        path.fill()
        (editing ? SettingsPalette.accent : SettingsControlPalette.edge).setStroke()
        path.lineWidth = editing ? 1.5 : 1
        path.stroke()
    }
}

/// On/off with its words beside it (a list of things to allow, one per line): a small switch, then
/// the title. An NSButton of the switch type underneath, so `state`, `title`, target and action are
/// AppKit's; only the look is ours (no macOS checkbox in Impostazioni).
final class SettingsLabeledSwitch: NSButton {
    convenience init(title: String, target: AnyObject?, action: Selector?) {
        self.init(frame: .zero)
        setButtonType(.switch)
        self.title = title
        self.target = target
        self.action = action
        isBordered = false
        font = .systemFont(ofSize: 12)
        translatesAutoresizingMaskIntoConstraints = false
    }

    override var intrinsicContentSize: NSSize {
        let width = (title as NSString).size(withAttributes: [.font: NSFont.systemFont(ofSize: 12)]).width
        return NSSize(width: ceil(width) + 38, height: 20)
    }

    override var title: String { didSet { invalidateIntrinsicContentSize(); needsDisplay = true } }

    override func draw(_ dirtyRect: NSRect) {
        NSGraphicsContext.saveGraphicsState()
        if !isEnabled { NSGraphicsContext.current?.cgContext.setAlpha(0.4) }
        let track = NSRect(x: 1, y: (bounds.height - 16) / 2, width: 28, height: 16)
        let on = state == .on
        (on ? EarendelPalette.fill : SettingsControlPalette.off).setFill()
        NSBezierPath(roundedRect: track, xRadius: 8, yRadius: 8).fill()
        (on ? EarendelPalette.onFill : NSColor.white).setFill()
        NSBezierPath(ovalIn: NSRect(x: on ? track.maxX - 14 : track.minX + 2, y: track.minY + 2, width: 12, height: 12)).fill()
        let text = NSAttributedString(string: title, attributes: [.font: NSFont.systemFont(ofSize: 12), .foregroundColor: SettingsPalette.text])
        let size = text.size()
        text.draw(at: NSPoint(x: track.maxX + 8, y: bounds.midY - size.height / 2))
        NSGraphicsContext.restoreGraphicsState()
        SettingsControlPalette.focus(self, NSBezierPath(roundedRect: track.insetBy(dx: -2, dy: -2), xRadius: 10, yRadius: 10))
    }
}

/// A field for a secret (a token): typed text shows as dots, the look of SettingsField.
final class SettingsSecureField: NSSecureTextField {
    final class Cell: NSSecureTextFieldCell {
        func inset(_ rect: NSRect) -> NSRect { rect.insetBy(dx: 8, dy: 5) }
        override func drawingRect(forBounds rect: NSRect) -> NSRect { super.drawingRect(forBounds: inset(rect)) }
        override func edit(withFrame rect: NSRect, in view: NSView, editor: NSText, delegate: Any?, event: NSEvent?) {
            super.edit(withFrame: inset(rect), in: view, editor: editor, delegate: delegate, event: event)
        }
        override func select(withFrame rect: NSRect, in view: NSView, editor: NSText, delegate: Any?, start: Int, length: Int) {
            super.select(withFrame: inset(rect), in: view, editor: editor, delegate: delegate, start: start, length: length)
        }
    }

    override class var cellClass: AnyClass? { get { Cell.self } set {} }

    override init(frame: NSRect) {
        super.init(frame: frame)
        isBezeled = false
        isBordered = false
        drawsBackground = false
        focusRingType = .none
        font = SettingsControlPalette.font
        textColor = SettingsPalette.text
        cell?.isScrollable = true
        heightAnchor.constraint(equalToConstant: SettingsControlPalette.height).isActive = true
    }

    required init?(coder: NSCoder) { nil }

    override func draw(_ dirtyRect: NSRect) {
        let shape = bounds.insetBy(dx: 1, dy: 1)
        let path = NSBezierPath(roundedRect: shape, xRadius: 7, yRadius: 7)
        SettingsControlPalette.fill.setFill()
        path.fill()
        let editing = currentEditor() != nil
        (editing ? SettingsPalette.accent : SettingsControlPalette.edge).setStroke()
        path.lineWidth = editing ? 1.5 : 1
        path.stroke()
        super.draw(dirtyRect)
    }
}
