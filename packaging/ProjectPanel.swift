import Cocoa
import Quartz
import UniformTypeIdentifiers

/// The side panel's Files section: the session's project folder as a read-only tree on the right,
/// the selected file's preview on the left. The terminals (TerminalDockView) are made here and shown
/// in the bottom section or the panel's Terminal tab: the first terminal tab is «Comandi di Arc»
/// (TerminalPage.swift embedded: what Arc did in this session, with Ferma); the others are the
/// person's shell in the project folder (ShellTerminal.swift), each with Stop (Ctrl-C).

// MARK: - The tree

/// One file or folder of the project. Children are read when a folder opens, never through a link
/// (a symbolic link shows as a file and is not followed out of the project).
final class ProjectNode: NSObject {
    let url: URL
    let name: String
    let isFolder: Bool
    private var loaded: [ProjectNode]?
    /// Names Earendel and git keep for themselves, and Finder's litter.
    static let hidden: Set<String> = [".earendel", ".earendel-tmp", ".git", ".DS_Store"]
    static let limit = 2_000

    init(url: URL) {
        self.url = url
        name = url.lastPathComponent
        let values = try? url.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey])
        isFolder = values?.isDirectory == true && values?.isSymbolicLink != true
    }

    /// Folders first, then files, each in Finder's order; at most `limit`.
    var children: [ProjectNode] {
        if let loaded { return loaded }
        let entries = (try? FileManager.default.contentsOfDirectory(at: url, includingPropertiesForKeys: [.isDirectoryKey, .isSymbolicLinkKey])) ?? []
        let nodes = entries.filter { !Self.hidden.contains($0.lastPathComponent) }.prefix(Self.limit).map(ProjectNode.init)
        let sorted = nodes.sorted { a, b in
            a.isFolder != b.isFolder ? a.isFolder : a.name.localizedStandardCompare(b.name) == .orderedAscending
        }
        loaded = sorted
        return sorted
    }

    /// A file that would run if opened: executable bit, an app or script type, a bundle.
    static func runnable(_ url: URL) -> Bool {
        if FileManager.default.isExecutableFile(atPath: url.path) { return true }
        let risky: Set<String> = ["app", "command", "tool", "sh", "zsh", "bash", "pkg", "mpkg", "workflow", "scpt", "applescript", "terminal", "webloc", "inetloc", "jar", "py", "rb", "pl", "js"]
        if risky.contains(url.pathExtension.lowercased()) { return true }
        guard let type = try? url.resourceValues(forKeys: [.contentTypeKey]).contentType else { return false }
        return type.conforms(to: .executable) || type.conforms(to: .application) || type.conforms(to: .script) || type.conforms(to: .applicationBundle)
    }

    /// A document "Apri" may hand to its app: an allowlist of types that are read, never run (text
    /// and source as text, images, PDF, JSON, CSV, RTF, audio and video), and never something
    /// [`runnable`] finds. Anything else (HTML, .fileloc, .url, unknown types) is only shown in the
    /// Finder, where macOS's own checks apply (security review of the panel, 2026-11-01).
    static func openable(_ url: URL) -> Bool {
        if runnable(url) { return false }
        let type = (try? url.resourceValues(forKeys: [.contentTypeKey]).contentType) ?? UTType(filenameExtension: url.pathExtension)
        guard let type else { return false }
        return openableType(type)
    }

    /// The allowlist itself: SVG and other XML are excluded (an SVG is an image that can carry scripts).
    static func openableType(_ type: UTType) -> Bool {
        let safe: [UTType] = [.plainText, .image, .pdf, .json, .commaSeparatedText, .rtf, .audiovisualContent]
        let never: [UTType] = [.html, .svg, .xml, .internetLocation, .url, .fileURL, .aliasFile, .symbolicLink]
        return safe.contains { type.conforms(to: $0) } && !never.contains { type.conforms(to: $0) }
    }

    /// Checked again at the click, on the file as it is then: a regular file, not a link, whose type
    /// the system reads from the file itself (no guess from the extension), inside the allowlist.
    static func openableNow(_ url: URL) -> Bool {
        guard let values = try? url.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey, .contentTypeKey]),
              values.isRegularFile == true, values.isSymbolicLink != true, let type = values.contentType else { return false }
        return !runnable(url) && openableType(type)
    }

    /// Forgets the children read so far, so the next look reads the disk again.
    func reload() { loaded = nil }
}

/// The tree view: Spazio or a double click previews a file with Quick Look, a double click opens
/// or closes a folder; the right-click menu opens, reveals in the Finder or copies the path.
final class ProjectOutlineView: NSOutlineView, QLPreviewPanelDataSource, QLPreviewPanelDelegate {
    var selectedURL: URL? { (item(atRow: selectedRow) as? ProjectNode)?.url }

    override func keyDown(with event: NSEvent) {
        if event.charactersIgnoringModifiers == " " {
            togglePreview()
        } else {
            super.keyDown(with: event)
        }
    }

    func togglePreview() {
        guard let panel = QLPreviewPanel.shared() else { return }
        if QLPreviewPanel.sharedPreviewPanelExists() && panel.isVisible {
            panel.orderOut(nil)
        } else if selectedURL != nil {
            panel.makeKeyAndOrderFront(nil)
        }
    }

    override func acceptsPreviewPanelControl(_ panel: QLPreviewPanel!) -> Bool { true }

    override func beginPreviewPanelControl(_ panel: QLPreviewPanel!) {
        panel.dataSource = self
        panel.delegate = self
    }

    override func endPreviewPanelControl(_ panel: QLPreviewPanel!) {
        panel.dataSource = nil
        panel.delegate = nil
    }

    func numberOfPreviewItems(in panel: QLPreviewPanel!) -> Int { selectedURL == nil ? 0 : 1 }

    func previewPanel(_ panel: QLPreviewPanel!, previewItemAt index: Int) -> QLPreviewItem! {
        selectedURL.map { $0 as NSURL }
    }

    override func menu(for event: NSEvent) -> NSMenu? {
        let row = self.row(at: convert(event.locationInWindow, from: nil))
        guard row >= 0, let node = item(atRow: row) as? ProjectNode else { return nil }
        selectRowIndexes([row], byExtendingSelection: false)
        let menu = NSMenu()
        menu.autoenablesItems = false
        if !node.isFolder {
            menu.addItem(FilterMenuItem(title: L("Anteprima")) { [weak self] in self?.togglePreview() })
        }
        // Arc writes these files: a program, a script or an app is never launched from here, only
        // shown in the Finder, where macOS's own checks apply.
        if !node.isFolder, ProjectNode.openable(node.url) {
            menu.addItem(FilterMenuItem(title: L("Apri")) {
                // The file may have changed since the menu was drawn: checked again before opening.
                if ProjectNode.openableNow(node.url) {
                    NSWorkspace.shared.open(node.url)
                } else {
                    NSWorkspace.shared.activateFileViewerSelecting([node.url])
                }
            })
        }
        menu.addItem(FilterMenuItem(title: L("Mostra nel Finder")) { NSWorkspace.shared.activateFileViewerSelecting([node.url]) })
        menu.addItem(.separator())
        menu.addItem(FilterMenuItem(title: L("Copia il percorso")) {
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(node.url.path, forType: .string)
        })
        return menu
    }
}

// MARK: - The panel

/// The side panel's Files (founder, 2026-11-30): the project's tree in a column on the right with a
/// filter above it, the selected file's preview filling the left at once; before a file is chosen
/// the left says where opened files appear. The terminals (`terminals`) live in the bottom section
/// or in the panel's Terminal tab, never here.
final class ProjectPanelView: NSView, NSOutlineViewDataSource, NSOutlineViewDelegate, NSSplitViewDelegate, NSSearchFieldDelegate {
    let title = NSTextField(labelWithString: "")
    let reveal = NSButton()
    let refresh = NSButton()
    let outline = ProjectOutlineView()
    let empty = NSTextField(wrappingLabelWithString: "")
    let filter = NSSearchField()
    /// Preview on the left, tree on the right.
    let split = NSSplitView()
    /// Quick Look's view; nil only if the system cannot make one (the left then keeps its empty state).
    let preview: QLPreviewView? = {
        guard let view = QLPreviewView(frame: .zero, style: .normal) else { NSLog("Earendel: Quick Look preview view unavailable"); return nil }
        return view
    }()
    let previewEmpty = NSTextField(wrappingLabelWithString: L("I file aperti compaiono qui"))
    /// Text and source files: the editor (CodeEditor.swift); images, PDF, audio and video keep Quick Look.
    let editor = CodeEditorView(frame: .zero)
    /// The file the left shows, whatever its kind (nil: the empty state).
    private(set) var previewedURL: URL?
    /// A job of the open chat runs: the editor is read-only (the window sets it from the chat's state).
    var arcWorking = false { didSet { editor.editor.arcWorking = arcWorking; editor.describe() } }
    /// The open file has unsaved edits or not: the window puts a dot on the Files tab.
    var onUnsavedChange: ((Bool) -> Void)?
    /// The open file has unsaved edits.
    var unsaved: Bool { editor.editor.dirty }
    let terminals = TerminalDockView(frame: .zero)
    private let treeBox = NSView()
    private let previewBox = NSView()
    private(set) var folder: URL?
    private var root: ProjectNode?
    /// While the filter has words: the matching files and folders, flat, at most `ProjectNode.limit`.
    private(set) var matches: [ProjectNode]?
    private var positioned = false
    private var emptyPlacement: [NSLayoutConstraint] = []

    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        let background = NSVisualEffectView()
        background.material = .sidebar
        background.blendingMode = .behindWindow
        let ring = ParticleRing()
        title.font = .systemFont(ofSize: 11, weight: .semibold)
        title.textColor = EarendelPalette.accent
        title.lineBreakMode = .byTruncatingMiddle
        title.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        for (button, symbol, help, action) in [(reveal, "folder", L("Mostra la cartella nel Finder"), #selector(revealFolder(_:))),
                                               (refresh, "arrow.clockwise", L("Aggiorna l’elenco dei file"), #selector(reloadTree(_:)))] {
            button.image = NSImage(systemSymbolName: symbol, accessibilityDescription: help)
            button.symbolConfiguration = .init(pointSize: 12, weight: .regular)
            button.isBordered = false
            button.imagePosition = .imageOnly
            button.contentTintColor = SidebarPalette.quiet
            button.toolTip = help
            button.target = self
            button.action = action
        }
        let column = NSTableColumn(identifier: .init("file"))
        outline.addTableColumn(column)
        outline.outlineTableColumn = column
        outline.headerView = nil
        outline.style = .sourceList
        outline.rowSizeStyle = .custom
        outline.rowHeight = 30
        outline.backgroundColor = .clear
        outline.indentationPerLevel = 14
        outline.dataSource = self
        outline.delegate = self
        outline.target = self
        outline.doubleAction = #selector(openItem(_:))
        outline.setAccessibilityLabel(L("File del progetto"))
        let scroll = NSScrollView()
        scroll.documentView = outline
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        empty.font = .systemFont(ofSize: 14)
        empty.textColor = .secondaryLabelColor
        empty.alignment = .center
        filter.placeholderString = L("Filtra i file")
        filter.controlSize = .large
        filter.font = .systemFont(ofSize: 14)
        filter.sendsSearchStringImmediately = true
        filter.delegate = self
        filter.target = self
        filter.action = #selector(filterChanged(_:))
        filter.setAccessibilityLabel(L("Filtra i file del progetto"))
        filter.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        [filter, scroll].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; treeBox.addSubview($0) }
        preview?.shouldCloseWithWindow = false
        preview?.setAccessibilityLabel(L("Anteprima del file"))
        previewEmpty.font = .systemFont(ofSize: 14)
        previewEmpty.textColor = .secondaryLabelColor
        previewEmpty.alignment = .center
        ([preview, editor, previewEmpty] as [NSView?]).compactMap { $0 }.forEach { $0.translatesAutoresizingMaskIntoConstraints = false; previewBox.addSubview($0) }
        editor.editor.onDirtyChange = { [weak self] dirty in self?.onUnsavedChange?(dirty) }
        editor.editor.askLeave = { name, cancellable in Self.askLeave(name, cancellable: cancellable) }
        editor.editor.askConflict = { name in Self.askConflict(name) }
        split.isVertical = true
        split.dividerStyle = .thin
        split.delegate = self
        split.addArrangedSubview(previewBox)
        split.addArrangedSubview(treeBox)
        split.autosaveName = "EarendelFilesSplit"
        [background, ring, title, reveal, refresh, split, empty].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; addSubview($0) }
        NSLayoutConstraint.activate([
            background.topAnchor.constraint(equalTo: topAnchor),
            background.bottomAnchor.constraint(equalTo: bottomAnchor),
            background.leadingAnchor.constraint(equalTo: leadingAnchor),
            background.trailingAnchor.constraint(equalTo: trailingAnchor),
            ring.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 16),
            ring.centerYAnchor.constraint(equalTo: title.centerYAnchor),
            title.leadingAnchor.constraint(equalTo: ring.trailingAnchor, constant: 7),
            title.topAnchor.constraint(equalTo: safeAreaLayoutGuide.topAnchor, constant: 10),
            title.trailingAnchor.constraint(lessThanOrEqualTo: reveal.leadingAnchor, constant: -8),
            refresh.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -12),
            refresh.centerYAnchor.constraint(equalTo: title.centerYAnchor),
            reveal.trailingAnchor.constraint(equalTo: refresh.leadingAnchor, constant: -8),
            reveal.centerYAnchor.constraint(equalTo: title.centerYAnchor),
            split.topAnchor.constraint(equalTo: title.bottomAnchor, constant: 8),
            split.leadingAnchor.constraint(equalTo: leadingAnchor),
            split.trailingAnchor.constraint(equalTo: trailingAnchor),
            split.bottomAnchor.constraint(equalTo: bottomAnchor),
            filter.heightAnchor.constraint(equalToConstant: 32),
            filter.topAnchor.constraint(equalTo: treeBox.topAnchor, constant: 10),
            filter.leadingAnchor.constraint(equalTo: treeBox.leadingAnchor, constant: 12),
            filter.trailingAnchor.constraint(equalTo: treeBox.trailingAnchor, constant: -12),
            scroll.topAnchor.constraint(equalTo: filter.bottomAnchor, constant: 6),
            scroll.bottomAnchor.constraint(equalTo: treeBox.bottomAnchor),
            scroll.leadingAnchor.constraint(equalTo: treeBox.leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: treeBox.trailingAnchor),
            empty.centerYAnchor.constraint(equalTo: split.centerYAnchor),
            previewEmpty.centerYAnchor.constraint(equalTo: previewBox.centerYAnchor),
            previewEmpty.leadingAnchor.constraint(equalTo: previewBox.leadingAnchor, constant: 12),
            previewEmpty.trailingAnchor.constraint(equalTo: previewBox.trailingAnchor, constant: -12),
        ])
        NSLayoutConstraint.activate([
            editor.topAnchor.constraint(equalTo: previewBox.topAnchor), editor.bottomAnchor.constraint(equalTo: previewBox.bottomAnchor),
            editor.leadingAnchor.constraint(equalTo: previewBox.leadingAnchor), editor.trailingAnchor.constraint(equalTo: previewBox.trailingAnchor),
        ])
        if let preview {
            NSLayoutConstraint.activate([
                preview.topAnchor.constraint(equalTo: previewBox.topAnchor), preview.bottomAnchor.constraint(equalTo: previewBox.bottomAnchor),
                preview.leadingAnchor.constraint(equalTo: previewBox.leadingAnchor), preview.trailingAnchor.constraint(equalTo: previewBox.trailingAnchor),
            ])
        }
        showPreview(nil)
        show(folder: nil, name: nil)
    }

    required init?(coder: NSCoder) { nil }

    /// The tree takes about two fifths of the width the first time; afterwards the person's own
    /// split, which NSSplitView saves.
    override func layout() {
        super.layout()
        guard !positioned, split.bounds.width > 0 else { return }
        positioned = true
        if UserDefaults.standard.object(forKey: "NSSplitView Subview Frames EarendelFilesSplit") == nil {
            split.setPosition((split.bounds.width * 0.58).rounded(), ofDividerAt: 0)
        }
    }

    /// The terminals at the window's bottom (true: in `deck`) or out of it, for the window to place
    /// in the panel's Terminal tab. The same terminals move: their tabs, shells and Comandi di Arc
    /// stay as they were.
    func moveTerminals(toBottom bottom: Bool, deck: TerminalDeck) {
        if bottom {
            guard terminals.superview !== deck else { return }
            deck.hold(terminals)
        } else if terminals.superview === deck {
            terminals.removeFromSuperview()
        }
        terminalsBelow = bottom
    }

    /// True while the terminals are at the window's bottom.
    private(set) var terminalsBelow = false

    func show(folder: URL?, name: String?) {
        let same = folder?.standardizedFileURL == self.folder?.standardizedFileURL && root != nil
        // Another project: an edited file is saved or dropped first, while the header, tree and
        // editor still show the project it belongs to (no Cancel: the chat already changed; the
        // window asks with Cancel before it changes, ChatWindow.leaveShownChat).
        if !same { editor.editor.confirmLeave(cancellable: false) {} }
        let emptyParent = folder == nil ? split : treeBox
        if emptyPlacement.isEmpty || (folder == nil) != (self.folder == nil) {
            NSLayoutConstraint.deactivate(emptyPlacement)
            emptyPlacement = [
                empty.leadingAnchor.constraint(equalTo: emptyParent.leadingAnchor, constant: 16),
                empty.trailingAnchor.constraint(equalTo: emptyParent.trailingAnchor, constant: -16),
            ]
            NSLayoutConstraint.activate(emptyPlacement)
        }
        split.isHidden = folder == nil
        self.folder = folder
        terminals.folder = folder
        title.attributedStringValue = NSAttributedString(string: (name ?? L("Nessun progetto")).uppercased(), attributes: [
            .font: NSFont.systemFont(ofSize: 11, weight: .semibold), .kern: 1.2, .foregroundColor: EarendelPalette.accent,
        ])
        title.toolTip = folder?.path
        reveal.isEnabled = folder != nil
        refresh.isEnabled = folder != nil
        guard !same else { return }
        root = folder.map(ProjectNode.init)
        matches = nil
        filter.stringValue = ""
        outline.reloadData()
        showPreview(nil)
        describeEmpty()
    }

    private func describeEmpty() {
        if folder == nil {
            empty.stringValue = L("Questa sessione non ha ancora una cartella di progetto. Quando Arc crea dei file, li vedi qui.")
        } else if root?.children.isEmpty == true {
            empty.stringValue = L("La cartella del progetto è vuota.")
        } else if matches?.isEmpty == true {
            empty.stringValue = L("Nessun file corrisponde al filtro.")
        } else {
            empty.stringValue = ""
        }
        empty.isHidden = empty.stringValue.isEmpty
        filter.isHidden = folder == nil
        if previewedURL == nil { previewEmpty.isHidden = folder == nil || root?.children.isEmpty == true }
    }

    /// The selected file on the left, at once; a folder, a link or nothing: the quiet empty state.
    /// Only a regular file that is not a link is shown (read, never run): text in the editor,
    /// images, PDF, audio and video in Quick Look, anything else said to be binary.
    func showPreview(_ url: URL?) {
        // The tree's 10-second refresh reselects the same row: the preview stays, no reload.
        guard !reloading else { return }
        let values = try? url?.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey])
        let file = values?.isRegularFile == true && values?.isSymbolicLink != true ? url : nil
        if file == previewedURL && file != nil { return }
        // An unsaved edit is never dropped from here: whoever moves on asks first (confirmLeave).
        if unsaved && file != previewedURL { return }
        previewedURL = file
        let kind = file.map(EditorText.kind(of:))
        if case .text(let text, let ends) = kind, let file {
            editor.editor.open(file, project: folder, text: text, ends: ends)
        } else {
            editor.editor.close()
        }
        let quickLook = kind == .quickLook && preview != nil
        preview?.previewItem = quickLook ? file.map { $0 as NSURL } : nil
        preview?.isHidden = !quickLook
        editor.isHidden = { if case .text = kind { return false } else { return true } }()
        switch kind {
        case .binary?: previewEmpty.stringValue = L("File binario: nessuna anteprima.")
        case .tooLarge?: previewEmpty.stringValue = L("Il file è troppo grande per l’editor (oltre 10 MB).")
        case .quickLook? where preview == nil: previewEmpty.stringValue = L("Anteprima non disponibile.")
        default: previewEmpty.stringValue = L("I file aperti compaiono qui")
        }
        previewEmpty.isHidden = !(file == nil || kind == .binary || kind == .tooLarge || (kind == .quickLook && preview == nil))
    }

    /// Edit › Trova…, Trova successivo/precedente, Vai alla riga… and View › A capo automatico with the
    /// focus on the tree or the filter: the open file's editor answers them (EditorCommands.Router).
    override func supplementalTarget(forAction action: Selector, sender: Any?) -> Any? {
        if action == #selector(CodeEditorView.findInFile(_:)) { return editor }
        return super.supplementalTarget(forAction: action, sender: sender)
    }

    /// Before the open file leaves (another file, the Files tab closing): an edit is saved,
    /// dropped or (Cancel) kept, and `proceed` runs only when the file may leave.
    func confirmLeave(_ proceed: @escaping () -> Void) {
        editor.editor.confirmLeave(cancellable: true, proceed)
    }

    /// «Salvare le modifiche a …?» Save, Don't Save and, when the person may stay, Cancel.
    static func askLeave(_ name: String, cancellable: Bool) -> LeaveChoice {
        FileEditor.leaveChoice(FileEditor.leaveAlert(name, cancellable: cancellable).runModal())
    }

    /// The file changed on disk under an edit: the person's text or the disk's.
    static func askConflict(_ name: String) -> ConflictChoice {
        let alert = NSAlert()
        alert.messageText = L("«\(name)» è cambiato sul disco mentre lo modificavi.")
        alert.informativeText = L("Tieni le tue modifiche (un salvataggio sovrascrive la versione sul disco) o prendi la versione sul disco (le tue modifiche vanno perse).")
        alert.addButton(withTitle: L("Tieni le mie modifiche"))
        alert.addButton(withTitle: L("Usa la versione sul disco"))
        return alert.runModal() == .alertSecondButtonReturn ? .takeDisk : .keepMine
    }

    private var reloading = false

    @objc private func filterChanged(_ sender: Any?) { applyFilter() }
    func controlTextDidChange(_ obj: Notification) { applyFilter() }

    /// The filter's words narrow the tree to a flat list of the paths that hold them.
    func applyFilter() {
        let query = filter.stringValue.trimmingCharacters(in: .whitespaces).folding(options: [.caseInsensitive, .diacriticInsensitive], locale: nil)
        if query.isEmpty || root == nil {
            matches = nil
        } else if let root {
            var found: [ProjectNode] = []
            var queue = root.children
            var seen = 0
            while !queue.isEmpty, seen < ProjectNode.limit * 5, found.count < ProjectNode.limit {
                let node = queue.removeFirst()
                seen += 1
                if relativePath(node).folding(options: [.caseInsensitive, .diacriticInsensitive], locale: nil).contains(query) { found.append(node) }
                if node.isFolder { queue.append(contentsOf: node.children) }
            }
            matches = found
        }
        outline.reloadData()
        describeEmpty()
    }

    /// `node`'s path inside the project ("src/main.py").
    func relativePath(_ node: ProjectNode) -> String {
        guard let folder else { return node.name }
        let base = folder.standardizedFileURL.path + "/"
        let path = node.url.standardizedFileURL.path
        return path.hasPrefix(base) ? String(path.dropFirst(base.count)) : node.name
    }

    /// The Changes section's «open»: the file selected in the tree (its folders opened) and previewed.
    func select(path: String) {
        guard let root else { return }
        if matches != nil { filter.stringValue = ""; applyFilter() }
        var node: ProjectNode? = nil
        var level = root
        for part in path.split(separator: "/").map(String.init) {
            guard let next = level.children.first(where: { $0.name == part }) else { node = nil; break }
            node = next
            if next.isFolder { outline.expandItem(next); level = next }
        }
        guard let node else { NSLog("Earendel: changed file %@ is not in the project tree", path); return }
        let row = outline.row(forItem: node)
        guard row >= 0 else { return }
        let show = { [weak self] in
            guard let self else { return }
            self.restoringSelection = true
            self.outline.selectRowIndexes([row], byExtendingSelection: false)
            self.restoringSelection = false
            self.outline.scrollRowToVisible(row)
            self.showPreview(node.url)
        }
        // The file already open: no question, the edit stays.
        if node.url == previewedURL { show() } else { confirmLeave(show) }
    }

    /// Reads the disk again, keeping the open folders open.
    @objc func reloadTree(_ sender: Any?) {
        guard let root else { return }
        let open = Set((0..<outline.numberOfRows).compactMap { row -> URL? in
            guard let node = outline.item(atRow: row) as? ProjectNode, outline.isItemExpanded(node) else { return nil }
            return node.url
        })
        // The open file's row, even when it left the tree for a while (removed, then saved back).
        let selected = outline.selectedURL ?? previewedURL
        reloading = true
        defer {
            reloading = false
            showPreview(outline.selectedURL)
            if editor.editor.checkDisk() == .gone { previewedURL = nil; showPreview(nil) }
        }
        root.reload()
        if matches != nil { applyFilter() } else { outline.reloadData() }
        var row = 0
        while row < outline.numberOfRows {
            if let node = outline.item(atRow: row) as? ProjectNode {
                if node.isFolder, open.contains(node.url) { node.reload(); outline.expandItem(node) }
                if node.url == selected { outline.selectRowIndexes([row], byExtendingSelection: false) }
            }
            row += 1
        }
        describeEmpty()
    }

    @objc private func revealFolder(_ sender: Any?) {
        guard let folder else { return }
        NSWorkspace.shared.activateFileViewerSelecting([folder])
    }

    @objc private func openItem(_ sender: Any?) {
        guard let node = outline.item(atRow: outline.clickedRow) as? ProjectNode else { return }
        if node.isFolder {
            if outline.isItemExpanded(node) { outline.collapseItem(node) } else { outline.expandItem(node) }
        } else {
            outline.togglePreview()
        }
    }

    private var restoringSelection = false

    private func restoreSelection(_ url: URL) {
        restoringSelection = true
        defer { restoringSelection = false }
        selectRow(of: url)
    }

    private func selectRow(of url: URL?) {
        let row = (0..<outline.numberOfRows).first { (outline.item(atRow: $0) as? ProjectNode)?.url == url }
        restoringSelection = true
        defer { restoringSelection = false }
        if let row { outline.selectRowIndexes([row], byExtendingSelection: false) } else { outline.deselectAll(nil) }
    }

    // MARK: Data source

    func outlineView(_ outlineView: NSOutlineView, numberOfChildrenOfItem item: Any?) -> Int {
        if item == nil, let matches { return matches.count }
        guard let node = (item as? ProjectNode) ?? root else { return 0 }
        return node.isFolder ? node.children.count : 0
    }

    func outlineView(_ outlineView: NSOutlineView, child index: Int, ofItem item: Any?) -> Any {
        if item == nil, let matches, matches.indices.contains(index) { return matches[index] }
        guard let node = (item as? ProjectNode) ?? root, node.children.indices.contains(index) else {
            NSLog("Earendel: project tree asked for a missing row %d", index)
            return ProjectNode(url: folder ?? URL(fileURLWithPath: "/"))
        }
        return node.children[index]
    }

    func outlineView(_ outlineView: NSOutlineView, isItemExpandable item: Any) -> Bool {
        matches == nil && (item as? ProjectNode)?.isFolder == true
    }

    func outlineView(_ outlineView: NSOutlineView, viewFor tableColumn: NSTableColumn?, item: Any) -> NSView? {
        guard let node = item as? ProjectNode else { return nil }
        let cell = outlineView.makeView(withIdentifier: .init("node"), owner: self) as? NSTableCellView ?? {
            let cell = NSTableCellView()
            cell.identifier = .init("node")
            let icon = NSImageView()
            let label = NSTextField(labelWithString: "")
            label.font = .systemFont(ofSize: 14)
            label.lineBreakMode = .byTruncatingMiddle
            [icon, label].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; cell.addSubview($0) }
            cell.imageView = icon
            cell.textField = label
            NSLayoutConstraint.activate([
                icon.leadingAnchor.constraint(equalTo: cell.leadingAnchor, constant: 2),
                icon.centerYAnchor.constraint(equalTo: cell.centerYAnchor),
                icon.widthAnchor.constraint(equalToConstant: 16),
                icon.heightAnchor.constraint(equalToConstant: 16),
                label.leadingAnchor.constraint(equalTo: icon.trailingAnchor, constant: 6),
                label.trailingAnchor.constraint(equalTo: cell.trailingAnchor, constant: -4),
                label.centerYAnchor.constraint(equalTo: cell.centerYAnchor),
            ])
            return cell
        }()
        cell.textField?.stringValue = matches == nil ? node.name : relativePath(node)
        cell.imageView?.image = NSImage(systemSymbolName: node.isFolder ? "folder" : "doc", accessibilityDescription: nil)
        cell.imageView?.contentTintColor = node.isFolder ? EarendelPalette.accent : SidebarPalette.quiet
        cell.toolTip = node.url.path
        cell.setAccessibilityLabel(node.isFolder ? L("Cartella \(node.name)") : node.name)
        return cell
    }

    func outlineViewSelectionDidChange(_ notification: Notification) {
        guard !restoringSelection else { return }
        let next = outline.selectedURL
        if unsaved, let open = previewedURL, next != open, !reloading {
            // Back to the edited file's row while the person decides; then on to the chosen one.
            restoreSelection(open)
            confirmLeave { [weak self] in
                guard let self else { return }
                self.selectRow(of: next)
                self.showPreview(next)
            }
            return
        }
        showPreview(next)
        // An open Quick Look follows the selection.
        if QLPreviewPanel.sharedPreviewPanelExists(), QLPreviewPanel.shared().isVisible {
            QLPreviewPanel.shared().reloadData()
        }
    }

    // MARK: Split

    func splitView(_ splitView: NSSplitView, constrainMinCoordinate proposedMinimumPosition: CGFloat, ofSubviewAt dividerIndex: Int) -> CGFloat {
        max(proposedMinimumPosition, 60)
    }

    func splitView(_ splitView: NSSplitView, constrainMaxCoordinate proposedMaximumPosition: CGFloat, ofSubviewAt dividerIndex: Int) -> CGFloat {
        min(proposedMaximumPosition, splitView.bounds.width - 120)
    }
}

// MARK: - Terminals

/// The terminal tabs: Arc's first, then the person's shells; "+" opens a shell in the project
/// folder, Stop interrupts the shown shell's command or, on Arc's tab, stops Arc's work.
final class TerminalDockView: NSView {
    /// The tabs: Comandi di Arc first, then the shells, then "+" (SessionTabsBar, each tab as wide as
    /// its title). Live on final25 the stacked tabs, "+", Stop and "×" drew over one another.
    let tabsBar = SessionTabsBar(frame: .zero)
    var add: NSButton { tabsBar.newTab }
    let stop = NSButton()
    private let content = NSView()
    /// Where new shells start; nil: the home folder.
    var folder: URL?
    /// Arc's commands (TerminalPageView, embedded), set by the window.
    var arcView: NSView? { didSet { oldValue?.removeFromSuperview(); place(arcView); render() } }
    private(set) var shells: [(session: ShellSession?, view: ShellTerminalView, title: String)] = []
    /// The chat whose work Stop stops on Arc's tab (the window sets it from the host's answer each
    /// second); nil: Arc does not work, and Stop is off. Build d3769b0d: this Stop only interrupted
    /// shells, so on Arc's tab it was disabled while a job ran, and a hundred presses sent nothing.
    var arcChat: String? { didSet { if arcChat != oldValue { if arcChat == nil { arcStopping = false }; render() } } }
    /// Stop pressed on Arc's tab and confirmed, the chat still running: the button says so, off.
    private(set) var arcStopping = false
    /// Arc's Stop for a chat: `started` once confirmed, `done(true)` when the host took it.
    var onArcStop: ((String, @escaping () -> Void, @escaping (Bool) -> Void) -> Void)?
    /// 0 is Arc's tab, 1… the shells.
    private(set) var active = 0
    private var counter = 0
    /// Makes a shell: the real one by default, a stand-in in checks.
    var start: (URL, Int, Int) -> ShellSession? = { folder, columns, rows in ShellSession(directory: folder, columns: columns, rows: rows, extra: WorkspaceSettings.env()) }

    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        tabsBar.fitsTitles = true
        tabsBar.minTab = 64
        tabsBar.maxTab = 160
        tabsBar.setAccessibilityLabel(L("Terminali"))
        tabsBar.onSelect = { [weak self] index in self?.select(index) }
        tabsBar.onClose = { [weak self] index in self?.closeShell(index) }
        tabsBar.onNew = { [weak self] in self?.openShell() }
        add.toolTip = L("Nuovo terminale nella cartella del progetto")
        add.setAccessibilityLabel(L("Nuovo terminale"))
        stop.title = L("Stop")
        stop.image = NSImage(systemSymbolName: "stop.fill", accessibilityDescription: nil)
        stop.imagePosition = .imageLeading
        stop.symbolConfiguration = .init(pointSize: 9, weight: .regular)
        stop.bezelStyle = .rounded
        stop.controlSize = .small
        stop.target = self
        stop.action = #selector(stopPressed(_:))
        stop.setContentCompressionResistancePriority(.required, for: .horizontal)
        stop.setContentHuggingPriority(.required, for: .horizontal)
        let rule = NSBox()
        rule.boxType = .separator
        [tabsBar, stop, rule, content].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; addSubview($0) }
        NSLayoutConstraint.activate([
            tabsBar.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 8),
            tabsBar.topAnchor.constraint(equalTo: topAnchor, constant: 4),
            tabsBar.heightAnchor.constraint(equalToConstant: 28),
            tabsBar.trailingAnchor.constraint(equalTo: stop.leadingAnchor, constant: -8),
            stop.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -10),
            stop.centerYAnchor.constraint(equalTo: tabsBar.centerYAnchor),
            rule.topAnchor.constraint(equalTo: tabsBar.bottomAnchor, constant: 4),
            rule.leadingAnchor.constraint(equalTo: leadingAnchor),
            rule.trailingAnchor.constraint(equalTo: trailingAnchor),
            content.topAnchor.constraint(equalTo: rule.bottomAnchor),
            content.leadingAnchor.constraint(equalTo: leadingAnchor),
            content.trailingAnchor.constraint(equalTo: trailingAnchor),
            content.bottomAnchor.constraint(equalTo: bottomAnchor),
        ])
        render()
    }

    required init?(coder: NSCoder) { nil }

    deinit {
        closeAll()
    }

    /// Hangs up every shell (the app quitting): their programs end with them (final26).
    func closeAll() {
        shells.forEach { $0.session?.terminate() }
    }

    private func place(_ view: NSView?) {
        guard let view else { return }
        view.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(view)
        NSLayoutConstraint.activate([
            view.topAnchor.constraint(equalTo: content.topAnchor), view.bottomAnchor.constraint(equalTo: content.bottomAnchor),
            view.leadingAnchor.constraint(equalTo: content.leadingAnchor), view.trailingAnchor.constraint(equalTo: content.trailingAnchor),
        ])
    }

    /// The shown tab: Arc's, or a shell's.
    func select(_ index: Int) {
        active = min(max(0, index), shells.count)
        render()
        if active > 0 { window?.makeFirstResponder(shells[active - 1].view) }
    }

    /// The person's shell in the project folder (the home folder when the session has none).
    @discardableResult
    func openShell() -> Bool {
        // Impostazioni › Spazio di lavoro › Cartella di lavoro, when there is no project folder.
        let work = UserDefaults.standard.string(forKey: WorkspaceSettings.folderKey).map { URL(fileURLWithPath: $0, isDirectory: true) }
            .flatMap { FileManager.default.fileExists(atPath: $0.path) ? $0 : nil }
        let directory = folder ?? work ?? FileManager.default.homeDirectoryForCurrentUser
        let view = ShellTerminalView(frame: NSRect(x: 0, y: 0, width: max(content.bounds.width, 400), height: max(content.bounds.height, 200)))
        let session = start(directory, view.screen.columns, view.screen.rows)
        counter += 1
        let name = "\((ShellSession.loginShell() as NSString).lastPathComponent) \(counter)"
        place(view)
        shells.append((session, view, name))
        if let session {
            view.onInput = { [weak session] text in session?.write(text) }
            view.onResize = { [weak session] columns, rows in session?.resize(columns: columns, rows: rows) }
            session.onOutput = { [weak view] data in view?.feed(data) }
            session.onExit = { [weak self, weak view] _ in
                view?.feed(Data(L("\r\n[Shell terminata. Chiudi la tab o aprine un’altra con +.]\r\n").utf8))
                self?.render()
            }
            session.resize(columns: view.screen.columns, rows: view.screen.rows)
            if let line = ShellSession.activation(directory: directory, shell: ShellSession.loginShell()) { session.write(line) }
        } else {
            view.feed(Data(L("Non riesco ad aprire un terminale qui.\r\n").utf8))
        }
        view.toolTip = directory.path
        select(shells.count)
        return session != nil
    }

    /// Closes a shell's tab (1…), hanging the shell up.
    func closeShell(_ index: Int) {
        guard index >= 1, index <= shells.count else { return }
        let shell = shells.remove(at: index - 1)
        shell.session?.terminate()
        shell.view.removeFromSuperview()
        if active >= index { active = max(0, active - 1) }
        render()
    }

    /// The shown shell, if a shell's tab shows.
    var activeShell: ShellSession? { active > 0 ? shells[active - 1].session : nil }

    private func render() {
        let tabs = [SessionTabsBar.Tab(title: L("Comandi di Arc"), state: "idle", closable: false)] + shells.map {
            SessionTabsBar.Tab(title: $0.session?.exited == true ? $0.title + L(" · terminata") : $0.title,
                               state: $0.session?.exited == false ? "working" : "done")
        }
        tabsBar.show(tabs, active: active)
        tabsBar.needsLayout = true
        arcView?.isHidden = active != 0
        for (index, shell) in shells.enumerated() { shell.view.isHidden = active != index + 1 }
        if active == 0 {
            stop.isEnabled = arcChat != nil && !arcStopping
            stop.title = arcStopping ? L("Fermo in corso…") : L("Stop")
            stop.toolTip = arcStopping ? L("Arc si sta fermando") : arcChat == nil ? L("Arc non sta lavorando.") : L("Ferma il lavoro di Arc in questa sessione")
            stop.setAccessibilityLabel(arcStopping ? L("Fermo in corso") : L("Ferma il lavoro di Arc"))
        } else {
            stop.isEnabled = activeShell.map { !$0.exited } ?? false
            stop.title = L("Stop")
            stop.toolTip = L("Interrompe il comando in corso (Ctrl-C)")
            stop.setAccessibilityLabel(L("Interrompi il comando del terminale"))
        }
    }

    @objc private func addShell(_ sender: Any?) { openShell() }

    @objc private func stopPressed(_ sender: Any?) {
        guard active == 0 else { activeShell?.interrupt(); return }
        guard let chat = arcChat, !arcStopping else { return }
        onArcStop?(chat, { [weak self] in
            self?.arcStopping = true
            self?.render()
        }, { [weak self] took in
            // Refused or failed: Stop is on again; taken: it stays «Fermo in corso…» until Arc ends.
            if !took { self?.arcStopping = false; self?.render() }
        })
    }
}
