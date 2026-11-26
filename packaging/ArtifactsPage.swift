import Cocoa
import PDFKit
import WebKit

/// The Artifacts page (sidebar row "Artefatti"): what Arc delivered across sessions. Rows come from
/// `GET /earendel/artifacts`, which reads the host's job receipts and the delivered project folders
/// without following links (host/crates/host/src/task_loop/artifacts.rs); nothing here reads chat
/// text or decides whether something is verified: the label is the host's.
/// Hermes's Artifacts page (output/hermes-ui-tour/RAPPORTO-sorgenti.md §7) was the reference for
/// the tabs, the search and the link back to the chat; this page also previews and copies.

// MARK: - Rows

struct ArtifactRow: Equatable {
    var id: String
    var name: String
    var relative: String
    var kind: String
    var preview: String?
    var size: Int64
    var modified: Double
    var path: String
    var project: String
    var projectPath: String
    var chatID: String?
    var chatTitle: String?
    var verified: Bool
    var label: String
    var detail: String
    var desktopSaved: Bool

    init?(_ value: [String: Any]) {
        guard let id = value["id"] as? String, id.count == 32, let name = value["name"] as? String, !name.isEmpty,
              let path = value["path"] as? String, path.hasPrefix("/") else { return nil }
        self.id = id
        self.name = name
        self.path = path
        relative = value["relative"] as? String ?? name
        kind = artifactFilters.contains { $0.kind == value["kind"] as? String } ? value["kind"] as! String : "file"
        preview = value["preview"] as? String
        size = (value["size"] as? NSNumber)?.int64Value ?? 0
        modified = (value["modified"] as? NSNumber)?.doubleValue ?? 0
        project = value["project"] as? String ?? ""
        projectPath = value["project_path"] as? String ?? ""
        chatID = (value["chat_id"] as? String).flatMap { validChatID($0) ? $0 : nil }
        chatTitle = (value["chat_title"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines).nilIfEmpty
        let verification = value["verification"] as? [String: Any] ?? [:]
        verified = verification["verified"] as? Bool ?? false
        label = verification["label"] as? String ?? (verified ? L("Verificato") : L("Con riserve"))
        detail = verification["detail"] as? String ?? ""
        desktopSaved = value["desktop_saved"] as? Bool ?? false
    }
}

private extension String {
    var nilIfEmpty: String? { isEmpty ? nil : self }
}

/// The page's tabs, in order; `all` shows every kind.
let artifactFilters: [(kind: String, title: String)] = [
    ("all", L("Tutti")), ("program", L("Programmi")), ("file", L("File")), ("image", L("Immagini")), ("document", L("Documenti")), ("web", L("Pagine web")),
]

func filterArtifacts(_ rows: [ArtifactRow], kind: String, query: String) -> [ArtifactRow] {
    let words = query.lowercased().split(whereSeparator: \.isWhitespace).map(String.init)
    return rows.filter { row in
        guard kind == "all" || row.kind == kind else { return false }
        let haystack = [row.name, row.relative, row.project, row.chatTitle ?? "", artifactKindTitle(row.kind)].joined(separator: " ").lowercased()
        return words.allSatisfy(haystack.contains)
    }
}

/// How many rows each tab shows for the current search.
func artifactCounts(_ rows: [ArtifactRow], query: String) -> [String: Int] {
    Dictionary(uniqueKeysWithValues: artifactFilters.map { ($0.kind, filterArtifacts(rows, kind: $0.kind, query: query).count) })
}

func artifactKindTitle(_ kind: String) -> String {
    switch kind {
    case "program": return L("Programma")
    case "image": return L("Immagine")
    case "document": return L("Documento")
    case "web": return L("Pagina web")
    default: return L("File")
    }
}

func artifactSymbol(_ kind: String) -> String {
    switch kind {
    case "program": return "terminal"
    case "image": return "photo"
    case "document": return "doc.richtext"
    case "web": return "globe"
    default: return "doc.text"
    }
}

/// "547 byte", "3,8 KB", "12 MB" (decimal units, as the Finder).
func artifactSize(_ bytes: Int64) -> String {
    let units = ["KB", "MB", "GB", "TB"]
    guard bytes >= 1000 else { return L("\(bytes) byte") }
    var value = Double(bytes) / 1000
    var unit = 0
    while value >= 1000 && unit < units.count - 1 {
        value /= 1000
        unit += 1
    }
    let text = value < 10 ? String(format: "%.1f", value).replacingOccurrences(of: ".", with: ",") : String(Int(value.rounded()))
    return "\(text.hasSuffix(",0") ? String(text.dropLast(2)) : text) \(units[unit])"
}

/// "Oggi, 09:57", "Ieri, 14:02", "28 ott 2026".
func artifactDate(_ seconds: Double, now: Date, calendar: Calendar = .current) -> String {
    let date = Date(timeIntervalSince1970: seconds)
    let format = DateFormatter()
    format.locale = Locale(identifier: "it_IT")
    format.calendar = calendar
    format.timeZone = calendar.timeZone
    format.dateFormat = "HH:mm"
    if calendar.isDate(date, inSameDayAs: now) { return L("Oggi, \(format.string(from: date))") }
    if let yesterday = calendar.date(byAdding: .day, value: -1, to: now), calendar.isDate(date, inSameDayAs: yesterday) {
        return L("Ieri, \(format.string(from: date))")
    }
    format.dateFormat = "d MMM yyyy"
    return format.string(from: date)
}

/// The file the host listed, if the path still reaches it without a link at any level.
func artifactURL(_ row: ArtifactRow) -> URL? {
    let url = URL(fileURLWithPath: row.path)
    guard url.resolvingSymlinksInPath().path == url.standardizedFileURL.path,
          (try? FileManager.default.attributesOfItem(atPath: row.path))?[.type] as? FileAttributeType != .typeSymbolicLink,
          FileManager.default.fileExists(atPath: row.path) else { return nil }
    return url
}

// MARK: - Colours

/// The page's colours, all from the logo (Palette.swift): Paper with Night text in light, Night with
/// Paper text in dark; quiet text is that text colour at 72 % (AA on both, ArtifactsCheck.swift).
enum ArtifactsPalette {
    static let page = NSColor(name: nil) { $0.isDark ? EarendelPalette.night : EarendelPalette.paper }
    static let ink = NSColor(name: nil) { $0.isDark ? EarendelPalette.paper : EarendelPalette.night }
    static let quiet = NSColor(name: nil) { $0.isDark ? EarendelPalette.paper.withAlphaComponent(0.72) : EarendelPalette.night.withAlphaComponent(0.72) }
    /// Rows and the preview panel: a light wash of Ice over the page.
    static let card = NSColor(name: nil) { $0.isDark ? EarendelPalette.ice.withAlphaComponent(0.06) : NSColor(white: 1, alpha: 0.7) }
    static let cardHover = NSColor(name: nil) { $0.isDark ? EarendelPalette.ice.withAlphaComponent(0.11) : EarendelPalette.ice.withAlphaComponent(0.35) }
    static let edge = NSColor(name: nil) { $0.isDark ? EarendelPalette.ice.withAlphaComponent(0.14) : EarendelPalette.night.withAlphaComponent(0.10) }
    /// Text on a filled control (EarendelPalette.fill): Paper on Night, Night on Ice.
    static let onFill = NSColor(name: nil) { $0.isDark ? EarendelPalette.night : EarendelPalette.paper }
}

/// The colour `top` makes over the opaque `base` (for contrast checks of washes).
func artifactsBlend(_ top: NSColor, over base: NSColor) -> NSColor {
    let t = top.usingColorSpace(.sRGB)!, b = base.usingColorSpace(.sRGB)!
    let a = t.alphaComponent
    return NSColor(srgbRed: t.redComponent * a + b.redComponent * (1 - a), green: t.greenComponent * a + b.greenComponent * (1 - a),
                   blue: t.blueComponent * a + b.blueComponent * (1 - a), alpha: 1)
}

private func label(_ text: String, size: CGFloat, weight: NSFont.Weight = .regular, color: NSColor = ArtifactsPalette.ink) -> NSTextField {
    let field = NSTextField(labelWithString: text)
    field.font = .systemFont(ofSize: size, weight: weight)
    field.textColor = color
    field.lineBreakMode = .byTruncatingMiddle
    field.translatesAutoresizingMaskIntoConstraints = false
    field.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
    return field
}

private final class ArtifactsFlipped: NSView {
    override var isFlipped: Bool { true }
}

// MARK: - Controls

/// A tab: the title and its count; filled with the logo colour while selected.
final class ArtifactChip: NSControl {
    let kind: String
    private let title: NSTextField
    var count = 0 { didSet { describe() } }
    var selected = false { didSet { describe() } }
    private var hovered = false { didSet { needsDisplay = true } }

    init(kind: String, title text: String) {
        self.kind = kind
        title = label(text, size: 13, weight: .medium)
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        title.lineBreakMode = .byClipping
        title.setContentCompressionResistancePriority(.required, for: .horizontal)
        addSubview(title)
        NSLayoutConstraint.activate([
            heightAnchor.constraint(equalToConstant: 28),
            title.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 12),
            title.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -12),
            title.centerYAnchor.constraint(equalTo: centerYAnchor),
        ])
        setAccessibilityElement(true)
        setAccessibilityRole(.radioButton)
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeInActiveApp, .inVisibleRect], owner: self))
        describe()
    }

    required init?(coder: NSCoder) { nil }

    private var name: String { artifactFilters.first { $0.kind == kind }?.title ?? kind }

    private func describe() {
        title.stringValue = "\(name)  \(count)"
        title.textColor = selected ? ArtifactsPalette.onFill : ArtifactsPalette.ink
        setAccessibilityLabel("\(name), \(count)")
        setAccessibilityValue(selected ? 1 : 0)
        needsDisplay = true
    }

    override func draw(_ dirtyRect: NSRect) {
        let shape = NSBezierPath(roundedRect: bounds.insetBy(dx: 0.5, dy: 0.5), xRadius: 14, yRadius: 14)
        if selected {
            EarendelPalette.fill.setFill()
            shape.fill()
        } else {
            (hovered ? ArtifactsPalette.cardHover : ArtifactsPalette.card).setFill()
            shape.fill()
            ArtifactsPalette.edge.setStroke()
            shape.stroke()
        }
    }

    override func mouseEntered(with event: NSEvent) { hovered = true }
    override func mouseExited(with event: NSEvent) { hovered = false }
    override func mouseDown(with event: NSEvent) { sendAction(action, to: target) }
    override func accessibilityPerformPress() -> Bool { sendAction(action, to: target) }
}

/// The host's verification label: filled when verified, outlined otherwise.
final class VerificationBadge: NSView {
    let text: NSTextField
    let verified: Bool

    init(label value: String, verified: Bool, detail: String) {
        self.verified = verified
        text = label(value, size: 11, weight: .semibold, color: verified ? ArtifactsPalette.onFill : EarendelPalette.accent)
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        text.lineBreakMode = .byClipping
        text.setContentCompressionResistancePriority(.required, for: .horizontal)
        addSubview(text)
        NSLayoutConstraint.activate([
            heightAnchor.constraint(equalToConstant: 20),
            text.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 8),
            text.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -8),
            text.centerYAnchor.constraint(equalTo: centerYAnchor),
        ])
        toolTip = detail.isEmpty ? value : detail
        setAccessibilityElement(true)
        setAccessibilityRole(.staticText)
        setAccessibilityLabel(detail.isEmpty ? value : "\(value): \(detail)")
    }

    required init?(coder: NSCoder) { nil }

    override func draw(_ dirtyRect: NSRect) {
        let shape = NSBezierPath(roundedRect: bounds.insetBy(dx: 0.5, dy: 0.5), xRadius: 10, yRadius: 10)
        if verified {
            EarendelPalette.fill.setFill()
            shape.fill()
        } else {
            EarendelPalette.accent.setStroke()
            shape.stroke()
        }
    }
}

private func iconButton(_ symbol: String, _ title: String, target: AnyObject, action: Selector) -> NSButton {
    let button = NSButton(image: NSImage(systemSymbolName: symbol, accessibilityDescription: title) ?? NSImage(), target: target, action: action)
    button.isBordered = false
    button.contentTintColor = EarendelPalette.accent
    button.symbolConfiguration = .init(pointSize: 14, weight: .regular)
    button.toolTip = title
    button.setAccessibilityLabel(title)
    button.translatesAutoresizingMaskIntoConstraints = false
    NSLayoutConstraint.activate([button.widthAnchor.constraint(equalToConstant: 28), button.heightAnchor.constraint(equalToConstant: 28)])
    return button
}

/// One artifact: icon, name, what and where from, the host's label and the actions.
final class ArtifactRowView: NSView {
    let row: ArtifactRow
    var onAction: ((String, ArtifactRow) -> Void)?
    let sourceButton: NSButton
    var selected = false { didSet { needsDisplay = true } }
    private var hovered = false { didSet { needsDisplay = true } }

    init(row: ArtifactRow, now: Date) {
        self.row = row
        sourceButton = NSButton(title: "", target: nil, action: nil)
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        let icon = NSImageView(image: NSImage(systemSymbolName: artifactSymbol(row.kind), accessibilityDescription: artifactKindTitle(row.kind)) ?? NSImage())
        icon.symbolConfiguration = .init(pointSize: 17, weight: .regular)
        icon.contentTintColor = EarendelPalette.accent
        icon.translatesAutoresizingMaskIntoConstraints = false
        let name = label(row.name, size: 14, weight: .medium)
        let facts = label("\(artifactKindTitle(row.kind)) · \(artifactSize(row.size)) · \(artifactDate(row.modified, now: now))", size: 12, color: ArtifactsPalette.quiet)
        // Where it comes from, with the way back to its chat.
        let source = row.chatTitle.map { "\(row.project) · \($0)" } ?? row.project
        sourceButton.attributedTitle = NSAttributedString(string: source, attributes: [
            .font: NSFont.systemFont(ofSize: 12), .foregroundColor: EarendelPalette.accent,
            .underlineStyle: row.chatID == nil ? 0 : NSUnderlineStyle.single.rawValue,
        ])
        sourceButton.isBordered = false
        sourceButton.lineBreakMode = .byTruncatingTail
        sourceButton.isEnabled = row.chatID != nil
        sourceButton.toolTip = row.chatID == nil ? L("La conversazione non è più disponibile") : L("Apri la conversazione")
        sourceButton.setAccessibilityLabel(row.chatID == nil ? L("Progetto \(row.project)") : L("Apri la conversazione \(source)"))
        sourceButton.translatesAutoresizingMaskIntoConstraints = false
        sourceButton.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        sourceButton.target = self
        sourceButton.action = #selector(openChat(_:))
        let badge = VerificationBadge(label: row.label, verified: row.verified, detail: row.detail)
        let preview = iconButton("eye", L("Anteprima"), target: self, action: #selector(preview(_:)))
        preview.isEnabled = row.preview != nil
        if row.preview == nil { preview.toolTip = L("Anteprima non disponibile per questo tipo") }
        let open = iconButton("arrow.up.forward.app", row.kind == "program" ? L("Apri il programma") : L("Apri"), target: self, action: #selector(open(_:)))
        let reveal = iconButton("folder", L("Mostra nel Finder"), target: self, action: #selector(reveal(_:)))
        let desktop = iconButton("menubar.dock.rectangle", L("Copia sulla Scrivania"), target: self, action: #selector(copyToDesktop(_:)))
        let actions = NSStackView(views: [preview, open, reveal, desktop])
        actions.spacing = 2
        actions.translatesAutoresizingMaskIntoConstraints = false
        let text = NSStackView(views: [name, facts, sourceButton])
        text.orientation = .vertical
        text.alignment = .leading
        text.spacing = 2
        text.translatesAutoresizingMaskIntoConstraints = false
        [icon, text, badge, actions].forEach(addSubview)
        NSLayoutConstraint.activate([
            heightAnchor.constraint(equalToConstant: 68),
            icon.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 14),
            icon.centerYAnchor.constraint(equalTo: centerYAnchor),
            icon.widthAnchor.constraint(equalToConstant: 24),
            text.leadingAnchor.constraint(equalTo: icon.trailingAnchor, constant: 12),
            text.centerYAnchor.constraint(equalTo: centerYAnchor),
            text.trailingAnchor.constraint(lessThanOrEqualTo: badge.leadingAnchor, constant: -12),
            badge.centerYAnchor.constraint(equalTo: centerYAnchor),
            badge.trailingAnchor.constraint(equalTo: actions.leadingAnchor, constant: -12),
            actions.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -10),
            actions.centerYAnchor.constraint(equalTo: centerYAnchor),
        ])
        badge.setContentCompressionResistancePriority(.required, for: .horizontal)
        actions.setContentCompressionResistancePriority(.required, for: .horizontal)
        setAccessibilityElement(true)
        setAccessibilityRole(.group)
        setAccessibilityLabel("\(row.name), \(artifactKindTitle(row.kind)), \(row.label)")
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeInActiveApp, .inVisibleRect], owner: self))
    }

    required init?(coder: NSCoder) { nil }

    override func draw(_ dirtyRect: NSRect) {
        let shape = NSBezierPath(roundedRect: bounds.insetBy(dx: 0.5, dy: 0.5), xRadius: 10, yRadius: 10)
        (hovered || selected ? ArtifactsPalette.cardHover : ArtifactsPalette.card).setFill()
        shape.fill()
        (selected ? EarendelPalette.accent : ArtifactsPalette.edge).setStroke()
        shape.lineWidth = selected ? 1.5 : 1
        shape.stroke()
    }

    override func mouseEntered(with event: NSEvent) { hovered = true }
    override func mouseExited(with event: NSEvent) { hovered = false }
    override func mouseDown(with event: NSEvent) {
        if event.clickCount == 2 { onAction?("open", row) } else if row.preview != nil { onAction?("preview", row) }
    }

    @objc private func preview(_ sender: Any?) { onAction?("preview", row) }
    @objc private func open(_ sender: Any?) { onAction?("open", row) }
    @objc private func reveal(_ sender: Any?) { onAction?("reveal", row) }
    @objc private func copyToDesktop(_ sender: Any?) { onAction?("desktop", row) }
    @objc private func openChat(_ sender: Any?) { onAction?("chat", row) }
}

// MARK: - Preview

/// Images, PDF, text and web pages, from the bytes the host read. A web page is shown as a still
/// page: scripts off, every load blocked, no navigation; it never runs the project.
final class ArtifactPreviewView: NSView, WKNavigationDelegate {
    var onClose: (() -> Void)?
    /// The page running for real, with its console, in a window of its own (DeveloperWindow.swift).
    var onLive: ((ArtifactRow) -> Void)?
    private(set) var live: NSButton!
    private(set) var shown: ArtifactRow?
    let title = label("", size: 14, weight: .semibold)
    let facts = label("", size: 12, color: ArtifactsPalette.quiet)
    private let body = NSView()
    private var blockAll: WKContentRuleList?

    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        let close = iconButton("xmark", L("Chiudi l’anteprima"), target: self, action: #selector(close(_:)))
        live = iconButton("play.rectangle", L("Anteprima dal vivo, con la console"), target: self, action: #selector(runLive(_:)))
        live.isHidden = true
        body.translatesAutoresizingMaskIntoConstraints = false
        [title, facts, live, close, body].forEach(addSubview)
        NSLayoutConstraint.activate([
            title.topAnchor.constraint(equalTo: topAnchor, constant: 14),
            title.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 16),
            title.trailingAnchor.constraint(lessThanOrEqualTo: live.leadingAnchor, constant: -8),
            live.centerYAnchor.constraint(equalTo: title.centerYAnchor),
            live.trailingAnchor.constraint(equalTo: close.leadingAnchor, constant: -4),
            close.centerYAnchor.constraint(equalTo: title.centerYAnchor),
            close.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -10),
            facts.topAnchor.constraint(equalTo: title.bottomAnchor, constant: 2),
            facts.leadingAnchor.constraint(equalTo: title.leadingAnchor),
            facts.trailingAnchor.constraint(lessThanOrEqualTo: trailingAnchor, constant: -16),
            body.topAnchor.constraint(equalTo: facts.bottomAnchor, constant: 12),
            body.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 12),
            body.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -12),
            body.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -12),
        ])
        setAccessibilityElement(true)
        setAccessibilityRole(.group)
        setAccessibilityLabel(L("Anteprima"))
        WKContentRuleListStore.default()?.compileContentRuleList(
            forIdentifier: "earendel-artifact-preview", encodedContentRuleList: #"[{"trigger":{"url-filter":".*"},"action":{"type":"block"}}]"#
        ) { [weak self] list, _ in self?.blockAll = list }
    }

    required init?(coder: NSCoder) { nil }

    override func draw(_ dirtyRect: NSRect) {
        ArtifactsPalette.card.setFill()
        let shape = NSBezierPath(roundedRect: bounds.insetBy(dx: 0.5, dy: 0.5), xRadius: 12, yRadius: 12)
        shape.fill()
        ArtifactsPalette.edge.setStroke()
        shape.stroke()
    }

    @objc private func close(_ sender: Any?) { onClose?() }

    @objc private func runLive(_ sender: Any?) {
        if let row = shown { onLive?(row) }
    }

    private func place(_ view: NSView) {
        body.subviews.forEach { $0.removeFromSuperview() }
        view.translatesAutoresizingMaskIntoConstraints = false
        body.addSubview(view)
        NSLayoutConstraint.activate([
            view.topAnchor.constraint(equalTo: body.topAnchor), view.bottomAnchor.constraint(equalTo: body.bottomAnchor),
            view.leadingAnchor.constraint(equalTo: body.leadingAnchor), view.trailingAnchor.constraint(equalTo: body.trailingAnchor),
        ])
    }

    func message(_ row: ArtifactRow, _ text: String) {
        begin(row)
        let note = NSTextField(wrappingLabelWithString: text)
        note.font = .systemFont(ofSize: 13)
        note.textColor = ArtifactsPalette.quiet
        let box = NSStackView(views: [note])
        box.alignment = .centerY
        place(box)
    }

    func clear() {
        shown = nil
        live.isHidden = true
        body.subviews.forEach { $0.removeFromSuperview() }
    }

    private func begin(_ row: ArtifactRow) {
        shown = row
        live.isHidden = row.preview != "html"
        title.stringValue = row.name
        facts.stringValue = "\(artifactKindTitle(row.kind)) · \(artifactSize(row.size)) · \(row.relative)"
    }

    /// Shows `bytes` as the row's preview kind says.
    func present(_ row: ArtifactRow, bytes: Data) {
        begin(row)
        switch row.preview {
        case "image":
            guard let image = NSImage(data: bytes) else { return message(row, L("L’immagine non si apre in anteprima.")) }
            let view = NSImageView(image: image)
            view.imageScaling = .scaleProportionallyUpOrDown
            view.setAccessibilityLabel(L("Immagine \(row.name)"))
            place(view)
        case "pdf":
            guard let document = PDFDocument(data: bytes) else { return message(row, L("Il PDF non si apre in anteprima.")) }
            let view = PDFView()
            view.document = document
            view.autoScales = true
            view.backgroundColor = .clear
            place(view)
        case "html":
            let configuration = WKWebViewConfiguration()
            configuration.websiteDataStore = .nonPersistent()
            configuration.defaultWebpagePreferences.allowsContentJavaScript = false
            if let blockAll { configuration.userContentController.add(blockAll) }
            let view = WKWebView(frame: .zero, configuration: configuration)
            view.navigationDelegate = self
            view.setAccessibilityLabel(L("Anteprima statica di \(row.name)"))
            place(view)
            guard blockAll != nil else { return message(row, L("L’anteprima della pagina non è pronta: riprova tra un istante.")) }
            view.loadHTMLString(String(decoding: bytes, as: UTF8.self), baseURL: nil)
        default:
            let scroll = NSTextView.scrollableTextView()
            let text = scroll.documentView as! NSTextView
            text.isEditable = false
            text.drawsBackground = false
            text.textColor = ArtifactsPalette.ink
            text.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
            text.string = String(decoding: bytes.prefix(512 * 1024), as: UTF8.self)
            text.setAccessibilityLabel(L("Testo di \(row.name)"))
            scroll.drawsBackground = false
            place(scroll)
        }
    }

    /// Only the page itself: a link or a redirect never loads.
    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        decisionHandler(navigationAction.request.url?.absoluteString == "about:blank" ? .allow : .cancel)
    }
}

// MARK: - Page

final class ArtifactsPageView: NSView {
    var onOpenChat: ((String) -> Void)?
    /// A web page Arc delivered, run for real (EarendelWindow opens it).
    var onLive: ((ArtifactRow) -> Void)?
    let client: WorkspaceClient
    let search = SidebarSearchField(placeholder: L("Cerca negli artefatti…"))
    let preview = ArtifactPreviewView(frame: .zero)
    let status = label("", size: 12, color: ArtifactsPalette.quiet)
    private(set) var rows: [ArtifactRow] = []
    /// nil: not asked yet; false: this host has no artifacts route.
    private(set) var available: Bool?
    private(set) var kind = "all"
    private(set) var chips: [ArtifactChip] = []
    private let list = NSStackView()
    private let empty = NSStackView()
    private let emptyTitle = label("", size: 17, weight: .semibold)
    private let emptyText = NSTextField(wrappingLabelWithString: "")
    private var previewWidth: NSLayoutConstraint!
    private var pending = false
    private let session: URLSession = {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 20
        return URLSession(configuration: configuration)
    }()

    init(client: WorkspaceClient) {
        self.client = client
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        setAccessibilityElement(true)
        setAccessibilityRole(.group)
        setAccessibilityLabel(L("Artefatti"))
        let heading = label(L("Artefatti"), size: 26, weight: .bold)
        heading.setAccessibilityRole(.staticText)
        let intro = label(L("Quello che Arc ha consegnato nelle tue sessioni: programmi, file, immagini, documenti e pagine web."),
                          size: 13, color: ArtifactsPalette.quiet)
        intro.lineBreakMode = .byTruncatingTail
        intro.setContentCompressionResistancePriority(.defaultLow - 1, for: .horizontal)
        let chipRow = NSStackView()
        chipRow.spacing = 6
        chipRow.translatesAutoresizingMaskIntoConstraints = false
        for filter in artifactFilters {
            let chip = ArtifactChip(kind: filter.kind, title: filter.title)
            chip.target = self
            chip.action = #selector(choose(_:))
            chips.append(chip)
            chipRow.addArrangedSubview(chip)
        }
        search.onChange = { [weak self] _ in self?.rebuild() }
        list.orientation = .vertical
        list.alignment = .leading
        list.spacing = 8
        list.translatesAutoresizingMaskIntoConstraints = false
        let document = ArtifactsFlipped()
        document.translatesAutoresizingMaskIntoConstraints = false
        document.addSubview(list)
        let scroll = NSScrollView()
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.documentView = document
        scroll.translatesAutoresizingMaskIntoConstraints = false
        let symbol = NSImageView(image: NSImage(systemSymbolName: "square.stack.3d.up", accessibilityDescription: nil) ?? NSImage())
        symbol.symbolConfiguration = .init(pointSize: 34, weight: .light)
        symbol.contentTintColor = EarendelPalette.accent
        emptyText.font = .systemFont(ofSize: 13)
        emptyText.textColor = ArtifactsPalette.quiet
        emptyText.alignment = .center
        emptyText.preferredMaxLayoutWidth = 420
        [symbol, emptyTitle, emptyText].forEach(empty.addArrangedSubview)
        empty.orientation = .vertical
        empty.alignment = .centerX
        empty.spacing = 10
        empty.translatesAutoresizingMaskIntoConstraints = false
        preview.isHidden = true
        preview.onClose = { [weak self] in self?.closePreview() }
        preview.onLive = { [weak self] row in self?.onLive?(row) }
        [heading, intro, chipRow, search, scroll, empty, preview, status].forEach(addSubview)
        previewWidth = preview.widthAnchor.constraint(equalToConstant: 0)
        let content = safeAreaLayoutGuide
        NSLayoutConstraint.activate([
            heading.topAnchor.constraint(equalTo: content.topAnchor, constant: 18),
            heading.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 28),
            intro.topAnchor.constraint(equalTo: heading.bottomAnchor, constant: 4),
            intro.leadingAnchor.constraint(equalTo: heading.leadingAnchor),
            intro.trailingAnchor.constraint(lessThanOrEqualTo: trailingAnchor, constant: -28),
            chipRow.topAnchor.constraint(equalTo: intro.bottomAnchor, constant: 18),
            chipRow.leadingAnchor.constraint(equalTo: heading.leadingAnchor),
            chipRow.trailingAnchor.constraint(lessThanOrEqualTo: trailingAnchor, constant: -28),
            chipRow.heightAnchor.constraint(equalToConstant: 28),
            // The search sits on the title's line, so the preview never narrows the tabs.
            search.centerYAnchor.constraint(equalTo: heading.centerYAnchor),
            search.leadingAnchor.constraint(greaterThanOrEqualTo: heading.trailingAnchor, constant: 24),
            search.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -28),
            search.widthAnchor.constraint(equalToConstant: 260),
            scroll.topAnchor.constraint(equalTo: chipRow.bottomAnchor, constant: 16),
            scroll.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 20),
            scroll.trailingAnchor.constraint(equalTo: preview.leadingAnchor, constant: -8),
            scroll.bottomAnchor.constraint(equalTo: status.topAnchor, constant: -8),
            document.leadingAnchor.constraint(equalTo: scroll.contentView.leadingAnchor),
            document.trailingAnchor.constraint(equalTo: scroll.contentView.trailingAnchor),
            document.topAnchor.constraint(equalTo: scroll.contentView.topAnchor),
            list.topAnchor.constraint(equalTo: document.topAnchor, constant: 2),
            list.leadingAnchor.constraint(equalTo: document.leadingAnchor, constant: 8),
            list.trailingAnchor.constraint(equalTo: document.trailingAnchor, constant: -8),
            list.bottomAnchor.constraint(equalTo: document.bottomAnchor, constant: -8),
            empty.centerXAnchor.constraint(equalTo: scroll.centerXAnchor),
            empty.centerYAnchor.constraint(equalTo: scroll.centerYAnchor, constant: -30),
            empty.widthAnchor.constraint(lessThanOrEqualTo: scroll.widthAnchor, constant: -40),
            preview.topAnchor.constraint(equalTo: scroll.topAnchor),
            preview.bottomAnchor.constraint(equalTo: scroll.bottomAnchor),
            preview.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -20),
            previewWidth,
            status.leadingAnchor.constraint(equalTo: heading.leadingAnchor),
            status.trailingAnchor.constraint(lessThanOrEqualTo: trailingAnchor, constant: -28),
            status.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -12),
        ])
        rebuild()
    }

    required init?(coder: NSCoder) { nil }

    override func draw(_ dirtyRect: NSRect) {
        ArtifactsPalette.page.setFill()
        bounds.fill()
    }

    /// Asks the host again; called each time the page is shown.
    func reload() {
        guard !pending, !client.token.isEmpty else { return }
        pending = true
        client.request("GET", "/earendel/artifacts") { [weak self] code, value in
            guard let self else { return }
            self.pending = false
            if code == 200, let list = value?["artifacts"] as? [[String: Any]] {
                self.show(rows: list.compactMap(ArtifactRow.init))
            } else if code == 404 {
                self.show(rows: nil)
            } else {
                self.status.stringValue = L("Non riesco a leggere gli artefatti dall’host. Riprova tra poco.")
            }
        }
    }

    /// nil: the host has no artifacts route (the Python host).
    func show(rows: [ArtifactRow]?) {
        available = rows != nil
        self.rows = rows ?? []
        if let shown = preview.shown, !self.rows.contains(where: { $0.id == shown.id }) { closePreview() }
        rebuild()
    }

    @objc private func choose(_ sender: ArtifactChip) {
        kind = sender.kind
        rebuild()
    }

    func select(kind: String) {
        self.kind = kind
        rebuild()
    }

    var shownRows: [ArtifactRow] { filterArtifacts(rows, kind: kind, query: search.stringValue) }
    /// The empty state's title, or "" while rows show (ArtifactsCheck.swift).
    var emptyState: String { empty.isHidden ? "" : emptyTitle.stringValue }
    var rowViews: [ArtifactRowView] { list.arrangedSubviews.compactMap { $0 as? ArtifactRowView } }

    private func rebuild() {
        let counts = artifactCounts(rows, query: search.stringValue)
        for chip in chips {
            chip.count = counts[chip.kind] ?? 0
            chip.selected = chip.kind == kind
        }
        list.arrangedSubviews.forEach { $0.removeFromSuperview() }
        let now = Date()
        for row in shownRows {
            let view = ArtifactRowView(row: row, now: now)
            view.selected = preview.shown?.id == row.id
            view.onAction = { [weak self] action, row in self?.perform(action, row) }
            list.addArrangedSubview(view)
            view.widthAnchor.constraint(equalTo: list.widthAnchor).isActive = true
        }
        let (title, text): (String, String)
        if available == false {
            (title, text) = (L("Pagina non disponibile"), L("Questo motore non elenca gli artefatti. Con il motore predefinito di Earendel compaiono qui."))
        } else if rows.isEmpty {
            (title, text) = (L("Ancora nessun artefatto"),
                             L("Quando Arc consegna un lavoro verificato dall’host, qui trovi i programmi, i file, le immagini, i documenti e le pagine web che ha prodotto, con il link alla conversazione."))
        } else if shownRows.isEmpty {
            (title, text) = (L("Nessun risultato"), L("Nessun artefatto corrisponde a questa ricerca o a questo filtro."))
        } else {
            (title, text) = ("", "")
        }
        emptyTitle.stringValue = title
        emptyText.stringValue = text
        empty.isHidden = title.isEmpty
    }

    private func perform(_ action: String, _ row: ArtifactRow) {
        status.stringValue = ""
        switch action {
        case "chat":
            if let chat = row.chatID { onOpenChat?(chat) }
        case "preview":
            openPreview(row)
        case "open", "reveal":
            guard let url = artifactURL(row) else {
                status.stringValue = L("\(row.name) non è più dove Arc l’ha consegnato.")
                return
            }
            if action == "open" {
                if !NSWorkspace.shared.open(url) { status.stringValue = L("Nessuna app apre \(row.name).") }
            } else {
                NSWorkspace.shared.activateFileViewerSelecting([url])
            }
        case "desktop":
            copyToDesktop(row)
        default:
            break
        }
    }

    private func authorized(_ method: String, _ path: String) -> URLRequest {
        var request = URLRequest(url: URL(string: "http://127.0.0.1:47321\(path)")!)
        request.httpMethod = method
        request.setValue("Bearer \(client.token)", forHTTPHeaderField: "Authorization")
        return request
    }

    func openPreview(_ row: ArtifactRow) {
        guard row.preview != nil else { return }
        showPreviewPanel()
        preview.message(row, L("Carico l’anteprima…"))
        rebuildSelection(row.id)
        session.dataTask(with: authorized("GET", "/earendel/artifacts/\(row.id)/content")) { [weak self] data, response, _ in
            let code = (response as? HTTPURLResponse)?.statusCode ?? 0
            DispatchQueue.main.async {
                guard let self, self.preview.shown?.id == row.id else { return }
                if code == 200, let data { self.preview.present(row, bytes: data) } else {
                    self.preview.message(row, code == 404 ? L("Il file non è più dove Arc l’ha consegnato.") : L("L’anteprima non è disponibile."))
                }
            }
        }.resume()
    }

    func showPreviewPanel() {
        preview.isHidden = false
        previewWidth.constant = min(420, max(300, bounds.width * 0.4))
    }

    func closePreview() {
        preview.isHidden = true
        previewWidth.constant = 0
        preview.clear()
        rebuildSelection(nil)
    }

    private func rebuildSelection(_ id: String?) {
        for case let view as ArtifactRowView in list.arrangedSubviews { view.selected = view.row.id == id }
    }

    private func copyToDesktop(_ row: ArtifactRow) {
        status.stringValue = L("Copio \(row.name) sulla Scrivania…")
        session.dataTask(with: authorized("POST", "/earendel/artifacts/\(row.id)/desktop")) { [weak self] data, response, _ in
            let code = (response as? HTTPURLResponse)?.statusCode ?? 0
            let value = data.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }
            DispatchQueue.main.async {
                guard let self else { return }
                if code == 200, let name = value?["name"] as? String {
                    self.status.stringValue = L("Copiato sulla Scrivania come «\(name)».")
                } else {
                    self.status.stringValue = desktopFailure(value?["reason"] as? String, name: row.name)
                }
            }
        }.resume()
    }
}

/// The page's sentence for a refused Desktop copy.
func desktopFailure(_ reason: String?, name: String) -> String {
    switch reason {
    case "not_found": return L("\(name) non è più dove Arc l’ha consegnato.")
    case "unsafe_bundle": return L("\(name) contiene collegamenti a file esterni: per sicurezza non lo copio.")
    case "too_large": return L("\(name) è troppo grande per la copia sulla Scrivania.")
    case "name_unavailable": return L("Sulla Scrivania ci sono già troppe copie di \(name).")
    case "desktop_unavailable": return L("La Scrivania non è raggiungibile.")
    default: return L("Non sono riuscito a copiare \(name) sulla Scrivania.")
    }
}

/// Puts the page over the chat area of the work window, hidden until the sidebar row opens it.
/// Its background runs under the title bar (no grey bar); its content starts below it.
func attachArtifactsPage(root: NSView, over chat: NSView, client: WorkspaceClient) -> ArtifactsPageView {
    let page = ArtifactsPageView(client: client)
    page.isHidden = true
    root.addSubview(page, positioned: .above, relativeTo: chat)
    NSLayoutConstraint.activate([
        page.leadingAnchor.constraint(equalTo: chat.leadingAnchor),
        pageTrailing(page, on: chat),
        page.topAnchor.constraint(equalTo: root.topAnchor),
        page.bottomAnchor.constraint(equalTo: chat.bottomAnchor),
    ])
    return page
}
