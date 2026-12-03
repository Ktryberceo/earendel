import Cocoa
import UniformTypeIdentifiers
import WebKit

/// The Files panel's editor (founder, 2026-11-30): the selected text file in CodeMirror 6 (the editor
/// of the chat's code blocks, Resources/code-editor, packaging/code-editor/build.sh), with line
/// numbers, colours, find (⌘F, ⌘G, ⇧⌘G), go to line (⌘L), folding, soft wrap (⌥⌘Z) and save (⌘S or Save).
/// Find, go to line and wrap are also items of the Edit and View menus (EditorCommands).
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
    /// Text in the editor, with the file's line ends (shown as LF; a save puts them back).
    case text(String, ends: LineEnds)
    /// Images, PDF, audio and video: Quick Look, as before.
    case quickLook
    case binary
    case tooLarge
}

/// A text file's line ends: LF, CR LF on every line, or mixed (shown read-only: the editor would
/// turn every one into LF on save).
enum LineEnds: Equatable { case lf, crlf, mixed }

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
        // Counted on bytes: Swift's String sees CR LF as one character.
        var cr = 0, lf = 0, pairs = 0, previous: UInt8 = 0
        for byte in data {
            if byte == 13 { cr += 1 }
            if byte == 10 { lf += 1; if previous == 13 { pairs += 1 } }
            previous = byte
        }
        if cr == 0 { return .text(text, ends: .lf) }
        if pairs == cr && pairs == lf { return .text(text.replacingOccurrences(of: "\r\n", with: "\n"), ends: .crlf) }
        return .text(text, ends: .mixed)
    }

    static func matchesAttachment(path: String, text: String, in folder: URL) -> Bool {
        let parts = path.components(separatedBy: "/")
        guard parts.allSatisfy({ !$0.isEmpty && $0 != "." && $0 != ".." }) else { return false }
        let root = folder.resolvingSymlinksInPath().standardizedFileURL
        let file = root.appendingPathComponent(path)
        guard file.resolvingSymlinksInPath().standardizedFileURL.path == file.path,
              (try? file.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile) == true,
              case .text(let content, let ends) = EditorText.kind(of: file) else { return false }
        return EditorText.encode(content, ends: ends).elementsEqual(text.utf8)
    }

    /// The bytes a save writes: the editor's text with the file's own line ends.
    static func encode(_ text: String, ends: LineEnds) -> Data {
        let plain = text.replacingOccurrences(of: "\r\n", with: "\n")
        return Data((ends == .crlf ? plain.replacingOccurrences(of: "\n", with: "\r\n") : ends == .lf ? plain : text).utf8)
    }
}

// MARK: - Where a save may write

enum ProjectFileGuard {
    /// True when `file` may be written: a regular file (or a missing leaf when recreating), inside `project`
    /// with no link on the way (the tree shows links as files and never follows them; a save does
    /// not either). Both sides are resolved with realpath, so /var and /private/var agree.
    static func writable(_ file: URL, project: URL, allowMissing: Bool = false) -> Bool {
        guard let root = realPath(project) else { return false }
        let base = project.standardizedFileURL.path
        // Standardized through its folder: standardizing drops a leading /private only for a path that
        // exists, so a deleted file under /private/var kept it and fell «outside» its own project.
        let path = file.deletingLastPathComponent().standardizedFileURL.path + "/" + file.lastPathComponent
        guard path.hasPrefix(base + "/") else { return false }
        // Every component from the project down to the file, by lstat: no link anywhere.
        var walked = base
        for part in path.dropFirst(base.count + 1).split(separator: "/") {
            walked += "/" + part
            var info = stat()
            if lstat(walked, &info) != 0 {
                guard allowMissing, walked == path, errno == ENOENT else { return false }
            } else if (info.st_mode & S_IFMT) != (walked == path ? S_IFREG : S_IFDIR) {
                return false
            }
        }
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
    case edit(String)
    case save(String)
    case wrap(Bool)

    init?(_ body: Any) {
        guard let value = body as? [String: Any], let type = value["type"] as? String else {
            NSLog("Earendel: editor message without a type ignored")
            return nil
        }
        switch type {
        case "ready": self = .ready
        case "edit":
            guard let text = value["text"] as? String else { return nil }
            self = .edit(text)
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

/// The editor page as the rules see it (the WKWebView, or a fake in the checks). Calls reach the
/// page in the order they are made.
protocol EditorPage: AnyObject {
    func open(text: String, name: String, readOnly: Bool, wrap: Bool, dirty: Bool)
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
        guard let values = try? copy.resourceValues(forKeys: [.contentModificationDateKey, .fileSizeKey, .isRegularFileKey]),
              values.isRegularFile == true else { return nil }
        modified = values.contentModificationDate
        size = values.fileSize
        var info = stat()
        inode = lstat(url.path, &info) == 0 ? Int(info.st_ino) : nil
    }
}

/// Where a save goes: the file, its project and line ends as they were when the save was chosen,
/// so a save the person chose still lands after the panel moved on.
struct SaveTarget: Equatable {
    let file: URL
    let project: URL?
    let ends: LineEnds
}

/// The open file, its edit and the rules around it. Pure of AppKit: the prompts are closures the
/// panel sets to NSAlerts and the checks set to answers.
final class FileEditor {
    let page: EditorPage
    private(set) var file: URL?
    private(set) var project: URL?
    private(set) var draft: String? {
        didSet { if (oldValue == nil) != (draft == nil) { onDirtyChange?(dirty) } }
    }
    var dirty: Bool { draft != nil }
    private(set) var ends = LineEnds.lf
    private(set) var stamp: DiskStamp?
    /// The last refusal or failure of a save, for the bar's one line; nil when the last save worked.
    private(set) var problem: String?
    var wrap = false { didSet { page.setWrap(wrap) } }
    /// A job of the open chat runs: the editor is read-only and says why.
    var arcWorking = false { didSet { if arcWorking != oldValue { page.setReadOnly(locked) } } }
    /// The file name, and whether the person may stay (Cancel); answers Save, Don't Save or Cancel.
    var askLeave: (String, Bool) -> LeaveChoice = { _, _ in .cancel }
    /// The same question as a sheet that answers later (the window's, before the shown chat changes).
    var askSwitch: (String, @escaping (LeaveChoice) -> Void) -> Void = { _, answer in answer(.cancel) }
    var askConflict: (String) -> ConflictChoice = { _ in .keepMine }
    var onDirtyChange: ((Bool) -> Void)?
    /// After a save or a reload: the bar redraws.
    var onChange: (() -> Void)?

    init(page: EditorPage) { self.page = page }

    /// Read-only: Arc works, or the file mixes line ends (a save would change every one of them).
    var locked: Bool { arcWorking || ends == .mixed }

    private var target: SaveTarget? { file.map { SaveTarget(file: $0, project: project, ends: ends) } }

    /// Shows `text` of `file` (the panel decided it is text); a new file starts clean.
    func open(_ file: URL, project: URL?, text: String, ends: LineEnds) {
        self.file = file
        self.project = project
        self.ends = ends
        stamp = DiskStamp(file)
        draft = nil
        problem = nil
        page.open(text: text, name: file.lastPathComponent, readOnly: locked, wrap: wrap, dirty: false)
        onChange?()
    }

    /// The open file again from disk after accepting the disk version.
    @discardableResult
    func reopen() -> Bool {
        guard let file, case .text(let text, let ends) = EditorText.kind(of: file) else { close(); return false }
        open(file, project: project, text: text, ends: ends)
        return true
    }

    func restorePage() {
        if let file, let draft {
            page.open(text: draft, name: file.lastPathComponent, readOnly: locked, wrap: wrap, dirty: true)
        } else if file != nil {
            reopen()
        }
    }

    /// The editor no longer shows a file (a folder, an image, nothing chosen).
    func close() {
        file = nil
        stamp = nil
        draft = nil
        problem = nil
        onChange?()
    }

    func handle(_ message: EditorMessage) {
        switch message {
        case .ready: break
        case .edit(let text): if file != nil { draft = text }
        case .save(let text): _ = save(text)
        case .wrap(let value): wrap = value
        }
    }

    /// Why a save to `target` is refused now, or nil.
    func refusal(_ target: SaveTarget?) -> String? {
        guard let target else { return L("Nessun file aperto.") }
        if arcWorking { return L("Arc sta lavorando a questo progetto: il file si può salvare quando ha finito.") }
        if target.ends == .mixed { return L("Questo file ha fini riga miste: è aperto in sola lettura per non cambiarle.") }
        guard let project = target.project, ProjectFileGuard.writable(target.file, project: project, allowMissing: dirty) else {
            return L("Questo file non si può salvare da qui: è fuori dal progetto o è un collegamento.")
        }
        return nil
    }

    func refusal() -> String? { refusal(target) }

    /// Writes `text` to the open file (or `to`, chosen earlier), keeping its permissions and line
    /// ends; true when written. A file changed on disk since it was read asks first.
    @discardableResult
    func save(_ text: String, to chosen: SaveTarget? = nil) -> Bool {
        let target = chosen ?? self.target
        let current = target?.file == file
        if let refusal = refusal(target) {
            if current { problem = refusal; onChange?() }
            NSLog("Earendel: editor save refused for %@", target?.file.path ?? "-")
            return false
        }
        guard let target else { return false }
        if current, let disk = DiskStamp(target.file), disk != stamp, askConflict(target.file.lastPathComponent) == .takeDisk {
            reopen()
            return false
        }
        let permissions = (try? FileManager.default.attributesOfItem(atPath: target.file.path))?[.posixPermissions]
        do {
            try EditorText.encode(text, ends: target.ends).write(to: target.file, options: .atomic)
            if let permissions { try? FileManager.default.setAttributes([.posixPermissions: permissions], ofItemAtPath: target.file.path) }
        } catch {
            if current { problem = L("Salvataggio non riuscito: \(error.localizedDescription)"); onChange?() }
            NSLog("Earendel: editor save of %@ failed: %@", target.file.path, error.localizedDescription)
            return false
        }
        guard target.file == file else { return true }
        stamp = DiskStamp(target.file)
        problem = nil
        draft = nil
        page.markSaved()
        onChange?()
        return true
    }

    /// A toolbar or prompt save uses the latest edit, even while the web process is restarting.
    func saveCurrent(_ done: @escaping (Bool) -> Void = { _ in }) {
        guard let draft else { done(false); return }
        done(save(draft))
    }

    /// Before the open file leaves (another file, another chat, the Files tab closing): with no
    /// edit, at once; with one, the person chooses Save, Don't Save or (when `cancellable`) Cancel.
    /// `proceed` runs only when the file may leave; a leave that cannot wait runs it at once and
    /// the chosen save still writes the file as it was chosen.
    func confirmLeave(cancellable: Bool = true, _ proceed: @escaping () -> Void) {
        guard dirty, let target else { proceed(); return }
        let choice = askLeave(target.file.lastPathComponent, cancellable)
        switch choice {
        case .cancel where cancellable: return
        case .discard:
            dropEdit()
            proceed()
        case .save, .cancel:
            if !cancellable {
                if let draft, !save(draft, to: target) {
                    NSLog("Earendel: edit of %@ not saved on leaving", target.file.path)
                }
                draft = nil
                proceed()
                return
            }
            saveCurrent { saved in if saved { proceed() } }
        }
    }

    /// Before the shown chat changes (ChatWindow.leaveShownChat): with an edit the person answers on
    /// the window's sheet (`askSwitch`) while the chat, its tabs and Files stay as they are. Save
    /// writes first and stays when the save is refused or fails (the reason in the bar), Don't Save
    /// drops the edit, Cancel stays. `proceed` runs only when the file may leave, `stay` otherwise.
    func confirmSwitch(stay: @escaping () -> Void = {}, _ proceed: @escaping () -> Void) {
        guard dirty, let name = file?.lastPathComponent else { proceed(); return }
        askSwitch(name) { [weak self] choice in
            guard let self else { return }
            guard self.dirty else { return proceed() }
            switch choice {
            case .cancel: stay()
            case .discard:
                self.dropEdit()
                proceed()
            case .save: self.saveCurrent { saved in if saved { proceed() } else { stay() } }
            }
        }
    }

    /// Don't Save: the page shows the file as it is on disk again, clean.
    private func dropEdit() {
        draft = nil
        if let file, case .text(let text, _) = EditorText.kind(of: file) {
            page.replace(text: text)
            stamp = DiskStamp(file)
        }
        page.markSaved()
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
        guard now != nil, case .text(let text, let ends) = EditorText.kind(of: file) else {
            // Gone or no longer text: an edit stays on screen (the person may save it again if deleted), else closed.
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
        if ends != self.ends { self.ends = ends; page.setReadOnly(locked) }
        stamp = now
        draft = nil
        page.replace(text: text)
        page.markSaved()
        onChange?()
        return edited ? .took : .reloaded
    }
}

/// The quit sheet includes a running job in the same decision as the unsaved file.
extension FileEditor {
    /// «Save the changes to …?» Save, Don't Save and, when the person may stay, Cancel: the panel's
    /// question and the window's sheet before the shown chat changes.
    static func leaveAlert(_ name: String, cancellable: Bool) -> NSAlert {
        let alert = NSAlert()
        alert.messageText = L("Salvare le modifiche a «\(name)»?")
        alert.informativeText = L("Se non salvi, le modifiche vanno perse.")
        alert.addButton(withTitle: L("Salva"))
        alert.addButton(withTitle: L("Non salvare"))
        if cancellable { alert.addButton(withTitle: L("Annulla")) }
        return alert
    }

    static func leaveChoice(_ response: NSApplication.ModalResponse) -> LeaveChoice {
        switch response {
        case .alertFirstButtonReturn: return .save
        case .alertSecondButtonReturn: return .discard
        default: return .cancel
        }
    }

    func quitAlert(running: Bool) -> NSAlert? {
        guard dirty, let file else { return nil }
        let alert = NSAlert()
        alert.messageText = L("Salvare le modifiche a «\(file.lastPathComponent)»?")
        alert.informativeText = L("Se non salvi, le modifiche vanno perse.")
        if running {
            alert.informativeText += "\n\n" + L("Arc sta ancora lavorando.") + " " + L("Se esci da Earendel, il lavoro in corso si ferma.")
        }
        let save = alert.addButton(withTitle: L("Salva"))
        if arcWorking {
            alert.informativeText += "\n\n" + L("Salva ferma prima Arc in questo progetto. Se il lavoro non si ferma, il file resta aperto.")
        } else if let reason = refusal() {
            alert.informativeText += "\n\n" + reason
            save.isEnabled = false
        }
        alert.addButton(withTitle: L("Non salvare"))
        alert.addButton(withTitle: L("Annulla"))
        return alert
    }

    func answerQuit(_ response: NSApplication.ModalResponse, stopWork: (@escaping (Bool) -> Void) -> Void,
                    done: @escaping (Bool) -> Void) {
        guard response == .alertFirstButtonReturn else { return done(response == .alertSecondButtonReturn) }
        guard let draft else { return done(true) }
        guard arcWorking else { return done(save(draft)) }
        let chosenFile = file
        stopWork { confirmed in
            guard confirmed, self.file == chosenFile, self.draft == draft else {
                self.problem = L("Salvataggio sospeso. Controlla che Arc abbia finito e riprova.")
                self.onChange?()
                return done(false)
            }
            self.arcWorking = false
            done(self.save(draft))
        }
    }
}

// MARK: - The menus' commands

/// The editor's items in the app's menus (installMenus builds them here, so the checks press the same
/// items): Edit › Trova…, Trova successivo, Trova precedente, Vai alla riga…; View › A capo automatico.
/// Their keys are AppShortcuts' (remappable). They act on the editor while it or the rest of the
/// Files panel has the focus, and are off elsewhere (the chat keeps its keys). Their target finds the
/// editor from the window the key was pressed in, so they work whether or not the window is key
/// (a key sent to Earendel in the background reaches the menu before the page).
enum EditorCommands {
    /// The wrap key as the tooltip shows it ("" when turned off); the window sets it from AppShortcuts
    /// whenever the menus take their keys.
    static var wrapKeys = "⌥⌘Z"

    static func editItems() -> [NSMenuItem] {
        [item(L("Trova…"), #selector(CodeEditorView.findInFile(_:)), "f", [.command], "find"),
         item(L("Trova successivo"), #selector(CodeEditorView.findNextInFile(_:)), "g", [.command], "findNext"),
         item(L("Trova precedente"), #selector(CodeEditorView.findPreviousInFile(_:)), "G", [.command], "findPrevious"),
         item(L("Vai alla riga…"), #selector(CodeEditorView.goToLineInFile(_:)), "l", [.command], "goToLine")]
    }

    static func wrapItem() -> NSMenuItem {
        item(L("A capo automatico"), #selector(CodeEditorView.toggleLineWrap(_:)), "z", [.command, .option], "toggleWrap")
    }

    /// The items' target.
    static let router = Router()

    final class Router: NSObject, NSMenuItemValidation {
        @objc func findInFile(_ sender: Any?) { editor()?.findInFile(sender) }
        @objc func findNextInFile(_ sender: Any?) { editor()?.findNextInFile(sender) }
        @objc func findPreviousInFile(_ sender: Any?) { editor()?.findPreviousInFile(sender) }
        @objc func goToLineInFile(_ sender: Any?) { editor()?.goToLineInFile(sender) }
        @objc func toggleLineWrap(_ sender: Any?) { editor()?.toggleLineWrap(sender) }

        func validateMenuItem(_ item: NSMenuItem) -> Bool { editor()?.validateMenuItem(item) ?? false }

        /// The editor with the focus (its page, or the Files panel around it) in the window of the key
        /// being pressed, else of the key, main or front window.
        func editor() -> CodeEditorView? {
            let windows = [NSApp.currentEvent?.window, NSApp.keyWindow, NSApp.mainWindow, NSApp.orderedWindows.first]
            for window in windows.compactMap({ $0 }) {
                var responder = window.firstResponder
                while let current = responder {
                    if let editor = current as? CodeEditorView ?? current.supplementalTarget(forAction: #selector(findInFile(_:)), sender: nil) as? CodeEditorView {
                        return editor.showsFile ? editor : nil
                    }
                    responder = current.nextResponder
                }
            }
            return nil
        }
    }

    private static func item(_ title: String, _ action: Selector, _ key: String, _ modifiers: NSEvent.ModifierFlags, _ id: String) -> NSMenuItem {
        let item = NSMenuItem(title: title, action: action, keyEquivalent: key)
        item.target = router
        item.keyEquivalentModifierMask = modifiers
        item.identifier = NSUserInterfaceItemIdentifier(id)
        return item
    }
}

// MARK: - The view

/// The editor's bar (file name with the unsaved dot, the read-only line, wrap, Save) over the page.
final class CodeEditorView: NSView, EditorPage, WKNavigationDelegate, NSMenuItemValidation {
    static let messageName = "earendelEditor"
    let name = NSTextField(labelWithString: "")
    let status = NSTextField(wrappingLabelWithString: "")
    let wrapButton = NSButton()
    let saveButton = NSButton()
    private(set) var web: WKWebView?
    private(set) lazy var editor = FileEditor(page: self)
    private var documentID = UUID().uuidString
    private var attachment: (text: String, name: String, html: Bool)?
    let browserButton = NSButton()
    var onOpenHTML: ((String, String) -> Void)? { didSet { describe() } }

    /// Attachments without a matching project file retain the original download as their source.
    func showAttachment(text: String, name: String, html: Bool = false) {
        attachment = (text, name, html)
        open(text: text, name: name, readOnly: true, wrap: editor.wrap, dirty: false)
        describe()
    }

    private var ready = false
    /// The page said ready before: a later ready is a reloaded page, which gets the file again.
    private var readyBefore = false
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
        status.lineBreakMode = .byWordWrapping
        status.setContentCompressionResistancePriority(.init(1), for: .horizontal)
        wrapButton.image = NSImage(systemSymbolName: "text.word.spacing", accessibilityDescription: L("A capo automatico"))
        wrapButton.setButtonType(.pushOnPushOff)
        wrapButton.isBordered = false
        wrapButton.imagePosition = .imageOnly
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
        browserButton.title = L("Apri nel browser")
        browserButton.bezelStyle = .rounded
        browserButton.controlSize = .small
        browserButton.target = self
        browserButton.action = #selector(playHTML(_:))
        let bar = NSStackView(views: [name, NSView(), wrapButton, browserButton, saveButton])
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
        let message = NSStackView(views: [status])
        message.edgeInsets = NSEdgeInsets(top: 0, left: 10, bottom: 0, right: 8)
        [bar, message, web].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; addSubview($0) }
        NSLayoutConstraint.activate([
            bar.topAnchor.constraint(equalTo: topAnchor), bar.leadingAnchor.constraint(equalTo: leadingAnchor),
            bar.trailingAnchor.constraint(equalTo: trailingAnchor), bar.heightAnchor.constraint(equalToConstant: 28),
            message.topAnchor.constraint(equalTo: bar.bottomAnchor),
            message.leadingAnchor.constraint(equalTo: leadingAnchor), message.trailingAnchor.constraint(equalTo: trailingAnchor),
            web.topAnchor.constraint(equalTo: message.bottomAnchor), web.bottomAnchor.constraint(equalTo: bottomAnchor),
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
        let file = attachment?.name ?? editor.file?.lastPathComponent ?? ""
        browserButton.isHidden = onOpenHTML == nil || !(attachment?.html == true || ["htm", "html"].contains((file as NSString).pathExtension.lowercased()))
        name.stringValue = editor.dirty ? "● " + file : file
        name.toolTip = editor.dirty ? L("Modifiche non salvate") : editor.file?.path
        if attachment != nil {
            status.stringValue = L("Allegato in sola lettura")
        } else if let problem = editor.problem {
            status.stringValue = problem
        } else if editor.arcWorking {
            status.stringValue = L("Arc sta lavorando a questo progetto")
        } else if editor.file != nil && editor.ends == .mixed {
            status.stringValue = L("Fini riga miste: sola lettura")
        } else {
            status.stringValue = ""
        }
        status.isHidden = status.stringValue.isEmpty
        status.textColor = editor.problem != nil && !editor.arcWorking ? .systemRed : .secondaryLabelColor
        saveButton.isEnabled = editor.file != nil && editor.dirty && !editor.locked
        wrapButton.state = editor.wrap ? .on : .off
        wrapButton.toolTip = EditorCommands.wrapKeys.isEmpty ? L("A capo automatico") : L("A capo automatico") + " (" + EditorCommands.wrapKeys + ")"
        wrapButton.contentTintColor = editor.wrap ? EarendelPalette.accent : SidebarPalette.quiet
    }

    @objc private func playHTML(_ sender: Any?) {
        guard !browserButton.isHidden, let onOpenHTML else { return }
        let name = attachment?.name ?? editor.file?.lastPathComponent ?? ""
        if let attachment { onOpenHTML(attachment.text, name) }
        else { currentText { if let text = $0 { onOpenHTML(text, name) } } }
    }

    @objc private func savePressed(_ sender: Any?) { editor.saveCurrent() }
    @objc private func wrapPressed(_ sender: Any?) { editor.wrap.toggle(); describe() }

    func received(_ body: Any) {
        guard let message = EditorMessage(body) else { return }
        switch message {
        case .edit, .save:
            guard (body as? [String: Any])?["documentID"] as? String == documentID else { return }
        default: break
        }
        if message == .ready {
            ready = true
            applyTheme()
            let queued = pending
            pending = []
            queued.forEach { $0() }
            if readyBefore {
                if let attachment { showAttachment(text: attachment.text, name: attachment.name, html: attachment.html) }
                else { editor.restorePage() }
            }
            readyBefore = true
        }
        editor.handle(message)
        describe()
    }

    // MARK: EditorPage

    private func run(_ script: String, _ arguments: [String: Any] = [:], _ done: ((Any?, Bool) -> Void)? = nil) {
        let call: () -> Void = { [weak self] in
            self?.web?.callAsyncJavaScript(script, arguments: arguments, in: nil, in: .page) { result in
                switch result {
                case .success(let value): done?(value, true)
                case .failure(let error):
                    NSLog("Earendel: editor call failed: %@", error.localizedDescription)
                    done?(nil, false)
                }
            }
        }
        if ready { call() } else { pending.append(call) }
    }

    func open(text: String, name: String, readOnly: Bool, wrap: Bool, dirty: Bool) {
        // A newer file replaces a queued one.
        if !ready { pending.removeAll() }
        documentID = UUID().uuidString
        run("EarendelEditor.open(text, name, {readOnly, wrap, lang, dirty, documentID})",
            ["text": text, "name": name, "readOnly": readOnly, "wrap": wrap, "lang": L10n.language, "dirty": dirty, "documentID": documentID]) { [weak self, documentID] _, ok in
            guard !ok, let self, self.documentID == documentID, !self.editor.dirty else { return }
            self.editor.close()
        }
    }

    func replace(text: String) { run("EarendelEditor.replace(text)", ["text": text]) }
    func setReadOnly(_ value: Bool) { run("EarendelEditor.setReadOnly(value)", ["value": value]); describe() }
    func setWrap(_ value: Bool) { run("EarendelEditor.setWrap(value)", ["value": value]) }
    func markSaved() { run("EarendelEditor.markSaved()") }

    func currentText(_ done: @escaping (String?) -> Void) {
        run("return EarendelEditor.text()") { value, _ in done(value as? String) }
    }

    func find() { run("EarendelEditor.find()") }

    // MARK: Edit and View menu commands (EditorCommands.Router calls them)

    @objc func findInFile(_ sender: Any?) { focusPage(); find() }
    @objc func findNextInFile(_ sender: Any?) { focusPage(); run("EarendelEditor.findNext()") }
    @objc func findPreviousInFile(_ sender: Any?) { focusPage(); run("EarendelEditor.findPrevious()") }
    @objc func goToLineInFile(_ sender: Any?) { focusPage(); run("EarendelEditor.gotoLine()") }
    @objc func toggleLineWrap(_ sender: Any?) { editor.wrap.toggle(); describe() }

    /// A file is in the editor and shown.
    var showsFile: Bool { (editor.file != nil || attachment != nil) && !isHiddenOrHasHiddenAncestor }

    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        if item.action == #selector(toggleLineWrap(_:)) { item.state = editor.wrap ? .on : .off }
        return showsFile
    }

    private func focusPage() { if let web, window?.firstResponder !== web { window?.makeFirstResponder(web) } }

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
