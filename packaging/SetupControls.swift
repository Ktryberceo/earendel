import Cocoa

/// The bottom bar's controls on the first-start screen, in the snapshot's palette instead of the
/// system accent: the background picker (a translucent pill with a sliding selection), the
/// icon-only pause button and the reduced-motion toggle. They change only the sky.
enum SetupPalette {
    static let line = NSColor(srgbRed: 213 / 255.0, green: 231 / 255.0, blue: 241 / 255.0, alpha: 0.16)
    static let selection = NSColor(srgbRed: 177 / 255.0, green: 224 / 255.0, blue: 236 / 255.0, alpha: 0.13)
    static let selectionEdge = NSColor(srgbRed: 177 / 255.0, green: 224 / 255.0, blue: 236 / 255.0, alpha: 0.24)
    static let hover = NSColor(srgbRed: 213 / 255.0, green: 231 / 255.0, blue: 241 / 255.0, alpha: 0.08)
    static let idleText = NSColor(srgbRed: 0xa9 / 255.0, green: 0xbd / 255.0, blue: 0xcd / 255.0, alpha: 1)
    static let activeText = NSColor(srgbRed: 0xea / 255.0, green: 0xf8 / 255.0, blue: 0xfc / 255.0, alpha: 1)
    static let focus = NSColor(srgbRed: 0xd6 / 255.0, green: 0xf5 / 255.0, blue: 0xff / 255.0, alpha: 1)

    /// Each sky's own colour, for the dot beside its name: copper for Nebulosa, stardust for Polvere.
    static func dot(_ sky: SetupSky) -> NSColor {
        switch sky {
        case .nebulosa: return NSColor(srgbRed: 0xc8 / 255.0, green: 0x93 / 255.0, blue: 0x70 / 255.0, alpha: 1)
        case .polvere: return NSColor(srgbRed: 0x9a / 255.0, green: 0xa9 / 255.0, blue: 0xe0 / 255.0, alpha: 1)
        }
    }

    static func symbol(_ sky: SetupSky) -> String {
        switch sky {
        case .nebulosa: return "cloud.fill"
        case .polvere: return "sparkles"
        }
    }
}

/// `Sfondo: Nebulosa | Polvere stellare` as one control. Same interface as the segmented control it
/// replaces (`selectedSegment`, target/action), a radio group for VoiceOver, arrow keys to move.
final class SkyPicker: NSControl {
    private let material = NSVisualEffectView()
    /// The selection: a view (not a bare layer) so it draws everywhere the control does.
    private let highlight = NSView()
    private(set) var segments: [SkyPickerSegment] = []
    private var hovered: Int?
    /// No slide when motion is reduced.
    var animatesSelection = true

    var selectedSegment: Int = 0 {
        didSet {
            selectedSegment = min(max(0, selectedSegment), segments.count - 1)
            if selectedSegment != oldValue { refresh(animated: true) }
        }
    }

    init(skies: [SetupSky]) {
        super.init(frame: .zero)
        wantsLayer = true
        layer?.cornerRadius = 9
        layer?.borderWidth = 1
        layer?.borderColor = SetupPalette.line.cgColor
        layer?.masksToBounds = true
        material.material = .hudWindow
        material.blendingMode = .withinWindow
        material.state = .active
        material.translatesAutoresizingMaskIntoConstraints = false
        addSubview(material)
        highlight.wantsLayer = true
        highlight.layer?.cornerRadius = 6
        highlight.layer?.borderWidth = 1
        highlight.layer?.backgroundColor = SetupPalette.selection.cgColor
        highlight.layer?.borderColor = SetupPalette.selectionEdge.cgColor
        addSubview(highlight)
        let row = NSStackView()
        row.orientation = .horizontal
        row.spacing = 3
        row.edgeInsets = NSEdgeInsets(top: 3, left: 3, bottom: 3, right: 3)
        row.translatesAutoresizingMaskIntoConstraints = false
        row.setHuggingPriority(.required, for: .horizontal)
        for (index, sky) in skies.enumerated() {
            let segment = SkyPickerSegment(sky: sky)
            segment.onPress = { [weak self] in self?.choose(index) }
            segments.append(segment)
            row.addArrangedSubview(segment)
        }
        addSubview(row)
        NSLayoutConstraint.activate([
            material.leadingAnchor.constraint(equalTo: leadingAnchor), material.trailingAnchor.constraint(equalTo: trailingAnchor),
            material.topAnchor.constraint(equalTo: topAnchor), material.bottomAnchor.constraint(equalTo: bottomAnchor),
            row.leadingAnchor.constraint(equalTo: leadingAnchor), row.trailingAnchor.constraint(equalTo: trailingAnchor),
            row.topAnchor.constraint(equalTo: topAnchor), row.bottomAnchor.constraint(equalTo: bottomAnchor),
            heightAnchor.constraint(equalToConstant: 32 + 3 + 3),
        ])
        focusRingType = .exterior
        setAccessibilityElement(true)
        setAccessibilityRole(.radioGroup)
        refresh(animated: false)
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseMoved, .mouseEnteredAndExited, .activeInKeyWindow, .inVisibleRect],
                                       owner: self, userInfo: nil))
    }
    required init?(coder: NSCoder) { fatalError() }

    private func choose(_ index: Int) {
        guard isEnabled else { return }
        selectedSegment = index
        sendAction(action, to: target)
    }

    private func refresh(animated: Bool) {
        for (index, segment) in segments.enumerated() {
            segment.show(selected: index == selectedSegment, hovered: index == hovered)
        }
        needsLayout = true
        layoutSubtreeIfNeeded()
        guard let target = selectedFrame else { return }
        if animated && animatesSelection && window != nil {
            NSAnimationContext.runAnimationGroup { context in
                context.duration = 0.22
                context.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
                highlight.animator().frame = target
            }
        } else {
            highlight.frame = target
        }
    }

    override func layout() {
        super.layout()
        if let target = selectedFrame { highlight.frame = target }
    }

    var highlightFrame: NSRect { highlight.frame }

    private var selectedFrame: NSRect? {
        guard segments.indices.contains(selectedSegment) else { return nil }
        let segment = segments[selectedSegment]
        return segment.superview.map { convert(segment.frame, from: $0) }
    }

    // Keyboard: arrows move the choice, as in a radio group.
    override var acceptsFirstResponder: Bool { isEnabled }
    override var canBecomeKeyView: Bool { isEnabled }
    override func keyDown(with event: NSEvent) {
        switch event.specialKey {
        case .leftArrow?, .upArrow?: choose(max(0, selectedSegment - 1))
        case .rightArrow?, .downArrow?: choose(min(segments.count - 1, selectedSegment + 1))
        default: super.keyDown(with: event)
        }
    }
    override func drawFocusRingMask() {
        NSBezierPath(roundedRect: bounds, xRadius: 9, yRadius: 9).fill()
    }
    override var focusRingMaskBounds: NSRect { bounds }

    override func mouseMoved(with event: NSEvent) { track(event) }
    override func mouseEntered(with event: NSEvent) { track(event) }
    override func mouseExited(with event: NSEvent) { hovered = nil; refresh(animated: false) }
    private func track(_ event: NSEvent) {
        let point = convert(event.locationInWindow, from: nil)
        let index = segments.firstIndex { $0.frame.contains(point) }
        if index != hovered { hovered = index; refresh(animated: false) }
    }

    override func accessibilityChildren() -> [Any]? { segments }
}

/// One choice: the sky's symbol, its colour as a dot, its name.
final class SkyPickerSegment: NSView {
    let sky: SetupSky
    var onPress: (() -> Void)?
    private let icon = NSImageView()
    private let dot = NSView()
    private let title = NSTextField(labelWithString: "")
    private(set) var selected = false

    init(sky: SetupSky) {
        self.sky = sky
        super.init(frame: .zero)
        icon.image = NSImage(systemSymbolName: SetupPalette.symbol(sky), accessibilityDescription: nil)
        icon.symbolConfiguration = .init(pointSize: 11, weight: .regular)
        dot.wantsLayer = true
        dot.layer?.cornerRadius = 3
        dot.layer?.backgroundColor = SetupPalette.dot(sky).cgColor
        title.stringValue = sky.title
        title.font = .systemFont(ofSize: 12)
        title.setContentHuggingPriority(.required, for: .horizontal)
        title.setContentCompressionResistancePriority(.required, for: .horizontal)
        let row = NSStackView(views: [icon, title, dot])
        row.orientation = .horizontal
        row.spacing = 7
        row.setCustomSpacing(8, after: title)
        row.edgeInsets = NSEdgeInsets(top: 0, left: 12, bottom: 0, right: 12)
        row.translatesAutoresizingMaskIntoConstraints = false
        row.setHuggingPriority(.required, for: .horizontal)
        addSubview(row)
        NSLayoutConstraint.activate([
            dot.widthAnchor.constraint(equalToConstant: 6), dot.heightAnchor.constraint(equalToConstant: 6),
            icon.widthAnchor.constraint(equalToConstant: 15), icon.heightAnchor.constraint(equalToConstant: 15),
            row.leadingAnchor.constraint(equalTo: leadingAnchor), row.trailingAnchor.constraint(equalTo: trailingAnchor),
            row.centerYAnchor.constraint(equalTo: centerYAnchor),
            heightAnchor.constraint(equalToConstant: 32),
        ])
        setAccessibilityElement(true)
        setAccessibilityRole(.radioButton)
        setAccessibilityLabel(sky.title)
    }
    required init?(coder: NSCoder) { fatalError() }

    func show(selected: Bool, hovered: Bool) {
        self.selected = selected
        let color = selected || hovered ? SetupPalette.activeText : SetupPalette.idleText
        title.textColor = color
        icon.contentTintColor = selected ? SetupPalette.dot(sky) : color
        dot.alphaValue = selected ? 1 : 0.55
        setAccessibilityValue(selected ? 1 : 0)
    }

    override func mouseDown(with event: NSEvent) { onPress?() }
    override func accessibilityPerformPress() -> Bool { onPress?(); return true }
    override func hitTest(_ point: NSPoint) -> NSView? { frame.contains(point) ? self : nil }
}

/// A small borderless button drawn in the bar's palette: a round icon button (pause) or a pill
/// with an icon and a short label (reduced motion). Hover, press and the on state tint it; the
/// focus ring follows its shape.
final class SetupQuietButton: NSButton {
    private var hovering = false { didSet { refreshLook() } }
    private let pill: Bool

    init(symbol: String, title: String, iconOnly: Bool, toggle: Bool) {
        pill = !iconOnly
        super.init(frame: .zero)
        self.title = title
        setButtonType(toggle ? .pushOnPushOff : .momentaryPushIn)
        isBordered = false
        wantsLayer = true
        layer?.cornerRadius = iconOnly ? 15 : 8
        layer?.borderWidth = 1
        image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)
        symbolConfiguration = .init(pointSize: 11, weight: .medium)
        imagePosition = iconOnly ? .imageOnly : .imageLeading
        imageHugsTitle = true
        font = .systemFont(ofSize: 12)
        focusRingType = .exterior
        if iconOnly {
            toolTip = title
            widthAnchor.constraint(equalToConstant: 30).isActive = true
        }
        heightAnchor.constraint(equalToConstant: 30).isActive = true
        setContentHuggingPriority(.required, for: .horizontal)
        setContentCompressionResistancePriority(.required, for: .horizontal)
        setAccessibilityLabel(title)
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeInKeyWindow, .inVisibleRect],
                                       owner: self, userInfo: nil))
        refreshLook()
    }
    required init?(coder: NSCoder) { fatalError() }

    override var intrinsicContentSize: NSSize {
        var size = super.intrinsicContentSize
        if pill { size.width += 20 }
        return size
    }
    override var state: NSControl.StateValue { didSet { refreshLook() } }
    override var isEnabled: Bool { didSet { refreshLook() } }
    override var title: String { didSet { if !pill { toolTip = title }; setAccessibilityLabel(title) } }
    override func mouseEntered(with event: NSEvent) { hovering = true }
    override func mouseExited(with event: NSEvent) { hovering = false }
    override func drawFocusRingMask() {
        NSBezierPath(roundedRect: bounds, xRadius: layer?.cornerRadius ?? 8, yRadius: layer?.cornerRadius ?? 8).fill()
    }
    override var focusRingMaskBounds: NSRect { bounds }

    private func refreshLook() {
        let on = state == .on
        layer?.backgroundColor = (on ? SetupPalette.selection : hovering && isEnabled ? SetupPalette.hover
                                  : NSColor(srgbRed: 8 / 255.0, green: 17 / 255.0, blue: 30 / 255.0, alpha: 0.7)).cgColor
        layer?.borderColor = (on ? SetupPalette.selectionEdge : SetupPalette.line).cgColor
        let ink = !isEnabled ? SetupPalette.idleText.withAlphaComponent(0.45) : on || hovering ? SetupPalette.activeText : SetupPalette.idleText
        contentTintColor = ink
        attributedTitle = NSAttributedString(string: title, attributes: [.font: font ?? .systemFont(ofSize: 12), .foregroundColor: ink])
        // Setting the attributed title resets the image position; keep the chosen one.
        imagePosition = pill ? .imageLeading : .imageOnly
    }
}
