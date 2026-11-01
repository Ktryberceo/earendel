import Cocoa

/// The parts every section of Impostazioni is built from (rules: docs/ui-settings.md). A section
/// never sets a font, a colour or a spacing itself: it makes pages, groups and rows from here.

// MARK: - Measures and colours

enum SettingsStyle {
    static let sidebarWidth: CGFloat = 232
    static let pageInset: CGFloat = 32
    static let contentWidth: CGFloat = 640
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
    /// Impostazioni's fixed content size.
    static let windowSize = NSSize(width: 920, height: 640)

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

enum SettingsButtonRole { case normal, primary, danger }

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
        if role == .danger { button.setAccessibilityHelp("Azione da confermare") }
        button.identifier = NSUserInterfaceItemIdentifier("role-\(role)")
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
        let title = NSAttributedString(string: titleOfSelectedItem ?? "", attributes: [.font: SettingsControlPalette.font, .foregroundColor: SettingsPalette.text])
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
        return NSSize(width: ceil(width) + 28, height: SettingsControlPalette.height)
    }

    override var title: String { didSet { invalidateIntrinsicContentSize(); needsDisplay = true } }

    override func draw(_ dirtyRect: NSRect) {
        let shape = bounds.insetBy(dx: 1, dy: 1)
        let path = NSBezierPath(roundedRect: shape, xRadius: shape.height / 2, yRadius: shape.height / 2)
        NSGraphicsContext.saveGraphicsState()
        if !isEnabled { NSGraphicsContext.current?.cgContext.setAlpha(0.45) }
        let pressed = isHighlighted
        switch role {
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
            : role == .danger ? SettingsPalette.danger : SettingsPalette.text
        let text = NSAttributedString(string: title, attributes: [.font: NSFont.systemFont(ofSize: 13, weight: .medium), .foregroundColor: color])
        let size = text.size()
        text.draw(at: NSPoint(x: shape.midX - size.width / 2, y: shape.midY - size.height / 2))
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
            button.setAccessibilityLabel(sign < 0 ? "Diminuisci" : "Aumenta")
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

/// Dangerous actions ask first: one sentence on the consequence and a red button named for it.
enum SettingsConfirm {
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
        let go = alert.addButton(withTitle: action)
        go.hasDestructiveAction = true
        alert.addButton(withTitle: "Annulla").keyEquivalent = "\u{1b}"
        guard let window else {
            if alert.runModal() == .alertFirstButtonReturn { run() }
            return
        }
        alert.beginSheetModal(for: window) { if $0 == .alertFirstButtonReturn { run() } }
    }
}

// MARK: - Rows, groups, pages

/// One setting: title and description on the left, its control on the right.
final class SettingsRow: NSView {
    let item: SettingsItem?
    let titleLabel: NSTextField
    let detailLabel: NSTextField
    let control: NSView?
    /// Holds title and description centred; a row with a wide view below its words (the theme
    /// gallery) turns it off and pins the words to the top.
    private(set) var centering: NSLayoutConstraint!
    private var flashing = false { didSet { needsDisplay = true } }

    convenience init(_ id: String, control: NSView?) {
        let item = settingsItem(id)
        self.init(title: item.title, detail: item.detail, control: control, item: item)
    }

    init(title: String, detail: String, control: NSView?, item: SettingsItem? = nil, icon: String? = nil, tint: NSColor? = nil) {
        self.item = item
        self.control = control
        titleLabel = SettingsText.label(title, font: SettingsStyle.rowTitle, color: SettingsPalette.text, wraps: true)
        detailLabel = SettingsText.label(detail, font: SettingsStyle.rowDetail, color: SettingsPalette.quiet, wraps: true)
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        identifier = item.map { NSUserInterfaceItemIdentifier($0.id) }
        let words = NSStackView(views: [titleLabel, detailLabel])
        words.orientation = .vertical
        words.alignment = .leading
        words.spacing = 2
        words.translatesAutoresizingMaskIntoConstraints = false
        detailLabel.isHidden = detail.isEmpty
        var leading = leadingAnchor
        var leadingGap = SettingsStyle.rowInset.left
        if let icon {
            let mark = NSImageView(image: NSImage(systemSymbolName: icon, accessibilityDescription: nil) ?? NSImage())
            mark.symbolConfiguration = .init(pointSize: 14, weight: .regular)
            mark.contentTintColor = tint ?? SettingsPalette.quiet
            mark.translatesAutoresizingMaskIntoConstraints = false
            addSubview(mark)
            NSLayoutConstraint.activate([
                mark.leadingAnchor.constraint(equalTo: leadingAnchor, constant: SettingsStyle.rowInset.left),
                mark.centerYAnchor.constraint(equalTo: centerYAnchor),
                mark.widthAnchor.constraint(equalToConstant: 18),
            ])
            leading = mark.trailingAnchor
            leadingGap = 10
        }
        addSubview(words)
        var constraints = [
            heightAnchor.constraint(greaterThanOrEqualToConstant: SettingsStyle.rowMinHeight),
            words.leadingAnchor.constraint(equalTo: leading, constant: leadingGap),
            words.topAnchor.constraint(greaterThanOrEqualTo: topAnchor, constant: SettingsStyle.rowInset.top),
            words.bottomAnchor.constraint(lessThanOrEqualTo: bottomAnchor, constant: -SettingsStyle.rowInset.bottom),
        ]
        centering = words.centerYAnchor.constraint(equalTo: centerYAnchor)
        constraints.append(centering)
        if let control {
            control.translatesAutoresizingMaskIntoConstraints = false
            control.setContentHuggingPriority(.required, for: .horizontal)
            control.setContentCompressionResistancePriority(.required, for: .horizontal)
            addSubview(control)
            constraints += [
                control.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -SettingsStyle.rowInset.right),
                control.centerYAnchor.constraint(equalTo: centerYAnchor),
                control.topAnchor.constraint(greaterThanOrEqualTo: topAnchor, constant: SettingsStyle.rowInset.top),
                control.bottomAnchor.constraint(lessThanOrEqualTo: bottomAnchor, constant: -SettingsStyle.rowInset.bottom),
                words.trailingAnchor.constraint(lessThanOrEqualTo: control.leadingAnchor, constant: -SettingsStyle.controlGap),
                // The fixed column: every row's words stop at the same place, whatever its control.
                words.trailingAnchor.constraint(lessThanOrEqualTo: trailingAnchor,
                                                constant: -(SettingsStyle.rowInset.right + SettingsStyle.controlColumn + SettingsStyle.controlGap)),
                wide(words.trailingAnchor.constraint(equalTo: trailingAnchor,
                                                     constant: -(SettingsStyle.rowInset.right + SettingsStyle.controlColumn + SettingsStyle.controlGap))),
            ]
            control.setAccessibilityLabel(title)
        } else {
            constraints.append(words.trailingAnchor.constraint(lessThanOrEqualTo: trailingAnchor, constant: -SettingsStyle.rowInset.right))
            constraints.append(wide(words.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -SettingsStyle.rowInset.right)))
        }
        // The words use their whole width, so they wrap at the column, not where a label shrank to.
        constraints += [titleLabel.widthAnchor.constraint(equalTo: words.widthAnchor), detailLabel.widthAnchor.constraint(equalTo: words.widthAnchor)]
        NSLayoutConstraint.activate(constraints)
        setAccessibilityElement(false)
    }

    required init?(coder: NSCoder) { nil }

    /// Wrapping labels keep the width they were first measured at; give them the words' real width.
    override func layout() {
        super.layout()
        let width = titleLabel.superview?.frame.width ?? 0
        for label in [titleLabel, detailLabel] where width > 0 && abs(label.preferredMaxLayoutWidth - width) > 0.5 {
            label.preferredMaxLayoutWidth = width
            needsLayout = true
        }
    }

    /// Just below required: a control wider than the column narrows the words instead.
    private func wide(_ constraint: NSLayoutConstraint) -> NSLayoutConstraint {
        constraint.priority = NSLayoutConstraint.Priority(990)
        return constraint
    }

    /// A message after an action, in the description's place (errors in orange).
    func say(_ text: String, problem: Bool = false) {
        detailLabel.stringValue = text.isEmpty ? (item?.detail ?? "") : text
        detailLabel.textColor = problem ? SettingsPalette.warning : SettingsPalette.quiet
        detailLabel.isHidden = detailLabel.stringValue.isEmpty
    }

    /// Search landed here: a short wash of the selection colour.
    func flash() {
        flashing = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.2) { [weak self] in self?.flashing = false }
    }

    var isFlashing: Bool { flashing }

    override func draw(_ dirtyRect: NSRect) {
        guard flashing else { return }
        SettingsPalette.selection.setFill()
        bounds.fill()
    }
}

/// An empty or error state: an icon and the sentence that says what to do.
func settingsState(_ text: String, problem: Bool = false) -> SettingsRow {
    SettingsRow(title: text, detail: "", control: nil, icon: problem ? "exclamationmark.triangle" : "info.circle",
                tint: problem ? SettingsPalette.warning : SettingsPalette.quiet)
}

/// The card that holds a group's rows, with hairlines between them.
final class SettingsCard: NSView {
    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        translatesAutoresizingMaskIntoConstraints = false
    }

    required init?(coder: NSCoder) { nil }

    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() {
        effectiveAppearance.performAsCurrentDrawingAppearance {
            layer?.backgroundColor = SettingsPalette.card.cgColor
            layer?.borderColor = SettingsPalette.edge.cgColor
            layer?.borderWidth = 1
            layer?.cornerRadius = SettingsStyle.cornerRadius
        }
    }
}

/// A hairline between two rows, inset from the left.
final class SettingsSeparator: NSView {
    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        heightAnchor.constraint(equalToConstant: 1).isActive = true
    }

    required init?(coder: NSCoder) { nil }

    override func draw(_ dirtyRect: NSRect) {
        SettingsPalette.separator.setFill()
        NSRect(x: SettingsStyle.separatorInset, y: 0, width: bounds.width - SettingsStyle.separatorInset, height: 1).fill()
    }
}

/// A group: its header, the rows in a card, an optional footnote. `views` may hold rows or any
/// view that brings its own layout (the avatar previews).
final class SettingsGroup: NSStackView {
    let title: String
    let card = SettingsCard()
    let rows: [NSView]
    private(set) var header: NSTextField!
    private(set) var footnote: NSTextField?

    init(_ title: String, footnote: String? = nil, _ rows: [NSView]) {
        self.title = title
        self.rows = rows
        super.init(frame: .zero)
        orientation = .vertical
        alignment = .leading
        spacing = 8
        translatesAutoresizingMaskIntoConstraints = false
        header = SettingsText.header(title)
        let column = NSStackView()
        column.orientation = .vertical
        column.alignment = .leading
        column.spacing = 0
        column.translatesAutoresizingMaskIntoConstraints = false
        for (index, row) in rows.enumerated() {
            if index > 0 {
                let line = SettingsSeparator()
                column.addArrangedSubview(line)
                line.widthAnchor.constraint(equalTo: column.widthAnchor).isActive = true
            }
            column.addArrangedSubview(row)
            row.widthAnchor.constraint(equalTo: column.widthAnchor).isActive = true
        }
        card.addSubview(column)
        NSLayoutConstraint.activate([
            column.topAnchor.constraint(equalTo: card.topAnchor),
            column.bottomAnchor.constraint(equalTo: card.bottomAnchor),
            column.leadingAnchor.constraint(equalTo: card.leadingAnchor),
            column.trailingAnchor.constraint(equalTo: card.trailingAnchor),
        ])
        addArrangedSubview(header)
        addArrangedSubview(card)
        card.widthAnchor.constraint(equalTo: widthAnchor).isActive = true
        if let footnote {
            let note = SettingsText.label(footnote, font: SettingsStyle.rowDetail, color: SettingsPalette.quiet, wraps: true)
            self.footnote = note
            addArrangedSubview(note)
            note.widthAnchor.constraint(lessThanOrEqualTo: widthAnchor).isActive = true
        }
        setAccessibilityElement(true)
        setAccessibilityRole(.group)
        setAccessibilityLabel(title)
    }

    required init?(coder: NSCoder) { nil }
}

private final class SettingsFlipped: NSView {
    override var isFlipped: Bool { true }
}

/// A page: its title and summary, then groups, in a scroll view, at most 640 pt wide.
final class SettingsPageView: NSScrollView {
    let stack = NSStackView()
    fileprivate(set) var groups: [SettingsGroup] = []

    init(title: String, summary: String, groups: [SettingsGroup]) {
        super.init(frame: .zero)
        self.groups = groups
        translatesAutoresizingMaskIntoConstraints = false
        drawsBackground = false
        hasVerticalScroller = true
        autohidesScrollers = true
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = SettingsStyle.groupSpacing
        stack.translatesAutoresizingMaskIntoConstraints = false
        let heading = SettingsText.label(title, font: SettingsStyle.pageTitle, color: SettingsPalette.text)
        let about = SettingsText.label(summary, font: SettingsStyle.pageSummary, color: SettingsPalette.quiet, wraps: true)
        let top = NSStackView(views: [heading, about])
        top.orientation = .vertical
        top.alignment = .leading
        top.spacing = 4
        stack.addArrangedSubview(top)
        for group in groups {
            stack.addArrangedSubview(group)
            group.widthAnchor.constraint(equalTo: stack.widthAnchor).isActive = true
        }
        let document = SettingsFlipped()
        document.translatesAutoresizingMaskIntoConstraints = false
        document.addSubview(stack)
        documentView = document
        // A wish, below windowSizeStayPut: a narrow window narrows the page instead of growing.
        let width = stack.widthAnchor.constraint(equalToConstant: SettingsStyle.contentWidth)
        width.priority = .wish
        NSLayoutConstraint.activate([
            document.widthAnchor.constraint(equalTo: contentView.widthAnchor),
            stack.topAnchor.constraint(equalTo: document.topAnchor, constant: 12),
            stack.bottomAnchor.constraint(equalTo: document.bottomAnchor, constant: -SettingsStyle.pageInset),
            stack.leadingAnchor.constraint(equalTo: document.leadingAnchor, constant: SettingsStyle.pageInset),
            stack.trailingAnchor.constraint(lessThanOrEqualTo: document.trailingAnchor, constant: -SettingsStyle.pageInset),
            width,
            about.widthAnchor.constraint(lessThanOrEqualTo: stack.widthAnchor),
        ])
    }

    required init?(coder: NSCoder) { nil }

    /// One page per subsection (docs/ui-settings.md: no long pages). The page's blocks, in order: a
    /// group, or a slot whose first view is a group or whose identifier names its subsection (a list
    /// filled later). A block named for a subsection starts that subsection's page; another stays on
    /// the page before it. The subsection's name becomes the page's title, so its group header hides.
    /// Nil when a subsection has no block.
    func split(_ subsections: [String], summary: String) -> [SettingsPageView]? {
        func name(_ block: NSView) -> String? {
            if let group = block as? SettingsGroup { return group.title }
            if let first = (block as? NSStackView)?.arrangedSubviews.first as? SettingsGroup { return first.title }
            return block.identifier?.rawValue
        }
        let blocks = Array(stack.arrangedSubviews.dropFirst())
        guard subsections.count > 1, blocks.first.flatMap(name) == subsections.first else { return nil }
        var buckets: [[NSView]] = []
        for block in blocks {
            if let title = name(block), subsections.contains(title), !buckets.contains(where: { name($0[0]) == title }) {
                buckets.append([block])
            } else if !buckets.isEmpty {
                buckets[buckets.count - 1].append(block)
            }
        }
        guard buckets.compactMap({ name($0[0]) }) == subsections else { return nil }
        for block in blocks { stack.removeArrangedSubview(block); block.removeFromSuperview() }
        return buckets.map { bucket in
            let first = bucket[0] as? SettingsGroup
            first?.header.isHidden = true
            // The group's footnote, when it has one, says what this page is for: it moves under the title.
            let line = first?.footnote?.stringValue ?? summary
            first?.footnote?.isHidden = true
            let page = SettingsPageView(title: name(bucket[0]) ?? "", summary: line, groups: [])
            for block in bucket {
                page.stack.addArrangedSubview(block)
                block.widthAnchor.constraint(equalTo: page.stack.widthAnchor).isActive = true
                if let group = block as? SettingsGroup { page.groups.append(group) }
            }
            return page
        }
    }

    /// Scrolls so `view` (a group or a row) is at the top.
    func reveal(_ view: NSView) {
        guard let document = documentView else { return }
        layoutSubtreeIfNeeded()
        let frame = view.convert(view.bounds, to: document)
        contentView.scroll(to: NSPoint(x: 0, y: max(0, min(frame.minY - 12, document.bounds.height - contentView.bounds.height))))
        reflectScrolledClipView(contentView)
    }

    /// The row with this id on the page.
    func row(_ id: String) -> SettingsRow? {
        func find(_ view: NSView) -> SettingsRow? {
            if let row = view as? SettingsRow, row.identifier?.rawValue == id { return row }
            for child in view.subviews { if let hit = find(child) { return hit } }
            return nil
        }
        return documentView.flatMap(find)
    }
}

// MARK: - Breadcrumb

/// "Impostazioni › Modelli › Nel cloud": earlier parts are quiet links, the last one is text.
final class SettingsBreadcrumb: NSStackView {
    /// The part clicked: 0 Impostazioni, 1 the section.
    var onPick: ((Int) -> Void)?
    private(set) var parts: [String] = []

    init() {
        super.init(frame: .zero)
        orientation = .horizontal
        spacing = 6
        translatesAutoresizingMaskIntoConstraints = false
        setAccessibilityElement(true)
        setAccessibilityRole(.group)
        setAccessibilityLabel("Percorso")
    }

    required init?(coder: NSCoder) { nil }

    func show(_ parts: [String]) {
        self.parts = parts
        arrangedSubviews.forEach { $0.removeFromSuperview() }
        for (index, part) in parts.enumerated() {
            if index > 0 { addArrangedSubview(SettingsText.label("›", font: SettingsStyle.crumb, color: SettingsPalette.quiet)) }
            if index == parts.count - 1 {
                addArrangedSubview(SettingsText.label(part, font: SettingsStyle.crumb, color: SettingsPalette.text))
            } else {
                let link = NSButton(title: part, target: self, action: #selector(picked(_:)))
                link.isBordered = false
                link.tag = index
                link.attributedTitle = NSAttributedString(string: part, attributes: [.font: SettingsStyle.crumb, .foregroundColor: SettingsPalette.quiet])
                addArrangedSubview(link)
            }
        }
        setAccessibilityValue(parts.joined(separator: " › "))
    }

    var text: String { parts.joined(separator: " › ") }

    @objc private func picked(_ sender: NSButton) { onPick?(sender.tag) }
}

// MARK: - Sidebar rows

/// A section or a subsection in the left column; a section shows a chevron, open or closed.
final class SettingsNavRow: NSControl {
    let section: SettingsSection
    let sub: Int?
    let icon = NSImageView()
    let title: NSTextField
    let detail: NSTextField
    private let chevron = NSImageView()
    var selected = false { didSet { restyle() } }
    var expanded = false { didSet { restyle() } }
    private var hovered = false { didSet { needsDisplay = true } }

    /// A section (`sub` nil), a subsection, or a search result (`place` set: its section › subsection below).
    init(section: SettingsSection, sub: Int?, title text: String, place: String? = nil) {
        self.section = section
        self.sub = sub
        title = SettingsText.label(text, font: .systemFont(ofSize: 13), color: SettingsPalette.text)
        detail = SettingsText.label(place ?? "", font: .systemFont(ofSize: 11), color: SettingsPalette.quiet)
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        title.lineBreakMode = .byTruncatingTail
        detail.lineBreakMode = .byTruncatingTail
        title.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        let isSection = sub == nil && place == nil
        icon.image = NSImage(systemSymbolName: place != nil ? "magnifyingglass" : section.symbol, accessibilityDescription: nil)
        icon.symbolConfiguration = .init(pointSize: 13, weight: .regular)
        icon.contentTintColor = SettingsPalette.accent
        icon.isHidden = !isSection && place == nil
        chevron.symbolConfiguration = .init(pointSize: 9, weight: .semibold)
        chevron.contentTintColor = SettingsPalette.quiet
        chevron.isHidden = !(isSection && section.subsections.count > 1)
        let words = NSStackView(views: [title, detail])
        words.orientation = .vertical
        words.alignment = .leading
        words.spacing = 0
        detail.isHidden = place == nil
        [icon, words, chevron].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; addSubview($0) }
        let indent: CGFloat = isSection || place != nil ? 10 : 38
        NSLayoutConstraint.activate([
            heightAnchor.constraint(equalToConstant: place != nil ? 40 : (isSection ? 32 : 28)),
            icon.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 10),
            icon.centerYAnchor.constraint(equalTo: centerYAnchor),
            icon.widthAnchor.constraint(equalToConstant: 18),
            words.leadingAnchor.constraint(equalTo: leadingAnchor, constant: indent + (icon.isHidden ? 0 : 26)),
            words.centerYAnchor.constraint(equalTo: centerYAnchor),
            words.trailingAnchor.constraint(lessThanOrEqualTo: chevron.leadingAnchor, constant: -6),
            chevron.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -10),
            chevron.centerYAnchor.constraint(equalTo: centerYAnchor),
            chevron.widthAnchor.constraint(equalToConstant: 10),
        ])
        setAccessibilityElement(true)
        setAccessibilityRole(.button)
        setAccessibilityLabel(place.map { "\(text), \($0)" } ?? text)
        restyle()
    }

    required init?(coder: NSCoder) { nil }

    private func restyle() {
        title.font = .systemFont(ofSize: sub == nil ? 13 : 12.5, weight: selected ? .semibold : .regular)
        title.textColor = sub != nil && !selected ? SettingsPalette.quiet : SettingsPalette.text
        chevron.image = NSImage(systemSymbolName: expanded ? "chevron.down" : "chevron.right", accessibilityDescription: nil)
        setAccessibilitySelected(selected)
        if !chevron.isHidden { setAccessibilityValue(expanded ? "aperta" : "chiusa") }
        needsDisplay = true
    }

    override func draw(_ dirtyRect: NSRect) {
        guard selected || hovered else { return }
        (selected ? SettingsPalette.selection : SettingsPalette.hover).setFill()
        NSBezierPath(roundedRect: bounds, xRadius: 7, yRadius: 7).fill()
    }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        trackingAreas.forEach(removeTrackingArea)
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeInActiveApp, .inVisibleRect], owner: self))
    }

    override func mouseEntered(with event: NSEvent) { hovered = true }
    override func mouseExited(with event: NSEvent) { hovered = false }
    override func mouseDown(with event: NSEvent) { performClick(nil) }
    override func performClick(_ sender: Any?) { sendAction(action, to: target) }
    override func accessibilityPerformPress() -> Bool { performClick(nil); return true }
}

/// A coloured surface: the sidebar's or the page's.
final class SettingsSurface: NSView {
    let color: NSColor
    init(_ color: NSColor) {
        self.color = color
        super.init(frame: .zero)
        wantsLayer = true
        translatesAutoresizingMaskIntoConstraints = false
    }

    required init?(coder: NSCoder) { nil }

    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() {
        effectiveAppearance.performAsCurrentDrawingAppearance { layer?.backgroundColor = color.cgColor }
    }
}

// MARK: - Aspetto's preview

/// Impostazioni › Aspetto's live preview: a slice of the sidebar, one of Arc's messages with a
/// link, a code block and a filled button, drawn with the choices on the page (theme through the
/// window's appearance, accent, fonts, sizes, line spacing, density, message width).
final class AppearancePreview: NSView {
    var settings = AppearanceSettings() { didSet { needsDisplay = true } }
    static let height: CGFloat = 240

    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        heightAnchor.constraint(equalToConstant: Self.height).isActive = true
        setAccessibilityElement(true)
        setAccessibilityRole(.image)
        setAccessibilityLabel("Anteprima dell’aspetto")
    }

    required init?(coder: NSCoder) { nil }

    override var isFlipped: Bool { true }

    /// What the preview says; the check reads it.
    static let sessions = ["Analisi del log di build", "Driver UART in Rust", "Rete per le cifre"]
    static let message = "Ho letto il progetto e i test passano. Il problema è nel buffer circolare: ecco la correzione, poi puoi aprire il diff."
    static let code = "fn push(&mut self, byte: u8) {\n    self.buf[self.head] = byte;\n    self.head = (self.head + 1) % N;\n}"

    override func draw(_ dirtyRect: NSRect) {
        let dark = effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
        let resolved = EarendelLook.resolve(theme: settings.palette, accent: settings.accent, dark: dark)
        let theme = settings.palette.colors(dark: dark)
        let accent = EarendelPalette.rgb(resolved.accent)
        let scale = CGFloat(settings.interfaceScale) / 100
        let textScale = scale * CGFloat(settings.chatText) / 100
        let page = EarendelPalette.rgb(theme.page)
        let side = EarendelPalette.rgb(theme.side)
        let text = EarendelPalette.rgb(theme.text)
        let quiet = EarendelPalette.rgb(theme.muted)
        let frame = NSBezierPath(roundedRect: bounds.insetBy(dx: 0.5, dy: 0.5), xRadius: 8, yRadius: 8)
        page.setFill()
        frame.fill()
        NSGraphicsContext.saveGraphicsState()
        frame.addClip()

        // The sidebar: three sessions, the first selected in the accent's wash.
        let sidebarWidth = min(170, bounds.width * 0.3)
        side.setFill()
        NSRect(x: 0, y: 0, width: sidebarWidth, height: bounds.height).fill()
        let rowFont = settings.font.font((13 * scale).rounded(), .regular)
        let padding: CGFloat = settings.density == .compact ? 4 : 8
        var y: CGFloat = 12
        for (index, title) in Self.sessions.enumerated() {
            let height = ceil(rowFont.ascender - rowFont.descender + rowFont.leading) + padding * 2
            if index == 0 {
                accent.withAlphaComponent(dark ? 0.2 : 0.14).setFill()
                NSBezierPath(roundedRect: NSRect(x: 6, y: y, width: sidebarWidth - 12, height: height), xRadius: 6, yRadius: 6).fill()
            }
            let line = NSAttributedString(string: title, attributes: [.font: rowFont, .foregroundColor: index == 0 ? text : quiet])
            line.draw(with: NSRect(x: 16, y: y + padding, width: sidebarWidth - 26, height: height - padding * 2),
                      options: [.usesLineFragmentOrigin, .truncatesLastVisibleLine])
            y += height + (settings.density == .compact ? 1 : 3)
        }

        // The chat: Arc's message at the chosen width, its line spacing and a link in the accent.
        let area = NSRect(x: sidebarWidth + 18, y: 14, width: bounds.width - sidebarWidth - 36, height: bounds.height - 28)
        let width = area.width * (settings.chatWidth == .narrow ? 0.66 : settings.chatWidth == .medium ? 0.84 : 1)
        let bodyFont = settings.font.font((13 * textScale).rounded(), .regular)
        let paragraph = NSMutableParagraphStyle()
        paragraph.lineHeightMultiple = settings.lineSpacing.value / 1.25
        let body = NSMutableAttributedString(string: Self.message, attributes: [.font: bodyFont, .foregroundColor: text, .paragraphStyle: paragraph])
        if let link = Self.message.range(of: "aprire il diff") {
            body.addAttributes([.foregroundColor: accent, .underlineStyle: NSUnderlineStyle.single.rawValue], range: NSRange(link, in: Self.message))
        }
        let bodyRect = body.boundingRect(with: NSSize(width: width, height: area.height), options: [.usesLineFragmentOrigin])
        body.draw(with: NSRect(x: area.minX, y: area.minY, width: width, height: ceil(bodyRect.height)), options: [.usesLineFragmentOrigin])

        // The code block in the code font and size.
        let codeFont = settings.codeFont.font(CGFloat(settings.codeSize) * 0.9 * scale)
        let code = NSAttributedString(string: Self.code, attributes: [.font: codeFont, .foregroundColor: text])
        let codeTop = area.minY + ceil(bodyRect.height) + (settings.density == .compact ? 8 : 12)
        let codeHeight = min(area.maxY - codeTop - 34, ceil(code.boundingRect(with: NSSize(width: width - 20, height: 400), options: [.usesLineFragmentOrigin]).height) + 16)
        if codeHeight > 20 {
            let box = NSRect(x: area.minX, y: codeTop, width: width, height: codeHeight)
            (dark ? NSColor(white: 1, alpha: 0.06) : NSColor(white: 0, alpha: 0.045)).setFill()
            NSBezierPath(roundedRect: box, xRadius: settings.density == .compact ? 5 : 8, yRadius: settings.density == .compact ? 5 : 8).fill()
            NSGraphicsContext.saveGraphicsState()
            NSBezierPath(rect: box.insetBy(dx: 10, dy: 8)).addClip()
            code.draw(with: box.insetBy(dx: 10, dy: 8), options: [.usesLineFragmentOrigin])
            NSGraphicsContext.restoreGraphicsState()
        }

        // A filled button, as the composer's Invia.
        let buttonFont = settings.font.font((12 * scale).rounded(), .medium)
        let label = NSAttributedString(string: "Invia", attributes: [
            .font: buttonFont, .foregroundColor: EarendelPalette.rgb(resolved.onFill),
        ])
        let size = label.size()
        let button = NSRect(x: area.minX + width - size.width - 24, y: bounds.height - 14 - size.height - 10, width: size.width + 24, height: size.height + 10)
        EarendelPalette.rgb(resolved.fill).setFill()
        NSBezierPath(roundedRect: button, xRadius: button.height / 2, yRadius: button.height / 2).fill()
        label.draw(at: NSPoint(x: button.minX + 12, y: button.minY + 5))
        NSGraphicsContext.restoreGraphicsState()
        SettingsPalette.edge.setStroke()
        frame.lineWidth = 1
        frame.stroke()
    }
}

// MARK: - Aspetto's theme gallery

/// The themes as cards, four to a row: a small window in the theme (for the appearance on screen:
/// light, dark, or the Mac's), its name and one line. The chosen one has a 2 pt edge in its accent.
final class ThemeGallery: NSControl {
    static let themes = ThemeChoice.allCases
    static let columns = 4
    static let cardHeight: CGFloat = 132
    static let gap: CGFloat = 12
    static var height: CGFloat {
        let rows = CGFloat((themes.count + columns - 1) / columns)
        return rows * cardHeight + (rows - 1) * gap
    }
    private(set) var indexOfSelectedItem = 0
    /// The accent chosen beside the gallery: each card shows what it would be on that theme.
    var accent: AccentChoice = .earendel { didSet { needsDisplay = true } }

    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        heightAnchor.constraint(equalToConstant: Self.height).isActive = true
        setAccessibilityElement(true)
        setAccessibilityRole(.radioGroup)
        setAccessibilityLabel("Tema")
        selectItem(at: 0)
    }

    required init?(coder: NSCoder) { nil }

    override var isFlipped: Bool { true }

    func selectItem(at index: Int) {
        indexOfSelectedItem = max(0, min(Self.themes.count - 1, index))
        setAccessibilityValue(Self.themes[indexOfSelectedItem].title)
        needsDisplay = true
    }

    var selected: ThemeChoice { Self.themes[indexOfSelectedItem] }
    var titleOfSelectedItem: String { selected.title }

    func card(_ index: Int) -> NSRect {
        let width = (bounds.width - CGFloat(Self.columns - 1) * Self.gap) / CGFloat(Self.columns)
        let (row, column) = (index / Self.columns, index % Self.columns)
        return NSRect(x: CGFloat(column) * (width + Self.gap), y: CGFloat(row) * (Self.cardHeight + Self.gap), width: width, height: Self.cardHeight)
    }

    /// A click on a card picks it, as the person would.
    func pick(_ index: Int) {
        guard index != indexOfSelectedItem else { return }
        selectItem(at: index)
        sendAction(action, to: target)
    }

    override func mouseDown(with event: NSEvent) {
        let point = convert(event.locationInWindow, from: nil)
        if let index = Self.themes.indices.first(where: { card($0).contains(point) }) { pick(index) }
    }

    override var acceptsFirstResponder: Bool { true }
    override func keyDown(with event: NSEvent) {
        switch event.specialKey {
        case .rightArrow?: pick(min(Self.themes.count - 1, indexOfSelectedItem + 1))
        case .leftArrow?: pick(max(0, indexOfSelectedItem - 1))
        case .downArrow?: pick(min(Self.themes.count - 1, indexOfSelectedItem + Self.columns))
        case .upArrow?: pick(max(0, indexOfSelectedItem - Self.columns))
        default: super.keyDown(with: event)
        }
    }
    override func accessibilityPerformPress() -> Bool { pick((indexOfSelectedItem + 1) % Self.themes.count); return true }

    override func draw(_ dirtyRect: NSRect) {
        let dark = effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
        for (index, theme) in Self.themes.enumerated() {
            let rect = card(index)
            let colors = theme.colors(dark: dark)
            let accent = EarendelLook.resolve(theme: theme, accent: accent, dark: dark).accent
            let window = NSRect(x: rect.minX, y: rect.minY, width: rect.width, height: 72)
            let path = NSBezierPath(roundedRect: window.insetBy(dx: 1, dy: 1), xRadius: 8, yRadius: 8)
            NSGraphicsContext.saveGraphicsState()
            path.addClip()
            EarendelPalette.rgb(colors.page).setFill()
            window.fill()
            let side = NSRect(x: window.minX, y: window.minY, width: window.width * 0.3, height: window.height)
            EarendelPalette.rgb(colors.side).setFill()
            side.fill()
            EarendelPalette.rgb(colors.muted).withAlphaComponent(0.6).setFill()
            for row in 0..<3 {
                NSBezierPath(roundedRect: NSRect(x: side.minX + 7, y: side.minY + 12 + CGFloat(row) * 12, width: side.width - 14, height: 4), xRadius: 2, yRadius: 2).fill()
            }
            EarendelPalette.rgb(colors.text).setFill()
            for row in 0..<2 {
                let x = side.maxX + 8
                NSBezierPath(roundedRect: NSRect(x: x, y: window.minY + 13 + CGFloat(row) * 11, width: max(0, window.maxX - x - 12 - CGFloat(row) * 24), height: 4),
                             xRadius: 2, yRadius: 2).fill()
            }
            let code = NSRect(x: side.maxX + 8, y: window.minY + 38, width: window.maxX - side.maxX - 40, height: 14)
            EarendelPalette.rgb(colors.card).setFill()
            NSBezierPath(roundedRect: code, xRadius: 3, yRadius: 3).fill()
            EarendelPalette.rgb(accent).setFill()
            NSBezierPath(roundedRect: NSRect(x: window.maxX - 28, y: window.maxY - 16, width: 20, height: 9), xRadius: 4.5, yRadius: 4.5).fill()
            NSBezierPath(roundedRect: NSRect(x: code.minX + 5, y: code.midY - 2, width: 18, height: 4), xRadius: 2, yRadius: 2).fill()
            NSGraphicsContext.restoreGraphicsState()
            let chosen = index == indexOfSelectedItem
            (chosen ? EarendelPalette.accent : SettingsPalette.edge).setStroke()
            let edge = NSBezierPath(roundedRect: window.insetBy(dx: chosen ? 1 : 0.5, dy: chosen ? 1 : 0.5), xRadius: 8, yRadius: 8)
            edge.lineWidth = chosen ? 2 : 1
            edge.stroke()
            let name = NSAttributedString(string: theme.title, attributes: [
                .font: NSFont.systemFont(ofSize: 13, weight: chosen ? .semibold : .medium), .foregroundColor: SettingsPalette.text,
            ])
            name.draw(at: NSPoint(x: rect.minX + 2, y: window.maxY + 6))
            let line = NSAttributedString(string: theme.line, attributes: [.font: NSFont.systemFont(ofSize: 11), .foregroundColor: SettingsPalette.quiet])
            line.draw(with: NSRect(x: rect.minX + 2, y: window.maxY + 25, width: rect.width - 4, height: 30), options: [.usesLineFragmentOrigin, .truncatesLastVisibleLine])
        }
    }
}

/// Quick Entry's on/off in Impostazioni is this switch (QuickEntry.swift).
extension SettingsSwitch: QuickEntryToggle {}
