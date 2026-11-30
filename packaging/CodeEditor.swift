import Cocoa
import UniformTypeIdentifiers
import WebKit

/// The Files panel's editor (founder, 2026-11-30): the selected text file in CodeMirror 6 (the editor
/// of the chat's code blocks, Resources/code-editor, packaging/code-editor/build.sh), with line
/// numbers, colours, find (⌘F), go to line (⌘L), folding, soft wrap (⌥Z) and save (⌘S or Save).
/// The rules are here, without WebKit, so ProjectPanelCheck runs them headless: what a file is
/// (text, binary, too large, an image for Quick Look), where a save may write, what an edit does
/// when the file is left or changes on disk, and the page's messages.

// MARK: - Colours

/// One palette for light and dark: the chat's code-block colours (CodeMirror's default style in
/// light, One Dark in dark), with the few One Dark hues that missed AA on its active line or gutter
/// lifted until every colour reaches 4.5:1 on each ground it is drawn on.
enum CodePalette {
    static let light: [String: String] = [
        "background": "#ffffff", "gutter": "#f6f8fa", "activeLine": "#f2f5f8", "selection": "#cfe3ff", "match": "#ffe69a",
        "text": "#1f2328", "gutterText": "#636c76",
        "keyword": "#770088", "string": "#aa1111", "comment": "#8a4500", "number": "#116644", "type": "#007a4d",
        "function": "#0000ff", "constant": "#221199", "property": "#2f5d8a", "tag": "#117700", "meta": "#555555",
        "link": "#2346c8", "invalid": "#c00000",
    ]
    static let dark: [String: String] = [
        "background": "#282c34", "gutter": "#21252b", "activeLine": "#2c313a", "selection": "#3e4451", "match": "#5a4a1e",
        "text": "#abb2bf", "gutterText": "#99a1b0",
        "keyword": "#d08ae6", "string": "#98c379", "comment": "#8f99ab", "number": "#d19a66", "type": "#e5c07b",
        "function": "#61afef", "constant": "#d19a66", "property": "#e9888f", "tag": "#e9888f", "meta": "#8f99ab",
        "link": "#61afef", "invalid": "#ff7b72",
    ]
    /// The grounds text is drawn on, and the colours drawn on them.
    static let grounds = ["background", "gutter", "activeLine"]
    static let foregrounds = ["text", "gutterText", "keyword", "string", "comment", "number", "type", "function",
                              "constant", "property", "tag", "meta", "link", "invalid"]

    static func colors(dark: Bool) -> [String: String] { dark ? Self.dark : light }

    /// WCAG 2 contrast ratio of two "#rrggbb" colours; 1 for anything unreadable.
    static func contrast(_ a: String, _ b: String) -> Double {
        func luminance(_ hex: String) -> Double? {
            let digits = hex.hasPrefix("#") ? String(hex.dropFirst()) : hex
            guard digits.count == 6, let value = Int(digits, radix: 16) else { return nil }
            let channels = [(value >> 16) & 0xff, (value >> 8) & 0xff, value & 0xff].map { Double($0) / 255 }
            let linear = channels.map { $0 <= 0.03928 ? $0 / 12.92 : pow(($0 + 0.055) / 1.055, 2.4) }
            return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
        }
        guard let x = luminance(a), let y = luminance(b) else { return 1 }
        return (max(x, y) + 0.05) / (min(x, y) + 0.05)
    }
}

// MARK: - What a file is

/// How the left of Files shows a file.
enum FilePreviewKind: Equatable {
    /// Text in the editor; `crlf` when every line ended in CR LF (the editor shows LF, a save puts CR LF back).
    case text(String, crlf: Bool)
    /// Images, PDF, audio and video: Quick Look, as before.
    case quickLook
    case binary
    case tooLarge
}

enum EditorText {
    /// Larger files are not opened in the editor (CodeMirror draws only what is on screen, but the
    /// text still crosses to the page in one message).
    static let limit = 10 * 1024 * 1024

    /// What `url` shows as: Quick Look's types by their content type, else text when it is UTF-8
    /// without NUL bytes, else binary. Nothing is run; at most `limit` + 1 bytes are read.
    static func kind(of url: URL) -> FilePreviewKind {
        let type = (try? url.resourceValues(forKeys: [.contentTypeKey]).contentType) ?? UTType(filenameExtension: url.pathExtension)
        if let type, [UTType.image, .pdf, .audiovisualContent].contains(where: { type.conforms(to: $0) }), !type.conforms(to: .svg) {
            return .quickLook
        }
        guard let handle = try? FileHandle(forReadingFrom: url) else { return .binary }
        defer { try? handle.close() }
        let data = (try? handle.read(upToCount: limit + 1)) ?? Data()
        if data.count > limit { return .tooLarge }
        return decode(data)
    }

    static func decode(_ data: Data) -> FilePreviewKind {
        if data.contains(0) { return .binary }
        // Valid UTF-8 checked first; decoded without dropping a leading BOM, so a save writes it back.
        guard String(data: data, encoding: .utf8) != nil else { return .binary }
        let text = String(decoding: data, as: UTF8.self)
        let lf = text.utf8.reduce(0) { $0 + ($1 == 10 ? 1 : 0) }
        let crlf = lf > 0 && text.components(separatedBy: "\r\n").count - 1 == lf
        return .text(crlf ? text.replacingOccurrences(of: "\r\n", with: "\n") : text, crlf: crlf)
    }

    /// The bytes a save writes: the editor's text with the file's own line ends.
    static func encode(_ text: String, crlf: Bool) -> Data {
        Data((crlf ? text.replacingOccurrences(of: "\r\n", with: "\n").replacingOccurrences(of: "\n", with: "\r\n") : text).utf8)
    }
}

// MARK: - Where a save may write

enum ProjectFileGuard {
    /// True when `file` may be written: an existing regular file, not a link, inside `project`
    /// with no link on the way (the tree shows links as files and never follows them; a save does
    /// not either). Both sides are resolved with realpath, so /var and /private/var agree.
    static func writable(_ file: URL, project: URL) -> Bool {
        guard let root = realPath(project) else { return false }
        let base = project.standardizedFileURL.path
        let path = file.standardizedFileURL.path
        guard path.hasPrefix(base + "/") else { return false }
        // Every component from the project down to the file, by lstat: no link anywhere.
        var walked = base
        for part in path.dropFirst(base.count + 1).split(separator: "/") {
            walked += "/" + part
            var info = stat()
            guard lstat(walked, &info) == 0 else { return false }
            if (info.st_mode & S_IFMT) == S_IFLNK { return false }
        }
        var info = stat()
        guard lstat(path, &info) == 0, (info.st_mode & S_IFMT) == S_IFREG else { return false }
        guard let parent = realPath(file.deletingLastPathComponent()) else { return false }
        return parent == root || parent.hasPrefix(root + "/")
    }

    static func realPath(_ url: URL) -> String? {
        guard let resolved = realpath(url.path, nil) else { return nil }
        defer { free(resolved) }
        return String(cString: resolved)
    }
}

// MARK: - The page's messages

/// What the editor page may say; anything else is dropped with one log line.
enum EditorMessage: Equatable {
    case ready
    case dirty(Bool)
    case save(String)
    case wrap(Bool)

    init?(_ body: Any) {
        guard let value = body as? [String: Any], let type = value["type"] as? String else {
            NSLog("Earendel: editor message without a type ignored")
            return nil
        }
        switch type {
        case "ready": self = .ready
        case "dirty":
            guard let dirty = value["dirty"] as? Bool else { NSLog("Earendel: editor dirty message without a flag ignored"); return nil }
            self = .dirty(dirty)
        case "save":
            guard let text = value["text"] as? String else { NSLog("Earendel: editor save message without text ignored"); return nil }
            self = .save(text)
        case "wrap":
            guard let wrap = value["wrap"] as? Bool else { NSLog("Earendel: editor wrap message without a flag ignored"); return nil }
            self = .wrap(wrap)
        default:
            NSLog("Earendel: unknown editor message %@ ignored", type)
            return nil
        }
    }
}

// MARK: - The edit's rules

/// What the person chose when an edited file is left.
enum LeaveChoice: Equatable { case save, discard, cancel }
/// What the person chose when the file changed on disk under an edit.
enum ConflictChoice: Equatable { case keepMine, takeDisk }

/// The editor page as the rules see it (the WKWebView, or a fake in the checks).
protocol EditorPage: AnyObject {
    func open(text: String, name: String, readOnly: Bool, wrap: Bool)
    func replace(text: String)
    func currentText(_ done: @escaping (String?) -> Void)
    func setReadOnly(_ value: Bool)
    func setWrap(_ value: Bool)
    func markSaved()
}

/// A file as last read or written: changes when anyone writes it.
struct DiskStamp: Equatable {
    let modified: Date?
    let size: Int?
    let inode: Int?

    init?(_ url: URL) {
        var copy = url
        copy.removeAllCachedResourceValues()
        guard let values = try? copy.resourceValues(forKeys: [.contentModificationDateKey, .fileSizeKey, .fileResourceIdentifierKey, .isRegularFileKey]),
              values.isRegularFile == true else { return nil }
        modified = values.contentModificationDate
        size = values.fileSize
        var info = stat()
        inode = lstat(url.path, &info) == 0 ? Int(info.st_ino) : nil
    }
}

/// The open file, its edit and the rules around it. Pure of AppKit: the prompts are closures the
/// panel sets to NSAlerts and the checks set to answers.
final class FileEditor {
    let page: EditorPage
    private(set) var file: URL?
    private(set) var project: URL?
    private(set) var dirty = false { didSet { if dirty != oldValue { onDirtyChange?(dirty) } } }
    private(set) var crlf = false
    private(set) var stamp: DiskStamp?
    /// The last refusal or failure of a save, for the bar's one line; nil when the last save worked.
    private(set) var problem: String?
    var wrap = false { didSet { page.setWrap(wrap) } }
    /// A job of the open chat runs: the editor is read-only and says why.
    var arcWorking = false { didSet { if arcWorking != oldValue { page.setReadOnly(arcWorking) } } }
    var askLeave: (String) -> LeaveChoice = { _ in .cancel }
    var askConflict: (String) -> ConflictChoice = { _ in .keepMine }
    var onDirtyChange: ((Bool) -> Void)?
    /// After a save or a reload: the bar redraws.
    var onChange: (() -> Void)?

    init(page: EditorPage) { self.page = page }

    /// Shows `text` of `file` (the panel decided it is text); a new file starts clean.
    func open(_ file: URL, project: URL?, text: String, crlf: Bool) {
        self.file = file
        self.project = project
        self.crlf = crlf
        stamp = DiskStamp(file)
        dirty = false
        problem = nil
        page.open(text: text, name: file.lastPathComponent, readOnly: arcWorking, wrap: wrap)
        onChange?()
    }

    /// The editor no longer shows a file (a folder, an image, nothing chosen).
    func close() {
        file = nil
        stamp = nil
        dirty = false
        problem = nil
        onChange?()
    }

    func handle(_ message: EditorMessage) {
        switch message {
        case .ready: break
        case .dirty(let value): if file != nil { dirty = value }
        case .save(let text): _ = save(text)
        case .wrap(let value): wrap = value
        }
    }

    /// Why a save of the open file is refused now, or nil.
    func refusal() -> String? {
        guard let file else { return L("Nessun file aperto.") }
        if arcWorking { return L("Arc sta lavorando a questo progetto: il file si può salvare quando ha finito.") }
        guard let project, ProjectFileGuard.writable(file, project: project) else {
            return L("Questo file non si può salvare da qui: è fuori dal progetto o è un collegamento.")
        }
        return nil
    }

    /// Writes `text` to the open file, keeping its permissions and line ends; true when written.
    @discardableResult
    func save(_ text: String) -> Bool {
        if let refusal = refusal() {
            problem = refusal
            NSLog("Earendel: editor save refused for %@", file?.path ?? "-")
            onChange?()
            return false
        }
        guard let file else { return false }
        let permissions = (try? FileManager.default.attributesOfItem(atPath: file.path))?[.posixPermissions]
        do {
            try EditorText.encode(text, crlf: crlf).write(to: file, options: .atomic)
            if let permissions { try? FileManager.default.setAttributes([.posixPermissions: permissions], ofItemAtPath: file.path) }
        } catch {
            problem = L("Salvataggio non riuscito: \(error.localizedDescription)")
            NSLog("Earendel: editor save of %@ failed: %@", file.path, error.localizedDescription)
            onChange?()
            return false
        }
        stamp = DiskStamp(file)
        problem = nil
        dirty = false
        page.markSaved()
        onChange?()
        return true
    }

    /// Save as the bar's button or a prompt asks: the page's text, then the write.
    func saveCurrent(_ done: @escaping (Bool) -> Void = { _ in }) {
        if let refusal = refusal() { problem = refusal; onChange?(); done(false); return }
        page.currentText { [weak self] text in
            guard let self, let text else { done(false); return }
            done(self.save(text))
        }
    }

    /// Before the open file leaves (another file, another chat, the Files tab closing): with no
    /// edit, at once; with one, the person chooses Save, Don't Save or (when `cancellable`) Cancel.
    /// `proceed` runs only when the file may leave.
    func confirmLeave(cancellable: Bool = true, _ proceed: @escaping () -> Void) {
        guard dirty, let file else { proceed(); return }
        var choice = askLeave(file.lastPathComponent)
        if choice == .cancel && !cancellable { choice = .save }
        switch choice {
        case .cancel: return
        case .discard:
            dirty = false
            proceed()
        case .save:
            saveCurrent { [weak self] saved in
                // A refused save keeps the edit when the person may stay; otherwise it is lost, logged.
                if saved || !cancellable {
                    if !saved { NSLog("Earendel: unsaved edit of %@ left after a refused save", file.path) }
                    self?.dirty = false
                    proceed()
                }
            }
        }
    }

    /// What the 10-second refresh found on disk.
    enum DiskOutcome: Equatable { case unchanged, reloaded, kept, took, gone }

    /// The tree's refresh: the file changed on disk. Without an edit the new text shows (scroll kept,
    /// nothing if identical); under an edit the person chooses, never a silent overwrite.
    @discardableResult
    func checkDisk() -> DiskOutcome {
        guard let file else { return .unchanged }
        let now = DiskStamp(file)
        guard now != stamp else { return .unchanged }
        guard now != nil, case .text(let text, let crlf) = EditorText.kind(of: file) else {
            if dirty { stamp = now; return .kept }
            close()
            return .gone
        }
        let edited = dirty
        if edited, askConflict(file.lastPathComponent) == .keepMine {
            // Asked once for this version on disk; a save then writes the person's text.
            stamp = now
            return .kept
        }
        self.crlf = crlf
        stamp = now
        dirty = false
        page.replace(text: text)
        page.markSaved()
        onChange?()
        return edited ? .took : .reloaded
    }
}

// MARK: - The view

/// The editor's bar (file name with the unsaved dot, the read-only line, wrap, Save) over the page.
final class CodeEditorView: NSView, EditorPage, WKNavigationDelegate {
    static let messageName = "earendelEditor"
    let name = NSTextField(labelWithString: "")
    let status = NSTextField(labelWithString: "")
    let wrapButton = NSButton()
    let saveButton = NSButton()
    private(set) var web: WKWebView?
    private(set) lazy var editor = FileEditor(page: self)
    private var ready = false
    private var pending: [() -> Void] = []

    /// The editor's folder: Resources/code-editor in the app.
    static var resources: URL? = Bundle.main.resourceURL?.appendingPathComponent("code-editor", isDirectory: true)
    /// The page has said it is ready (its script ran).
    var isReady: Bool { ready }

    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        name.font = .systemFont(ofSize: 12, weight: .medium)
        name.lineBreakMode = .byTruncatingMiddle
        name.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        status.font = .systemFont(ofSize: 11)
        status.textColor = .secondaryLabelColor
        status.lineBreakMode = .byTruncatingTail
        status.setContentCompressionResistancePriority(.init(1), for: .horizontal)
        wrapButton.image = NSImage(systemSymbolName: "text.word.spacing", accessibilityDescription: L("A capo automatico"))
        wrapButton.setButtonType(.pushOnPushOff)
        wrapButton.isBordered = false
        wrapButton.imagePosition = .imageOnly
        wrapButton.toolTip = L("A capo automatico (⌥Z)")
        wrapButton.setAccessibilityLabel(L("A capo automatico"))
        wrapButton.target = self
        wrapButton.action = #selector(wrapPressed(_:))
        saveButton.title = L("Salva")
        saveButton.bezelStyle = .rounded
        saveButton.controlSize = .small
        saveButton.font = .systemFont(ofSize: 11)
        saveButton.toolTip = L("Salva il file (⌘S)")
        saveButton.target = self
        saveButton.action = #selector(savePressed(_:))
        let bar = NSStackView(views: [name, status, NSView(), wrapButton, saveButton])
        bar.spacing = 8
        bar.alignment = .centerY
        bar.edgeInsets = NSEdgeInsets(top: 0, left: 10, bottom: 0, right: 8)
        let configuration = WKWebViewConfiguration()
        configuration.userContentController.add(WeakEditorHandler(self), name: Self.messageName)
        configuration.websiteDataStore = .nonPersistent()
        let web = WKWebView(frame: .zero, configuration: configuration)
        web.navigationDelegate = self
        web.setAccessibilityLabel(L("Editor del file"))
        self.web = web
        [bar, web].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; addSubview($0) }
        NSLayoutConstraint.activate([
            bar.topAnchor.constraint(equalTo: topAnchor), bar.leadingAnchor.constraint(equalTo: leadingAnchor),
            bar.trailingAnchor.constraint(equalTo: trailingAnchor), bar.heightAnchor.constraint(equalToConstant: 28),
            web.topAnchor.constraint(equalTo: bar.bottomAnchor), web.bottomAnchor.constraint(equalTo: bottomAnchor),
            web.leadingAnchor.constraint(equalTo: leadingAnchor), web.trailingAnchor.constraint(equalTo: trailingAnchor),
        ])
        editor.onChange = { [weak self] in self?.describe() }
        if let folder = Self.resources, FileManager.default.fileExists(atPath: folder.appendingPathComponent("editor.html").path) {
            web.loadFileURL(folder.appendingPathComponent("editor.html"), allowingReadAccessTo: folder)
        } else {
            NSLog("Earendel: the code editor's resources are missing")
        }
        describe()
    }

    required init?(coder: NSCoder) { nil }

    /// The bar: «● name» while edited, the read-only or refused-save line, Save enabled when it can.
    func describe() {
        let file = editor.file?.lastPathComponent ?? ""
        name.stringValue = editor.dirty ? "● " + file : file
        name.toolTip = editor.dirty ? L("Modifiche non salvate") : editor.file?.path
        if editor.arcWorking {
            status.stringValue = L("Arc sta lavorando a questo progetto")
        } else {
            status.stringValue = editor.problem ?? ""
        }
        status.textColor = editor.problem != nil && !editor.arcWorking ? .systemRed : .secondaryLabelColor
        saveButton.isEnabled = editor.file != nil && editor.dirty && !editor.arcWorking
        wrapButton.state = editor.wrap ? .on : .off
        wrapButton.contentTintColor = editor.wrap ? EarendelPalette.accent : SidebarPalette.quiet
    }

    @objc private func savePressed(_ sender: Any?) { editor.saveCurrent() }
    @objc private func wrapPressed(_ sender: Any?) { editor.wrap.toggle(); describe() }

    func received(_ body: Any) {
        guard let message = EditorMessage(body) else { return }
        if message == .ready {
            ready = true
            applyTheme()
            let queued = pending
            pending = []
            queued.forEach { $0() }
        }
        editor.handle(message)
        describe()
    }

    // MARK: EditorPage

    private func run(_ script: String, _ arguments: [String: Any] = [:], _ done: ((Any?) -> Void)? = nil) {
        let call: () -> Void = { [weak self] in
            self?.web?.callAsyncJavaScript(script, arguments: arguments, in: nil, in: .page) { result in
                switch result {
                case .success(let value): done?(value)
                case .failure(let error):
                    NSLog("Earendel: editor call failed: %@", error.localizedDescription)
                    done?(nil)
                }
            }
        }
        if ready { call() } else { pending.append(call) }
    }

    func open(text: String, name: String, readOnly: Bool, wrap: Bool) {
        // A newer file replaces a queued one.
        if !ready { pending.removeAll() }
        run("EarendelEditor.open(text, name, {readOnly: readOnly, wrap: wrap, lang: lang})",
            ["text": text, "name": name, "readOnly": readOnly, "wrap": wrap, "lang": L10n.language])
    }

    func replace(text: String) { run("EarendelEditor.replace(text)", ["text": text]) }
    func setReadOnly(_ value: Bool) { run("EarendelEditor.setReadOnly(value)", ["value": value]); describe() }
    func setWrap(_ value: Bool) { run("EarendelEditor.setWrap(value)", ["value": value]) }
    func markSaved() { run("EarendelEditor.markSaved()") }

    func currentText(_ done: @escaping (String?) -> Void) {
        run("return EarendelEditor.text()") { value in done(value as? String) }
    }

    func find() { run("EarendelEditor.find()") }

    // MARK: Appearance

    private func applyTheme() {
        let dark = effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        run("EarendelEditor.theme(palette)", ["palette": CodePalette.colors(dark: dark)])
    }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        if ready { applyTheme() }
    }

    // MARK: Navigation: the page never leaves its own file.

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let url = navigationAction.request.url
        let own = url?.isFileURL == true && url?.lastPathComponent == "editor.html"
        if !own { NSLog("Earendel: editor navigation to %@ blocked", url?.absoluteString ?? "-") }
        decisionHandler(own ? .allow : .cancel)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        NSLog("Earendel: the code editor's page stopped; reloading it")
        ready = false
        webView.reload()
    }
}

/// The message handler without a retain cycle (the configuration keeps its handlers).
private final class WeakEditorHandler: NSObject, WKScriptMessageHandler {
    weak var view: CodeEditorView?
    init(_ view: CodeEditorView) { self.view = view }
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        view?.received(message.body)
    }
}
