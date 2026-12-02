import Cocoa

/// The parts every section of Impostazioni is built from (rules: docs/ui-settings.md). A section
/// never sets a font, a colour or a spacing itself: it makes pages, groups and rows from here.

/// Dangerous actions ask first: one sentence on the consequence and a red button named for it.
enum SettingsConfirm {
    /// Replaced by checks: answers without showing a sheet.
    static var answer: ((String) -> Bool)?
    /// The last question's text, for checks.
    private(set) static var lastText = ""

    static func ask(_ window: NSWindow?, title: String, text: String, action: String, then run: @escaping () -> Void) {
        lastText = text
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
        alert.addButton(withTitle: L("Annulla")).keyEquivalent = "\u{1b}"
        guard let window else {
            if alert.runModal() == .alertFirstButtonReturn { run() }
            return
        }
        alert.beginSheetModal(for: window) { if $0 == .alertFirstButtonReturn { run() } }
    }

    /// Replaced by checks: the index of the action chosen, nil for Annulla.
    static var choice: ((String) -> Int?)?

    /// A dangerous action with more than one way to do it: `actions` in order (the first is the
    /// default), then Annulla; `run` gets the index chosen.
    static func choose(_ window: NSWindow?, title: String, text: String, actions: [String], then run: @escaping (Int) -> Void) {
        if let choice {
            if let index = choice(title), actions.indices.contains(index) { run(index) }
            return
        }
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = text
        alert.alertStyle = .warning
        for action in actions { alert.addButton(withTitle: action).hasDestructiveAction = true }
        alert.addButton(withTitle: L("Annulla")).keyEquivalent = "\u{1b}"
        let picked = { (response: NSApplication.ModalResponse) in
            let index = response.rawValue - NSApplication.ModalResponse.alertFirstButtonReturn.rawValue
            if actions.indices.contains(index) { run(index) }
        }
        guard let window else { return picked(alert.runModal()) }
        alert.beginSheetModal(for: window, completionHandler: picked)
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

    /// Under the description: badges (SettingsList.swift) or a line of facts.
    let below: NSView?

    /// Beside the title: «Consigliato», «Collegato».
    let accessory: NSView?

    init(title: String, detail: String, control: NSView?, item: SettingsItem? = nil, icon: String? = nil, tint: NSColor? = nil,
         below: NSView? = nil, accessory: NSView? = nil, image: NSImage? = nil) {
        self.item = item
        self.below = below
        self.accessory = accessory
        self.control = control
        titleLabel = SettingsText.label(title, font: SettingsStyle.rowTitle, color: SettingsPalette.text, wraps: true)
        detailLabel = SettingsText.label(detail, font: SettingsStyle.rowDetail, color: SettingsPalette.quiet, wraps: true)
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        identifier = item.map { NSUserInterfaceItemIdentifier($0.id) }
        var titleLine: NSStackView?
        if let accessory {
            let spacer = NSView()
            spacer.setContentHuggingPriority(.init(1), for: .horizontal)
            let line = NSStackView(views: [titleLabel, accessory, spacer])
            line.spacing = 8
            line.alignment = .centerY
            titleLabel.setContentCompressionResistancePriority(.defaultHigh, for: .horizontal)
            titleLine = line
        }
        let words = NSStackView(views: [titleLine ?? titleLabel, detailLabel])
        words.orientation = .vertical
        words.alignment = .leading
        words.spacing = 2
        words.translatesAutoresizingMaskIntoConstraints = false
        detailLabel.isHidden = detail.isEmpty
        if let below {
            words.addArrangedSubview(below)
            words.setCustomSpacing(8, after: detailLabel)
        }
        var leading = leadingAnchor
        var leadingGap = SettingsStyle.rowInset.left
        if let image {
            // A picture of its own (a provider's icon, ProvidersPage.swift), at its size.
            let mark = NSImageView(image: image)
            mark.translatesAutoresizingMaskIntoConstraints = false
            addSubview(mark)
            NSLayoutConstraint.activate([
                mark.leadingAnchor.constraint(equalTo: leadingAnchor, constant: SettingsStyle.rowInset.left),
                mark.centerYAnchor.constraint(equalTo: centerYAnchor),
                mark.widthAnchor.constraint(equalToConstant: image.size.width),
                mark.heightAnchor.constraint(equalToConstant: image.size.height),
            ])
            leading = mark.trailingAnchor
            leadingGap = 10
        } else if let icon {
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
        constraints += [(titleLine ?? titleLabel).widthAnchor.constraint(equalTo: words.widthAnchor), detailLabel.widthAnchor.constraint(equalTo: words.widthAnchor)]
        NSLayoutConstraint.activate(constraints)
        setAccessibilityElement(false)
    }

    required init?(coder: NSCoder) { nil }

    /// Wrapping labels keep the width they were first measured at; give them the words' real width.
    override func layout() {
        super.layout()
        let width = detailLabel.superview?.frame.width ?? 0
        for label in accessory == nil ? [titleLabel, detailLabel] : [detailLabel] where width > 0 && abs(label.preferredMaxLayoutWidth - width) > 0.5 {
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
    /// A list group's: no fill, no edge (SettingsGroup.Style.list).
    var plain = false { didSet { needsDisplay = true } }

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        translatesAutoresizingMaskIntoConstraints = false
    }

    required init?(coder: NSCoder) { nil }

    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() {
        effectiveAppearance.performAsCurrentDrawingAppearance {
            layer?.backgroundColor = plain ? NSColor.clear.cgColor : SettingsPalette.card.cgColor
            layer?.borderColor = SettingsPalette.edge.cgColor
            layer?.borderWidth = plain ? 0 : 1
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
/// view that brings its own layout (the avatar previews). The list style (Fornitori › Arc,
/// Account) has a symbol and a title in the text colour, an optional tag and an action at the
/// right, its note under the title, and rows without a card or hairlines, aligned with the title.
final class SettingsGroup: NSStackView {
    enum Style { case card, list(symbol: String?, tag: String?, accessory: NSView?) }

    let title: String
    let card = SettingsCard()
    let rows: [NSView]
    let style: Style
    private(set) var header: NSTextField!
    /// The list style's line: symbol, title, tag, action.
    private(set) var headerRow: NSStackView?
    private(set) var footnote: NSTextField?

    var isList: Bool { if case .list = style { return true } else { return false } }

    init(_ title: String, footnote: String? = nil, style: Style = .card, _ rows: [NSView]) {
        self.title = title
        self.rows = rows
        self.style = style
        super.init(frame: .zero)
        orientation = .vertical
        alignment = .leading
        spacing = 8
        translatesAutoresizingMaskIntoConstraints = false
        let column = NSStackView()
        column.orientation = .vertical
        column.alignment = .leading
        column.spacing = 0
        column.translatesAutoresizingMaskIntoConstraints = false
        for (index, row) in rows.enumerated() {
            if index > 0 && !isList {
                let line = SettingsSeparator()
                column.addArrangedSubview(line)
                line.widthAnchor.constraint(equalTo: column.widthAnchor).isActive = true
            }
            column.addArrangedSubview(row)
            row.widthAnchor.constraint(equalTo: column.widthAnchor).isActive = true
        }
        card.addSubview(column)
        // A list's rows reach past the card by their own inset, so their words line up with the title.
        let reach = isList ? SettingsStyle.rowInset.left : 0
        NSLayoutConstraint.activate([
            column.topAnchor.constraint(equalTo: card.topAnchor),
            column.bottomAnchor.constraint(equalTo: card.bottomAnchor),
            column.leadingAnchor.constraint(equalTo: card.leadingAnchor, constant: -reach),
            column.trailingAnchor.constraint(equalTo: card.trailingAnchor, constant: reach),
        ])
        let note = footnote.map { SettingsText.label($0, font: SettingsStyle.rowDetail, color: SettingsPalette.quiet, wraps: true) }
        self.footnote = note
        if case let .list(symbol, tag, accessory) = style {
            card.plain = true
            header = SettingsText.label(title, font: .systemFont(ofSize: 14, weight: .semibold), color: SettingsPalette.text)
            header.setAccessibilityLabel(title)
            let line = NSStackView()
            line.spacing = 8
            line.alignment = .centerY
            line.translatesAutoresizingMaskIntoConstraints = false
            if let symbol, let image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil) {
                let mark = NSImageView(image: image)
                mark.symbolConfiguration = .init(pointSize: 13, weight: .regular)
                mark.contentTintColor = SettingsPalette.quiet
                line.addArrangedSubview(mark)
            }
            line.addArrangedSubview(header)
            if let tag { line.addArrangedSubview(SettingsBadge(tag)) }
            let spacer = NSView()
            spacer.setContentHuggingPriority(.init(1), for: .horizontal)
            line.addArrangedSubview(spacer)
            if let accessory { line.addArrangedSubview(accessory) }
            headerRow = line
            addArrangedSubview(line)
            line.widthAnchor.constraint(equalTo: widthAnchor).isActive = true
            if let note {
                addArrangedSubview(note)
                note.widthAnchor.constraint(lessThanOrEqualTo: widthAnchor).isActive = true
            }
            spacing = 10
            addArrangedSubview(card)
            card.widthAnchor.constraint(equalTo: widthAnchor).isActive = true
        } else {
            header = SettingsText.header(title)
            addArrangedSubview(header)
            addArrangedSubview(card)
            card.widthAnchor.constraint(equalTo: widthAnchor).isActive = true
            if let note {
                addArrangedSubview(note)
                note.widthAnchor.constraint(lessThanOrEqualTo: widthAnchor).isActive = true
            }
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

/// A page: its title and summary, then groups, in a scroll view, a centred column at most
/// `SettingsStyle.contentWidth` wide.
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
            // The column is centred, as wide as `contentWidth` when the window allows it.
            stack.centerXAnchor.constraint(equalTo: document.centerXAnchor),
            stack.leadingAnchor.constraint(greaterThanOrEqualTo: document.leadingAnchor, constant: SettingsStyle.pageInset),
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
            first?.headerRow?.isHidden = true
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
        // Every page begins below this single navigation row, including short subsections.
        heightAnchor.constraint(equalToConstant: 24).isActive = true
        setAccessibilityElement(true)
        setAccessibilityRole(.group)
        setAccessibilityLabel(L("Percorso"))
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
        let wraps = section == .connections && sub != nil && place == nil
        title.lineBreakMode = wraps ? .byWordWrapping : .byTruncatingTail
        if wraps {
            title.cell?.wraps = true
            title.maximumNumberOfLines = 2
            title.preferredMaxLayoutWidth = 140
        }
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
            heightAnchor.constraint(equalToConstant: place != nil ? 40 : (isSection ? 32 : (wraps ? 40 : 28))),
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
        if !chevron.isHidden { setAccessibilityValue(expanded ? L("aperta") : L("chiusa")) }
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
        setAccessibilityLabel(L("Anteprima dell’aspetto"))
    }

    required init?(coder: NSCoder) { nil }

    override var isFlipped: Bool { true }

    /// What the preview says; the check reads it.
    static let sessions = [L("Analisi del log di build"), "Driver UART in Rust", L("Rete per le cifre")]
    static let message = L("Ho letto il progetto e i test passano. Il problema è nel buffer circolare: ecco la correzione, poi puoi aprire il diff.")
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
        if let link = Self.message.range(of: L("aprire il diff")) {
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
        let label = NSAttributedString(string: L("Invia"), attributes: [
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

/// One theme card of the gallery, as VoiceOver sees it: a radio button.
final class ThemeCardElement: NSAccessibilityElement {
    private weak var gallery: ThemeGallery?
    let index: Int

    init(gallery: ThemeGallery, index: Int) {
        self.gallery = gallery
        self.index = index
        super.init()
        let theme = ThemeGallery.themes[index]
        setAccessibilityRole(.radioButton)
        setAccessibilityLabel(theme.title)
        setAccessibilityHelp(theme.line)
        setAccessibilityParent(gallery)
    }

    override func accessibilityValue() -> Any? { gallery?.indexOfSelectedItem == index ? 1 : 0 }
    override func accessibilityFrame() -> NSRect { gallery?.screenRect(ofCard: index) ?? .zero }
    override func accessibilityPerformPress() -> Bool {
        guard let gallery else { return false }
        gallery.pick(index)
        return true
    }
}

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
        setAccessibilityLabel(L("Tema"))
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

    /// Each card a button of its own for VoiceOver (founder decision 2026-11-02): its name, its
    /// line, chosen or not; pressing it picks that theme.
    private lazy var cardElements: [ThemeCardElement] = Self.themes.indices.map { ThemeCardElement(gallery: self, index: $0) }
    override func accessibilityChildren() -> [Any]? { cardElements }

    /// The card's rect on screen, for VoiceOver's cursor.
    func screenRect(ofCard index: Int) -> NSRect {
        guard let window else { return .zero }
        return window.convertToScreen(convert(card(index), to: nil))
    }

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
