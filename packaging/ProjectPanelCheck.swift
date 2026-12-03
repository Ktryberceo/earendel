import Cocoa
import WebKit

/// Checks of the project panel (tests/test_project_panel.py compiles and runs it): the terminal
/// screen fed with the sequences shells and programs write, a real /bin/sh in a pseudo-terminal in a
/// temporary folder (its folder, Stop, hang-up), the file tree of a temporary project, the terminal
/// tabs and Arc's page embedded. Laid out in windows never shown, except the one that takes real key
/// events (editorKeys): ordered in fully transparent, never key, the check never activated; no host, no model.
@main
enum ProjectPanelCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    /// Runs the main loop until `done` or the time is up.
    static func wait(_ seconds: Double, until done: () -> Bool) {
        let end = Date().addingTimeInterval(seconds)
        while !done(), Date() < end { RunLoop.main.run(until: Date().addingTimeInterval(0.02)) }
    }

    static func main() {
        _ = NSApplication.shared
        screen()
        keys()
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("earendel-panel-check-\(getpid())", isDirectory: true)
        try? FileManager.default.removeItem(at: folder)
        try! FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        shell(folder)
        if let dir = ProcessInfo.processInfo.environment["EARENDEL_CODE_EDITOR_DIR"] {
            CodeEditorView.resources = URL(fileURLWithPath: dir, isDirectory: true)
        }
        tree(folder)
        editorRules(folder)
        let previousLanguage = L10n.language
        for language in ["it", "en"] {
            L10n.language = language
            narrowEditor(folder)
        }
        L10n.language = previousLanguage
        editorPage(folder)
        tabDot()
        editorPanel(folder)
        chatSwitch(folder)
        editorKeys(folder)
        dock(folder)
        limits()
        attachmentWidth()
        panelFloor()
        print("PASS")
    }

    // MARK: Screen

    static func screen() {
        var screen = TerminalScreen(columns: 10, rows: 4)
        screen.feed("hello\r\nworld")
        expect(screen.text(0) == "hello" && screen.text(1) == "world" && screen.cursorRow == 1 && screen.cursorColumn == 5, "plain text and CR LF")
        // zsh's PROMPT_SP: "%", spaces to the last column, CR, space, CR. The deferred wrap keeps it on one line.
        screen = TerminalScreen(columns: 10, rows: 4)
        screen.feed("%         \r \r$ ")
        expect(screen.text(0) == "$" && screen.cursorRow == 0 && screen.cursorColumn == 2, "the last column waits to wrap: \(screen.text(0)) row \(screen.cursorRow)")
        screen.feed("0123456789AB")
        expect(screen.text(0) == "$ 01234567" && screen.text(1) == "89AB", "long lines wrap: \(screen.text(0))|\(screen.text(1))")
        screen.feed("\u{1b}[2J\u{1b}[H")
        expect((0..<4).allSatisfy { screen.text($0).isEmpty } && screen.cursorRow == 0 && screen.cursorColumn == 0, "clear and home")
        screen.feed("abc\u{1b}[2D\u{1b}[K")
        expect(screen.text(0) == "a", "back two, erase to the end: \(screen.text(0))")
        screen.feed("\u{1b}[3;4Hx")
        expect(screen.text(2) == "   x", "absolute position: \(screen.text(2))")
        screen.feed("\u{1b}[1;1Habcdef\u{1b}[1G\u{1b}[2P")
        expect(screen.text(0) == "cdef", "delete characters: \(screen.text(0))")
        screen.feed("\u{1b}[2@")
        expect(screen.text(0) == "  cdef", "insert characters: \(screen.text(0))")
        screen.feed("\u{1b}[1;1H\u{1b}[31mR\u{1b}[0m\u{1b}[38;5;208mX\u{1b}[38;2;1;2;3mY\u{1b}[1;4;7mZ")
        expect(screen.lines[0][0].style.foreground == .indexed(1) && screen.lines[0][1].style.foreground == .indexed(208)
               && screen.lines[0][2].style.foreground == .rgb(1, 2, 3), "colours: 16, 256, true colour")
        let z = screen.lines[0][3].style
        expect(z.bold && z.underline && z.inverse && z.foreground == .rgb(1, 2, 3), "bold, underline, inverse keep the colour")
        // Scrolling: lines leave the top for the scrollback; a scroll region keeps the rest.
        screen = TerminalScreen(columns: 10, rows: 3)
        screen.feed("1\r\n2\r\n3\r\n4\r\n5")
        expect(screen.scrollback.count == 2 && screen.text(0) == "3" && screen.text(2) == "5", "scrollback: \(screen.scrollback.count)")
        expect(screen.allText() == "1\n2\n3\n4\n5", "all text for copying: \(screen.allText())")
        screen.feed("\u{1b}[2;3r\u{1b}[3;1H\r\nnew")
        expect(screen.text(0) == "3" && screen.text(1) == "5" && screen.text(2) == "new" && screen.scrollback.count == 2,
               "a scroll region scrolls only itself: \(screen.text(0))|\(screen.text(1))|\(screen.text(2))")
        // The alternate screen (less, vim, top): the shell's screen comes back untouched.
        screen = TerminalScreen(columns: 10, rows: 3)
        screen.feed("main")
        screen.feed("\u{1b}[?1049h\u{1b}[HALT")
        expect(screen.alternate && screen.text(0) == "ALT", "alternate screen")
        screen.feed("\r\n\r\n\r\n\r\n")
        expect(screen.scrollback.isEmpty, "the alternate screen keeps no scrollback")
        screen.feed("\u{1b}[?1049l")
        expect(!screen.alternate && screen.text(0) == "main" && screen.cursorColumn == 4, "back to the main screen: \(screen.text(0))")
        // Questions the shell asks, and modes.
        screen.feed("\u{1b}[6n\u{1b}[c")
        expect(screen.replies == ["\u{1b}[1;5R", "\u{1b}[?1;2c"], "cursor position and device attributes: \(screen.replies)")
        screen.feed("\u{1b}]0;Progetto orto\u{07}\u{1b}[?1h\u{1b}[?2004h\u{1b}[?25l")
        expect(screen.title == "Progetto orto" && screen.applicationCursor && screen.bracketedPaste && !screen.cursorVisible, "title and modes")
        screen.feed("\u{1b}]2;Altro\u{1b}\\x")
        expect(screen.title == "Altro" && screen.text(0) == "mainx", "a title ended by ESC \\")
        // UTF-8 split across two reads.
        screen.feed(Data([0xc3]))
        screen.feed(Data([0xa8]))
        expect(screen.text(0) == "mainxè", "UTF-8 across reads: \(screen.text(0))")
        // A smaller window keeps the cursor's line in sight.
        screen = TerminalScreen(columns: 20, rows: 6)
        screen.feed("a\r\nb\r\nc\r\nd\r\ne")
        screen.resize(columns: 8, rows: 3)
        expect(screen.rows == 3 && screen.columns == 8 && screen.text(2) == "e" && screen.cursorRow == 2 && screen.scrollback.count == 2,
               "resize: \(screen.text(0))|\(screen.text(1))|\(screen.text(2)) cursor \(screen.cursorRow)")
        screen.feed("\u{1b}c")
        expect(screen.text(0).isEmpty && screen.rows == 3, "reset keeps the size")
    }

    static func keys() {
        expect(TerminalKey.up.bytes(applicationCursor: false) == "\u{1b}[A" && TerminalKey.up.bytes(applicationCursor: true) == "\u{1b}OA", "arrows")
        expect(TerminalKey.control("c") == "\u{03}" && TerminalKey.control("D") == "\u{04}" && TerminalKey.control("1") == nil, "control codes")
        expect(TerminalKey.paste("a\nb", bracketed: true) == "\u{1b}[200~a\rb\u{1b}[201~" && TerminalKey.paste("a\r\nb", bracketed: false) == "a\rb", "paste")
        let view = ShellTerminalView(frame: NSRect(x: 0, y: 0, width: 400, height: 200))
        var sent: [String] = []
        var size: (Int, Int)?
        view.onInput = { sent.append($0) }
        view.onResize = { size = ($0, $1) }
        func key(_ code: UInt16, _ characters: String, _ plain: String, _ flags: NSEvent.ModifierFlags = []) {
            view.keyDown(with: NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: flags, timestamp: 0, windowNumber: 0, context: nil,
                                                characters: characters, charactersIgnoringModifiers: plain, isARepeat: false, keyCode: code)!)
        }
        key(8, "\u{03}", "c", .control)
        key(126, "\u{f700}", "\u{f700}")
        key(36, "\r", "\r")
        key(51, "\u{7f}", "\u{7f}")
        key(0, "à", "à")
        expect(sent == ["\u{03}", "\u{1b}[A", "\r", "\u{7f}", "à"], "keys: \(sent.map { $0.unicodeScalars.map { String($0.value, radix: 16) } })")
        view.feed(Data("\u{1b}[6n".utf8))
        expect(sent.last == "\u{1b}[1;1R", "the view answers the shell's question")
        view.setFrameSize(NSSize(width: 600, height: 300))
        expect(size != nil && size!.0 == view.screen.columns && size!.1 == view.screen.rows && view.screen.columns > 60, "a resize tells the shell: \(String(describing: size))")
        view.feed(Data("riga uno\r\nriga due".utf8))
        view.selectAll(nil)
        expect(view.selectedText()?.hasPrefix("riga uno\nriga due") == true, "select all copies the text: \(view.selectedText() ?? "")")
    }

    // MARK: Shell

    static func shell(_ folder: URL) {
        let environment = ShellSession.environment(shell: "/bin/zsh", directory: folder, base: ["EARENDEL_TEST_ISOLATION": "1", "PATH": "/usr/bin:/bin", "HOME": "/Users/x"])
        expect(environment.contains("TERM=xterm-256color") && environment.contains("PWD=\(folder.path)") && environment.contains("SHELL=/bin/zsh")
               && !environment.contains { $0.hasPrefix("EARENDEL_") }, "the shell's environment: \(environment)")
        expect(FileManager.default.isExecutableFile(atPath: ShellSession.loginShell()), "a login shell: \(ShellSession.loginShell())")
        guard let session = ShellSession(shell: "/bin/sh", directory: folder, columns: 80, rows: 24) else { return expect(false, "a pseudo-terminal opens") }
        var output = ""
        var exited = false
        session.onOutput = { output += String(decoding: $0, as: UTF8.self) }
        session.onExit = { _ in exited = true }
        session.write("echo DIR=$(pwd -P) COLS=$(tput cols 2>/dev/null || stty size)\n")
        wait(10) { output.contains("DIR=/") && output.contains("COLS=") }
        let real = folder.resolvingSymlinksInPath().path
        expect(output.contains("DIR=" + real) || output.contains("DIR=/private" + folder.path), "the shell runs in the project folder: \(output.suffix(300))")
        // The foreground command installs its handler before announcing readiness. Its blocking
        // read returns only through Ctrl-C; wait for the handler before sending the next command.
        session.write("/bin/sh -c 'trap \"echo STOPPED-$((3+4)); exit 0\" INT; echo START-$((3+4)); read -r pending'\n")
        wait(60) { output.contains("START-7") }
        expect(output.contains("START-7"), "foreground command was not ready within 60 s: \(output.suffix(300))")
        session.interrupt()
        wait(60) { output.contains("STOPPED-7") }
        expect(output.contains("STOPPED-7"), "foreground command did not receive Ctrl-C within 60 s: \(output.suffix(300))")
        session.write("echo AFTER-$((2+3))\n")
        wait(60) { output.contains("AFTER-5") }
        expect(output.contains("AFTER-5"), "shell did not accept a command after Stop within 60 s: \(output.suffix(300))")
        session.resize(columns: 100, rows: 30)
        output = ""
        session.write("stty size\n")
        wait(10) { output.contains("30 100") }
        expect(output.contains("30 100"), "a resize reaches the shell: \(output.suffix(200))")
        // Closing the tab hangs the shell up.
        session.terminate()
        wait(10) { exited }
        expect(exited && session.exited, "the shell ends when its tab closes")
    }

    // MARK: Tree

    static func rows(_ outline: NSOutlineView) -> [String] {
        (0..<outline.numberOfRows).compactMap { (outline.item(atRow: $0) as? ProjectNode)?.name }
    }

    static func tree(_ folder: URL) {
        let manager = FileManager.default
        let project = folder.appendingPathComponent("progetto-orto", isDirectory: true)
        for path in ["src", ".earendel/journal", ".earendel-tmp/api-1", ".git", "docs/vuota"] {
            try! manager.createDirectory(at: project.appendingPathComponent(path), withIntermediateDirectories: true)
        }
        for path in ["src/main.py", "README.md", ".env", ".DS_Store", ".git/HEAD", "Zeta.txt", "alfa.txt"] {
            try! Data("x".utf8).write(to: project.appendingPathComponent(path))
        }
        try! manager.createSymbolicLink(at: project.appendingPathComponent("collegamento"), withDestinationURL: URL(fileURLWithPath: "/etc"))
        let panel = ProjectPanelView(frame: .zero)
        expect(panel.editor.isHidden && panel.preview?.isHidden != false && panel.previewEmpty.isHidden && panel.filter.isHidden && !panel.empty.isHidden, "a new Files panel has a single empty state and no editor, Save action or filter")
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 360, height: 700), styleMask: [.titled, .resizable], backing: .buffered, defer: false)
        WindowChrome.apply(window)
        window.contentView = panel
        panel.layoutSubtreeIfNeeded()
        expect(panel.title.stringValue == "NESSUN PROGETTO" && !panel.empty.isHidden && panel.empty.stringValue.hasPrefix("Questa sessione non ha ancora")
               && !panel.reveal.isEnabled, "no project: it says so")
        panel.show(folder: project, name: "progetto-orto")
        panel.layoutSubtreeIfNeeded()
        expect(panel.title.stringValue == "PROGETTO-ORTO" && panel.title.toolTip == project.path && panel.empty.isHidden && panel.reveal.isEnabled, "the project's name")
        let top = rows(panel.outline)
        expect(top == ["docs", "src", ".env", "alfa.txt", "collegamento", "README.md", "Zeta.txt"],
               "folders first, Finder's order, Earendel's and git's folders hidden: \(top)")
        let link = panel.outline.item(atRow: top.firstIndex(of: "collegamento")!) as! ProjectNode
        expect(!link.isFolder && !panel.outline.isExpandable(link), "a link out of the project is not followed")
        let src = panel.outline.item(atRow: 1) as! ProjectNode
        panel.outline.expandItem(src)
        expect(rows(panel.outline).contains("main.py"), "a folder opens")
        // A file Arc writes appears on refresh; open folders stay open, the selection stays.
        panel.outline.selectRowIndexes([2], byExtendingSelection: false)
        expect(panel.outline.selectedURL?.lastPathComponent == "main.py", "selection")
        try! Data("y".utf8).write(to: project.appendingPathComponent("src/test_main.py"))
        panel.reloadTree(nil)
        expect(rows(panel.outline).contains("test_main.py") && panel.outline.selectedURL?.lastPathComponent == "main.py", "refresh keeps folders open: \(rows(panel.outline))")
        // Files in the side panel (founder, 2026-11-30): the tree in a column on the right with its
        // filter above, the selected file's preview filling the left at once.
        panel.layoutSubtreeIfNeeded()
        let tree = panel.outline.enclosingScrollView!.convert(panel.outline.enclosingScrollView!.bounds, to: nil)
        let left = panel.preview!.convert(panel.preview!.bounds, to: nil)
        let filter = panel.filter.convert(panel.filter.bounds, to: nil)
        expect(panel.split.isVertical && left.maxX <= tree.minX + 1 && left.width > 0 && tree.maxX >= 359,
               "preview left, tree right: \(left) \(tree)")
        expect(abs(filter.height - 32) < 1 && panel.outline.rowHeight == 30, "comfortable search field and row heights")
        expect(filter.minY >= tree.maxY - 1 && abs(filter.midX - tree.midX) < 2, "the filter above the tree: \(filter) \(tree)")
        panel.outline.selectRowIndexes([0], byExtendingSelection: false)
        expect(panel.previewedURL == nil && !panel.previewEmpty.isHidden && panel.previewEmpty.stringValue == "I file aperti compaiono qui",
               "a folder: the quiet empty state")
        panel.outline.selectRowIndexes([2], byExtendingSelection: false)
        expect(panel.previewedURL?.lastPathComponent == "main.py" && !panel.editor.isHidden && panel.preview!.isHidden && panel.previewEmpty.isHidden,
               "a text file: in the editor at once")
        expect(panel.editor.editor.file?.lastPathComponent == "main.py" && !panel.unsaved, "the editor holds it, clean")
        panel.filter.stringValue = "MAIN"
        panel.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification))
        expect(rows(panel.outline) == ["main.py", "test_main.py"] && (0..<2).map { panel.relativePath(panel.outline.item(atRow: $0) as! ProjectNode) } == ["src/main.py", "src/test_main.py"],
               "the filter narrows to the matching paths: \(rows(panel.outline))")
        panel.filter.stringValue = "nessuno"
        panel.applyFilter()
        expect(rows(panel.outline).isEmpty && panel.empty.stringValue == "Nessun file corrisponde al filtro.", "nothing matches: it says so")
        panel.select(path: "src/test_main.py")
        expect(panel.filter.stringValue.isEmpty && panel.outline.selectedURL?.lastPathComponent == "test_main.py"
               && panel.previewedURL?.lastPathComponent == "test_main.py", "Changes' open: the file selected and previewed")
        panel.select(path: "non/esiste.py")
        expect(panel.outline.selectedURL?.lastPathComponent == "test_main.py", "a path not in the tree changes nothing, no crash")
        panel.showPreview(project.appendingPathComponent("collegamento"))
        expect(panel.previewedURL == nil, "a link is never previewed")
        let menu = panel.outline.menu(for: NSEvent.mouseEvent(with: .rightMouseDown, location: panel.outline.convert(panel.outline.rect(ofRow: 2).origin, to: nil),
                                                              modifierFlags: [], timestamp: 0, windowNumber: window.windowNumber, context: nil,
                                                              eventNumber: 0, clickCount: 1, pressure: 1)!)
        // main.py is a program Arc wrote: shown in the Finder, never launched from here.
        expect(menu?.items.map(\.title) == ["Anteprima", "Mostra nel Finder", "", "Copia il percorso"], "a program's menu: \(menu?.items.map(\.title) ?? [])")
        expect(!ProjectNode.runnable(project.appendingPathComponent("README.md")) && ProjectNode.runnable(project.appendingPathComponent("src/main.py"))
               && ProjectNode.runnable(URL(fileURLWithPath: "/bin/ls")), "programs, scripts and executables are recognised")
        // "Apri" only for documents read, never run: an allowlist, not a list of dangerous types.
        for name in ["README.md", "note.txt", "dati.csv", "foto.png", "relazione.pdf", "config.json"] {
            expect(ProjectNode.openable(URL(fileURLWithPath: "/tmp/earendel-open-check/\(name)")), "\(name) opens in its app")
        }
        for name in ["main.py", "pagina.html", "disegno.svg", "dati.xml", "collegamento.fileloc", "sito.webloc", "link.url", "senza-estensione", "x.terminal", "strano.xyz123"] {
            expect(!ProjectNode.openable(URL(fileURLWithPath: "/tmp/earendel-open-check/\(name)")), "\(name) is only shown in the Finder")
        }
        // At the click the file is checked again as it is then: a real text file opens; a link to
        // one, or a file that is gone, does not.
        let note = project.appendingPathComponent("nota.txt")
        try! Data("ciao".utf8).write(to: note)
        let noteLink = project.appendingPathComponent("nota-link.txt")
        try? FileManager.default.removeItem(at: noteLink)
        try! FileManager.default.createSymbolicLink(at: noteLink, withDestinationURL: note)
        expect(ProjectNode.openableNow(note), "a real text file opens")
        expect(!ProjectNode.openableNow(noteLink), "a link is never opened")
        expect(!ProjectNode.openableNow(project.appendingPathComponent("sparito.txt")), "a file that is gone is not opened")
        let empty = project.appendingPathComponent("docs/vuota")
        panel.show(folder: empty, name: "vuota")
        expect(panel.empty.stringValue == "La cartella del progetto è vuota." && rows(panel.outline).isEmpty, "an empty project")
        expect(panel.terminals.folder == empty, "new shells start in the shown project")
        panel.show(folder: nil, name: nil)
        expect(rows(panel.outline).isEmpty && panel.terminals.folder == nil, "back to none")
        withExtendedLifetime(window) {}
    }

    // MARK: Editor

    /// The editor page as the rules see it, without WebKit.
    final class FakePage: EditorPage {
        var shown = ""
        var opened: [String] = []
        var replaced: [String] = []
        var readOnly = false
        var wrap = false
        var saved = 0
        func open(text: String, name: String, readOnly: Bool, wrap: Bool, dirty: Bool) { shown = text; opened.append(name); self.readOnly = readOnly; self.wrap = wrap }
        func replace(text: String) { shown = text; replaced.append(text) }
        /// True: the text is given later (`deliver`), as the real page answers.
        var deferred = false
        var waiting: [(String?) -> Void] = []
        func currentText(_ done: @escaping (String?) -> Void) { if deferred { let text = shown; waiting.append { _ in done(text) } } else { done(shown) } }
        func deliver() { let all = waiting; waiting = []; all.forEach { $0(nil) } }
        func setReadOnly(_ value: Bool) { readOnly = value }
        func setWrap(_ value: Bool) { wrap = value }
        func markSaved() { saved += 1 }
    }

    static func editorRules(_ folder: URL) {
        let manager = FileManager.default
        // One palette for light and dark, AA (4.5:1) for every colour on every ground it is drawn on.
        for (name, palette) in [("light", CodePalette.light), ("dark", CodePalette.dark)] {
            for ground in CodePalette.grounds {
                for colour in CodePalette.foregrounds {
                    let ratio = CodePalette.contrast(palette[colour] ?? "", palette[ground] ?? "")
                    expect(ratio >= 4.5, "\(name) \(colour) on \(ground): \(ratio)")
                }
            }
            expect(Set(palette.values).count > 8, "\(name): more than one foreground colour")
        }
        expect(CodePalette.light["background"] != CodePalette.dark["background"], "light and dark differ")
        // What a file is; bytes back exactly as they were.
        for (text, expected) in [("a\r\nb\r\n", LineEnds.crlf), ("no newline at the end", .lf), ("mixed\r\nends\n", .mixed), ("old\rmac", .mixed), ("", .lf), ("\u{FEFF}bom\n", .lf)] {
            guard case .text(let shown, let ends) = EditorText.decode(Data(text.utf8)) else { return expect(false, "text: \(text)") }
            expect(ends == expected, "line ends of \(text.debugDescription): \(ends)")
            expect(ends != .crlf || !shown.contains("\r\n"), "CR LF shown as LF")
            expect(EditorText.encode(shown, ends: ends) == Data(text.utf8), "unchanged text saves the same bytes: \(text.debugDescription)")
        }
        expect(EditorText.decode(Data([0x61, 0, 0x62])) == .binary && EditorText.decode(Data([0xff, 0xfe, 0xfd])) == .binary, "NUL or not UTF-8: binary")
        let kinds = folder.appendingPathComponent("kinds", isDirectory: true)
        try! manager.createDirectory(at: kinds, withIntermediateDirectories: true)
        try! Data([0x89, 0x50, 0x4e, 0x47]).write(to: kinds.appendingPathComponent("foto.png"))
        try! Data("<svg/>".utf8).write(to: kinds.appendingPathComponent("disegno.svg"))
        try! Data(repeating: 0x61, count: EditorText.limit + 1).write(to: kinds.appendingPathComponent("enorme.log"))
        expect(EditorText.kind(of: kinds.appendingPathComponent("foto.png")) == .quickLook, "an image keeps Quick Look")
        expect(EditorText.kind(of: kinds.appendingPathComponent("disegno.svg")) == .text("<svg/>", ends: .lf), "an SVG is text, never rendered")
        let started = Date()
        expect(EditorText.kind(of: kinds.appendingPathComponent("enorme.log")) == .tooLarge && Date().timeIntervalSince(started) < 2, "a file over the limit is not opened")
        // Where a save may write.
        let project = folder.appendingPathComponent("salva", isDirectory: true)
        let outside = folder.appendingPathComponent("fuori", isDirectory: true)
        for path in [project.appendingPathComponent("src"), outside] { try! manager.createDirectory(at: path, withIntermediateDirectories: true) }
        let inside = project.appendingPathComponent("src/app.py")
        try! Data("print(1)\r\n".utf8).write(to: inside)
        try! Data("segreto".utf8).write(to: outside.appendingPathComponent("altro.txt"))
        try? manager.createSymbolicLink(at: project.appendingPathComponent("link.txt"), withDestinationURL: outside.appendingPathComponent("altro.txt"))
        try? manager.createSymbolicLink(at: project.appendingPathComponent("cartella-link"), withDestinationURL: outside)
        expect(ProjectFileGuard.writable(inside, project: project), "a file inside the project")
        expect(!ProjectFileGuard.writable(outside.appendingPathComponent("altro.txt"), project: project), "outside: refused")
        expect(!ProjectFileGuard.writable(project.appendingPathComponent("../fuori/altro.txt"), project: project), "«..» out of it: refused")
        expect(!ProjectFileGuard.writable(project.appendingPathComponent("link.txt"), project: project), "a link: refused")
        expect(!ProjectFileGuard.writable(project.appendingPathComponent("cartella-link/altro.txt"), project: project), "through a linked folder: refused")
        expect(!ProjectFileGuard.writable(project.appendingPathComponent("src"), project: project), "a folder: refused")
        expect(!ProjectFileGuard.writable(project.appendingPathComponent("src/nuovo.py"), project: project), "a file that is not there: refused")
        expect(!ProjectFileGuard.writable(project.appendingPathComponent("cartella-link/missing.txt"), project: project, allowMissing: true),
               "a deleted leaf through a linked parent cannot be recreated")
        let dangling = project.appendingPathComponent("dangling")
        try! manager.createSymbolicLink(at: dangling, withDestinationURL: outside.appendingPathComponent("missing.txt"))
        expect(!ProjectFileGuard.writable(dangling, project: project, allowMissing: true), "a dangling link cannot be recreated")
        // The page's messages: their shape is checked, a malformed one is dropped.
        expect(EditorMessage(["type": "save", "text": "x"]) == .save("x") && EditorMessage(["type": "edit", "text": "x"]) == .edit("x")
               && EditorMessage(["type": "ready"]) == .ready && EditorMessage(["type": "wrap", "wrap": false]) == .wrap(false), "well-formed messages")
        for bad: Any in ["save", ["type": 3], ["type": "save"], ["type": "save", "text": 4], ["type": "edit", "text": false], ["type": "run", "code": "x"], NSNull()] {
            expect(EditorMessage(bad) == nil, "malformed message dropped: \(bad)")
        }
        // An edit, a save, the read-only rule while Arc works.
        let page = FakePage()
        let editor = FileEditor(page: page)
        var dots: [Bool] = []
        editor.onDirtyChange = { dots.append($0) }
        guard case .text(let text, let ends) = EditorText.kind(of: inside) else { return expect(false, "app.py is text") }
        editor.open(inside, project: project, text: text, ends: ends)
        expect(page.shown == "print(1)\n" && ends == .crlf && !editor.dirty, "opened clean, LF shown")
        editor.handle(.edit("draft"))
        expect(editor.dirty && dots == [true], "an edit: the dot")
        editor.arcWorking = true
        expect(page.readOnly, "Arc works: read-only")
        expect(!editor.save("print(2)\n") && (try! String(contentsOf: inside, encoding: .utf8)) == "print(1)\r\n"
               && editor.problem?.hasPrefix("Arc sta lavorando") == true && editor.dirty, "no save while Arc works, the edit kept")
        editor.arcWorking = false
        try! manager.setAttributes([.posixPermissions: 0o640], ofItemAtPath: inside.path)
        expect(editor.save("print(2)\n") && (try! Data(contentsOf: inside)) == Data("print(2)\r\n".utf8) && !editor.dirty && page.saved == 1,
               "saved: CR LF kept, clean")
        expect((try! manager.attributesOfItem(atPath: inside.path))[.posixPermissions] as? Int == 0o640, "permissions kept")
        // A file with mixed line ends opens read-only: a save would change every one of them.
        let mixedFile = project.appendingPathComponent("misto.txt")
        try! Data("a\r\nb\n".utf8).write(to: mixedFile)
        let mixedPage = FakePage()
        let mixed = FileEditor(page: mixedPage)
        guard case .text(let mixedText, let mixedEnds) = EditorText.kind(of: mixedFile) else { return expect(false, "misto.txt is text") }
        mixed.open(mixedFile, project: project, text: mixedText, ends: mixedEnds)
        expect(mixedPage.readOnly && !mixed.save("a\nb\n") && (try! Data(contentsOf: mixedFile)) == Data("a\r\nb\n".utf8), "mixed line ends: read-only, never rewritten")
        let linked = FileEditor(page: FakePage())
        linked.open(project.appendingPathComponent("link.txt"), project: project, text: "segreto", ends: .lf)
        expect(!linked.save("sovrascritto") && (try! String(contentsOf: outside.appendingPathComponent("altro.txt"), encoding: .utf8)) == "segreto",
               "a link is never written through")
        // Leaving an edited file: Cancel stays, Don't Save drops, Save writes; no edit, no question.
        var asked = 0
        var left = 0
        var cancellable: [Bool] = []
        editor.askLeave = { _, may in asked += 1; cancellable.append(may); return .cancel }
        editor.confirmLeave { left += 1 }
        expect(asked == 0 && left == 1, "no edit: leaves without asking")
        editor.handle(.edit("draft"))
        editor.confirmLeave { left += 1 }
        expect(asked == 1 && left == 1 && editor.dirty, "Cancel: stays, edit kept")
        editor.askLeave = { _, _ in asked += 1; return .discard }
        page.shown = "edited but dropped\n"
        let savedBefore = page.saved
        editor.confirmLeave { left += 1 }
        expect(asked == 2 && left == 2 && !editor.dirty && (try! Data(contentsOf: inside)) == Data("print(2)\r\n".utf8), "Don't Save: leaves, file untouched")
        expect(page.shown == "print(2)\n" && page.saved == savedBefore + 1, "Don't Save: the page shows the disk's text again, clean")
        page.shown = "print(3)\n"
        editor.handle(.edit(page.shown))
        editor.askLeave = { _, _ in asked += 1; return .save }
        editor.confirmLeave { left += 1 }
        expect(asked == 3 && left == 3 && (try! Data(contentsOf: inside)) == Data("print(3)\r\n".utf8), "Save: written, then leaves")
        // Another chat while edited: Save or Don't Save only; the page answers later and the save
        // still lands in the file chosen, after the editor moved on.
        page.shown = "print(33)\n"
        editor.handle(.edit(page.shown))
        page.deferred = true
        editor.askLeave = { _, may in cancellable.append(may); return .save }
        editor.confirmLeave(cancellable: false) { left += 1; editor.close() }
        expect(left == 4 && !editor.dirty && cancellable.last == false && editor.file == nil, "a leave that cannot wait: two buttons, moves on at once")
        page.deliver()
        page.deferred = false
        expect((try! Data(contentsOf: inside)) == Data("print(33)\r\n".utf8), "the chosen save is written to the file it was chosen for")
        editor.open(inside, project: project, text: "print(33)\n", ends: .crlf)
        // The file changes on disk: clean, the new text shows; edited, the person chooses.
        Thread.sleep(forTimeInterval: 1.1)
        try! Data("print(4)\r\n".utf8).write(to: inside)
        expect(editor.checkDisk() == .reloaded && page.replaced.last == "print(4)\n" && !editor.dirty, "clean: the disk's text, kept in place")
        expect(editor.checkDisk() == .unchanged, "nothing new: nothing done")
        var conflicts = 0
        editor.askConflict = { _ in conflicts += 1; return .keepMine }
        editor.handle(.edit("draft"))
        try! Data("print(5)\r\n".utf8).write(to: inside)
        let replacedBefore = page.replaced.count
        expect(editor.checkDisk() == .kept && conflicts == 1 && editor.dirty && page.replaced.count == replacedBefore, "edited: asked, mine kept")
        expect(editor.checkDisk() == .unchanged && conflicts == 1, "asked once for that version")
        editor.askConflict = { _ in conflicts += 1; return .takeDisk }
        try! Data("print(6)\r\n".utf8).write(to: inside)
        expect(editor.checkDisk() == .took && conflicts == 2 && !editor.dirty && page.replaced.last == "print(6)\n", "edited: the disk's version taken")
        // ⌘S after the file changed on disk (Arc finished between two refreshes): asked first.
        editor.handle(.edit("draft"))
        Thread.sleep(forTimeInterval: 1.1)
        try! Data("print(7)\r\n".utf8).write(to: inside)
        editor.askConflict = { _ in conflicts += 1; return .takeDisk }
        editor.handle(.save("print(mine)\n"))
        expect(conflicts == 3 && (try! Data(contentsOf: inside)) == Data("print(7)\r\n".utf8) && page.shown == "print(7)\n" && !editor.dirty,
               "save over a newer file: asked, the disk's version taken, nothing overwritten")
        editor.handle(.edit("draft"))
        Thread.sleep(forTimeInterval: 1.1)
        try! Data("print(8)\r\n".utf8).write(to: inside)
        editor.askConflict = { _ in conflicts += 1; return .keepMine }
        editor.handle(.save("print(mine)\n"))
        expect(conflicts == 4 && (try! Data(contentsOf: inside)) == Data("print(mine)\r\n".utf8), "save over a newer file: asked, mine written")
        // The page reloaded: the file comes back from disk.
        page.shown = ""
        expect(editor.reopen() && page.shown == "print(mine)\n" && !editor.dirty, "a reloaded page gets the file again")
        try! manager.removeItem(at: inside)
        editor.handle(.edit("draft"))
        expect(editor.checkDisk() == .kept && editor.save("recovered\n") && (try? Data(contentsOf: inside)) == Data("recovered\r\n".utf8),
               "a deleted edited file is recreated with its line endings")
        try? manager.removeItem(at: inside)
        expect(editor.checkDisk() == .gone && editor.file == nil, "the file is gone: the editor closes it")
    }

    static func narrowEditor(_ folder: URL) {
        let width: CGFloat = 120 // The Files split can leave the editor this narrow.
        let frame = NSRect(x: 0, y: 0, width: width, height: 300)
        let window = NSWindow(contentRect: frame, styleMask: [.titled], backing: .buffered, defer: false)
        let view = CodeEditorView(frame: frame)
        window.contentView = view
        view.editor.open(folder.appendingPathComponent("a-very-long-file-name.txt"), project: folder, text: "hello", ends: .lf)
        view.editor.arcWorking = true
        view.describe()
        view.layoutSubtreeIfNeeded()
        let status = view.status
        let needed = status.cell!.cellSize(forBounds: NSRect(x: 0, y: 0, width: status.bounds.width, height: 300))
        expect(status.bounds.width >= 1 && status.bounds.height >= needed.height - 1 &&
               (status.bounds.width >= status.intrinsicContentSize.width - 1 || status.cell!.wraps),
               "\(L10n.language): editor status clipped at \(width) pt: \(status.frame), needs \(needed)")
        for button in [view.saveButton, view.wrapButton] {
            expect(!button.isHiddenOrHasHiddenAncestor && view.bounds.contains(button.convert(button.bounds, to: view))
                   && button.frame.width >= button.intrinsicContentSize.width - 1, "\(L10n.language): editor button clipped")
        }
        withExtendedLifetime(window) {}
    }

    /// The real page (code-editor.js in a WKWebView): line numbers for every line, colours on the
    /// keyword, string and comment, the text back unchanged, read-only while Arc works.
    static func editorPage(_ folder: URL) {
        let view = CodeEditorView(frame: NSRect(x: 0, y: 0, width: 600, height: 400))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 600, height: 400), styleMask: [.titled], backing: .buffered, defer: false)
        window.contentView = view
        view.layoutSubtreeIfNeeded()
        wait(20) { view.isReady }
        expect(view.isReady, "the editor page loads from its folder and says ready")
        let file = folder.appendingPathComponent("pagina.swift")
        let text = "import Cocoa\n// a note\nlet greeting = \"hello\"\nfunc run() -> Int { 42 }\n"
        try! Data(text.utf8).write(to: file)
        expect(EditorText.matchesAttachment(path: "pagina.swift", text: text, in: folder), "matching attachment opens the project file")
        expect(!EditorText.matchesAttachment(path: "pagina.swift", text: "earlier version", in: folder), "old messages keep their snapshot")
        expect(!EditorText.matchesAttachment(path: "../pagina.swift", text: text, in: folder), "a path cannot escape its project")
        view.editor.open(file, project: folder, text: text, ends: .lf)
        func js(_ script: String) -> Any? {
            var result: Any?
            var done = false
            view.web!.callAsyncJavaScript(script, arguments: [:], in: nil, in: .page) { value in
                if case .success(let v) = value { result = v }
                done = true
            }
            wait(10) { done }
            return result
        }
        wait(5) { (js("return document.querySelectorAll('.cm-line').length") as? Int ?? 0) >= 5 }
        let gutter = js("return Array.from(document.querySelectorAll('.cm-lineNumbers .cm-gutterElement')).map(e => e.textContent).filter(t => /^\\d+$/.test(t))") as? [String] ?? []
        expect(gutter.suffix(5) == ["1", "2", "3", "4", "5"], "the gutter numbers each line: \(gutter)")
        let keyword = js("return Array.from(document.querySelectorAll('.tok-keyword')).map(e => e.textContent)") as? [String] ?? []
        let strings = js("return Array.from(document.querySelectorAll('.tok-string')).map(e => e.textContent)") as? [String] ?? []
        let comments = js("return Array.from(document.querySelectorAll('.tok-comment')).map(e => e.textContent)") as? [String] ?? []
        expect(keyword.contains("let") && strings.contains("\"hello\"") && comments.contains("// a note"), "coloured: \(keyword) \(strings) \(comments)")
        let colours = js("return [...new Set(['.tok-keyword', '.tok-string', '.tok-comment'].map(s => getComputedStyle(document.querySelector(s)).color))].length") as? Int ?? 0
        expect(colours == 3, "three different colours: \(colours)")
        var back: String?
        view.currentText { back = $0 }
        wait(5) { back != nil }
        expect(back == text, "the text comes back as it went in (copy gives plain text)")
        // ⌘Z reaches the page through the Edit menu's undo: as the app sends it.
        window.makeFirstResponder(view.web)
        _ = js("EarendelEditor.focus(); document.execCommand('insertText', false, 'XYZ'); return 1")
        wait(0.3) { false }
        let typed = js("return EarendelEditor.text()") as? String ?? ""
        let handled = window.firstResponder?.tryToPerform(Selector(("undo:")), with: nil) ?? false
        wait(0.5) { false }
        let undone = js("return EarendelEditor.text()") as? String ?? ""
        expect(typed.contains("XYZ") && view.editor.dirty, "typing edits the file and sets the dot")
        expect(handled && !undone.contains("XYZ"), "Edit › Undo (⌘Z) undoes in the editor")
        _ = js("EarendelEditor.focus(); document.execCommand('insertText', false, 'first'); document.execCommand('insertText', false, 'latest'); return 1")
        let draft = js("return EarendelEditor.text()") as? String
        view.webViewWebContentProcessDidTerminate(view.web!)
        wait(15) { view.isReady && (js("return EarendelEditor.text()") as? String) == draft }
        expect(draft?.contains("firstlatest") == true && (js("return EarendelEditor.text()") as? String) == draft
               && view.editor.dirty && (js("return EarendelEditor.isDirty()") as? Bool) == true,
               "reloading restores every unsaved edit and the unsaved mark")
        guard let quit = view.editor.quitAlert(running: true) else { return expect(false, "a dirty editor asks before quitting") }
        expect(quit.buttons.map(\.title) == [L("Salva"), L("Non salvare"), L("Annulla")]
               && quit.messageText.contains(file.lastPathComponent) && quit.informativeText.contains(L("Arc sta ancora lavorando.")),
               "one quit sheet covers the open edit and the running job")
        func answer(_ response: NSApplication.ModalResponse) -> Bool {
            var permitted = false
            view.editor.answerQuit(response, stopWork: { _ in expect(false, "no Stop for this choice") }) { permitted = $0 }
            return permitted
        }
        expect(!answer(.alertThirdButtonReturn) && view.editor.dirty, "Cancel keeps the edit")
        expect(answer(.alertSecondButtonReturn) && (try? String(contentsOf: file)) == text, "Don't Save leaves the disk alone")
        view.editor.arcWorking = true
        let lockedSheet = view.editor.quitAlert(running: true)
        expect(lockedSheet?.buttons.first?.isEnabled == true, "Save can stop the job before writing")
        var allowed = false
        var stopped: ((Bool) -> Void)?
        view.editor.answerQuit(.alertFirstButtonReturn, stopWork: { stopped = $0 }) { allowed = $0 }
        expect(stopped != nil && !allowed && view.editor.draft == draft && (try? String(contentsOf: file)) == text,
               "Save waits for confirmation before writing")
        stopped?(false)
        expect(!allowed && view.editor.draft == draft && (try? String(contentsOf: file)) == text,
               "an unconfirmed stop keeps the window and draft")
        view.editor.answerQuit(.alertFirstButtonReturn, stopWork: { $0(true) }) { allowed = $0 }
        expect(allowed && !view.editor.dirty && (try? String(contentsOf: file)) == draft,
               "a confirmed stop saves the restored edit before quitting")
        view.editor.arcWorking = true
        wait(0.3) { false }
        expect(js("return document.querySelector('.cm-content').getAttribute('contenteditable')") as? String == "false"
               || js("return document.querySelector('.cm-content').getAttribute('aria-readonly')") as? String == "true", "read-only while Arc works")
        view.editor.arcWorking = false
        // Find, go to line, folding and wrap are there.
        expect((js("return document.querySelectorAll('.cm-foldGutter').length") as? Int ?? 0) == 1, "a folding gutter")
        view.find()
        wait(3) { (js("return document.querySelectorAll('.cm-search').length") as? Int ?? 0) == 1 }
        expect((js("return document.querySelectorAll('.cm-search').length") as? Int ?? 0) == 1, "⌘F opens find")
        _ = js("EarendelEditor.gotoLine(); return 1")
        wait(0.3) { false }
        expect((js("return document.querySelectorAll('input[name=line]').length") as? Int ?? 0) >= 1, "go to line opens")
        view.editor.wrap = true
        wait(3) { js("return document.querySelector('.cm-content').classList.contains('cm-lineWrapping')") as? Bool == true }
        expect(js("return document.querySelector('.cm-content').classList.contains('cm-lineWrapping')") as? Bool == true, "wrap on")
        view.editor.wrap = false
        // An unknown kind: numbered, no colours.
        let plain = folder.appendingPathComponent("note.unknownkind")
        try! Data("let x = \"y\" // z\nsecond\n".utf8).write(to: plain)
        view.editor.open(plain, project: folder, text: "let x = \"y\" // z\nsecond\n", ends: .lf)
        wait(3) { (js("return document.querySelectorAll('.cm-line').length") as? Int ?? 0) == 3 }
        let plainGutter = js("return Array.from(document.querySelectorAll('.cm-lineNumbers .cm-gutterElement')).map(e => e.textContent).filter(t => /^\\d+$/.test(t))") as? [String] ?? []
        expect(plainGutter.suffix(3) == ["1", "2", "3"] && (js("return document.querySelectorAll('[class*=tok-]').length") as? Int ?? -1) == 0,
               "an unknown kind: gutter, no colours: \(plainGutter)")
        // A 2 MB file: shown quickly, only what is on screen drawn.
        let line = "let value = \"some text here\" // and a comment\n"
        let big = String(repeating: line, count: 2_000_000 / line.utf8.count + 1)
        let started = Date()
        view.editor.open(folder.appendingPathComponent("grande.swift"), project: folder, text: big, ends: .lf)
        wait(10) { (js("return EarendelEditor.text().length") as? Int ?? 0) == big.utf16.count }
        let took = Date().timeIntervalSince(started)
        let drawn = js("return document.querySelectorAll('.cm-line').length") as? Int ?? 0
        expect(took < 5 && drawn > 0 && drawn < 1_000, "2 MB: open in \(took) s, \(drawn) lines drawn")
        expect((js("return document.querySelectorAll('.tok-keyword').length") as? Int ?? 0) > 0, "2 MB: what is on screen is coloured")
        withExtendedLifetime(window) {}
        view.editor.close()
        view.showAttachment(text: "print(42)", name: "result.py")
        wait(5) { js("return EarendelEditor.text()") as? String == "print(42)" }
        expect(view.name.stringValue == "result.py" && view.showsFile && !view.saveButton.isEnabled, "attachment uses the Files editor without inventing a writable path")
        expect(js("return EarendelEditor.text()") as? String == "print(42)", "attachment bytes reached the editor")

        let game = "<button onclick='document.title=42'>Play</button>"
        var played: (String, String)?
        view.onOpenHTML = { played = ($0, $1) }
        view.showAttachment(text: game, name: "game.html", html: true)
        wait(5) { js("return EarendelEditor.text()") as? String == game }
        expect(played == nil && js("return EarendelEditor.text()") as? String == game, "opening HTML displays its source first")
        expect(!view.browserButton.isHidden, "a standalone HTML attachment offers the browser")
        view.browserButton.performClick(nil)
        expect(played?.0 == game && played?.1 == "game.html", "Open in browser receives the same attachment bytes")

    }

    /// The Files tab's dot while an edit is unsaved.
    static func tabDot() {
        let host = ChatPanelHost(frame: NSRect(x: 0, y: 0, width: 400, height: 300))
        host.show(ChatPanelTabs(open: [.changes, .files], selected: .files))
        host.unsaved = [.files]
        expect(host.strip.tabViews.map(\.title.stringValue) == ["Modifiche", "File ●"], "the dot on Files: \(host.strip.tabViews.map(\.title.stringValue))")
        host.unsaved = []
        expect(host.strip.tabViews.map(\.title.stringValue) == ["Modifiche", "File"], "the dot goes")
    }

    /// The panel with the editor: a binary file says so, an edited file asks before the tree moves on.
    static func editorPanel(_ folder: URL) {
        let project = folder.appendingPathComponent("pannello-editor", isDirectory: true)
        try! FileManager.default.createDirectory(at: project, withIntermediateDirectories: true)
        try! Data("uno\n".utf8).write(to: project.appendingPathComponent("a.swift"))
        try! Data("due\n".utf8).write(to: project.appendingPathComponent("b.txt"))
        try! Data([0, 1, 2, 3]).write(to: project.appendingPathComponent("c.bin"))
        let panel = ProjectPanelView(frame: .zero)
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 600, height: 500), styleMask: [.titled, .resizable], backing: .buffered, defer: false)
        window.contentView = panel
        panel.show(folder: project, name: "pannello-editor")
        panel.layoutSubtreeIfNeeded()
        func row(_ name: String) -> Int { rows(panel.outline).firstIndex(of: name)! }
        panel.outline.selectRowIndexes([row("c.bin")], byExtendingSelection: false)
        expect(panel.editor.isHidden && !panel.previewEmpty.isHidden && panel.previewEmpty.stringValue == "File binario: nessuna anteprima.", "a binary file says so")
        panel.outline.selectRowIndexes([row("a.swift")], byExtendingSelection: false)
        expect(!panel.editor.isHidden && panel.editor.editor.file?.lastPathComponent == "a.swift", "a Swift file in the editor")
        var dot: [Bool] = []
        panel.onUnsavedChange = { dot.append($0) }
        panel.editor.editor.handle(.edit("draft"))
        expect(panel.unsaved && dot == [true], "edited: the panel knows, the window puts the dot on the tab")
        panel.editor.describe()
        expect(panel.editor.name.stringValue == "● a.swift" && panel.editor.saveButton.isEnabled, "the bar: dot and Save")
        var asked: [String] = []
        panel.editor.editor.askLeave = { name, _ in asked.append(name); return .cancel }
        panel.outline.selectRowIndexes([row("b.txt")], byExtendingSelection: false)
        expect(asked == ["a.swift"] && panel.outline.selectedURL?.lastPathComponent == "a.swift" && panel.previewedURL?.lastPathComponent == "a.swift",
               "another file while edited: asked, Cancel stays on the edited file")
        // The refresh never drops the edit, even when the selection is gone.
        panel.outline.deselectAll(nil)
        expect(panel.previewedURL?.lastPathComponent == "a.swift" && panel.unsaved && asked.count == 2, "no selection: asked, Cancel keeps the edit")
        panel.reloadTree(nil)
        panel.showPreview(nil)
        expect(panel.previewedURL?.lastPathComponent == "a.swift" && panel.unsaved, "a refresh never drops an unsaved edit")
        panel.select(path: "a.swift")
        expect(asked.count == 2 && panel.outline.selectedURL?.lastPathComponent == "a.swift", "Changes' open on the file already open: no question")
        panel.editor.editor.askLeave = { name, _ in asked.append(name); return .discard }
        panel.outline.selectRowIndexes([row("b.txt")], byExtendingSelection: false)
        expect(asked.count == 3 && panel.previewedURL?.lastPathComponent == "b.txt" && panel.outline.selectedURL?.lastPathComponent == "b.txt" && !panel.unsaved
               && dot.last == false, "Don't Save: on to the chosen file, the dot gone")
        panel.arcWorking = true
        expect(panel.editor.status.stringValue == "Arc sta lavorando a questo progetto" && !panel.editor.saveButton.isEnabled, "Arc works: one line, no Save")
        panel.arcWorking = false
        expect(panel.editor.status.stringValue.isEmpty, "Arc done: the line goes")
        withExtendedLifetime(window) {}
    }

    /// Before the shown chat changes (the window's sheet, FileEditor.confirmSwitch): Cancel stays with
    /// the edit and its project; a refused Save stays too; Save writes and goes; Don't Save drops and
    /// goes; the next chat's project then shows its own files. Tester 2026-11-30 (C4): the header said
    /// «NO PROJECT» over the other project's unsaved file, with the panel's question nowhere to be seen.
    static func chatSwitch(_ folder: URL) {
        let manager = FileManager.default
        let a = folder.appendingPathComponent("progetto-a", isDirectory: true), b = folder.appendingPathComponent("progetto-b", isDirectory: true)
        try! manager.createDirectory(at: a, withIntermediateDirectories: true)
        try! manager.createDirectory(at: b, withIntermediateDirectories: true)
        let main = a.appendingPathComponent("merge_pdf.py"), other = b.appendingPathComponent("altro.txt")
        try! Data("print(1)\n".utf8).write(to: main)
        try! Data("altro\n".utf8).write(to: other)
        let panel = ProjectPanelView(frame: .zero)
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 600, height: 500), styleMask: [.titled, .resizable], backing: .buffered, defer: false)
        window.contentView = panel
        panel.show(folder: a, name: "progetto-a")
        panel.layoutSubtreeIfNeeded()
        func open(_ name: String) { panel.outline.selectRowIndexes([rows(panel.outline).firstIndex(of: name)!], byExtendingSelection: false) }
        let editor = panel.editor.editor
        open("merge_pdf.py")
        editor.handle(.edit("print(2)\n"))
        var asked: [String] = [], answer = LeaveChoice.cancel, went = 0, stayed = 0
        editor.askSwitch = { name, reply in asked.append(name); reply(answer) }
        func switchChat() { editor.confirmSwitch(stay: { stayed += 1 }) { went += 1 } }
        switchChat()
        expect(asked == ["merge_pdf.py"] && went == 0 && stayed == 1 && editor.dirty && editor.file?.lastPathComponent == "merge_pdf.py"
               && panel.folder?.lastPathComponent == "progetto-a" && panel.title.stringValue == "PROGETTO-A", "Cancel stays in the chat, with the edit and its project")
        panel.arcWorking = true
        answer = .save
        switchChat()
        expect(went == 0 && stayed == 2 && editor.dirty && editor.problem != nil && (try? String(contentsOf: main, encoding: .utf8)) == "print(1)\n",
               "a refused Save stays, the edit kept and the reason in the bar")
        panel.arcWorking = false
        switchChat()
        expect(went == 1 && !editor.dirty && (try? String(contentsOf: main, encoding: .utf8)) == "print(2)\n", "Save writes the file on screen, then goes")
        panel.show(folder: b, name: "progetto-b")
        expect(editor.file == nil && panel.editor.isHidden && panel.title.stringValue == "PROGETTO-B" && rows(panel.outline) == ["altro.txt"],
               "the next chat's project shows its own files, not the last file")
        open("altro.txt")
        editor.handle(.edit("mio\n"))
        answer = .discard
        switchChat()
        expect(went == 2 && !editor.dirty && (try? String(contentsOf: other, encoding: .utf8)) == "altro\n", "Don't Save drops the edit, then goes")
        let questions = asked.count
        switchChat()
        expect(went == 3 && asked.count == questions, "nothing unsaved: no question")
        // The panel's own fallback (a project change the window did not ask about): asked while the
        // header, tree and editor still show the edited file's project.
        editor.handle(.edit("mio\n"))
        var headerWhenAsked = ""
        editor.askLeave = { _, _ in headerWhenAsked = panel.title.stringValue; return .discard }
        panel.show(folder: nil, name: nil)
        expect(headerWhenAsked == "PROGETTO-B" && editor.file == nil && panel.title.stringValue == L("Nessun progetto").uppercased(),
               "asked under the edited file's own project header: \(headerWhenAsked)")
        // The window's sheet: Save, Don't Save, Cancel, in this order.
        let sheet = FileEditor.leaveAlert("merge_pdf.py", cancellable: true)
        expect(sheet.buttons.map(\.title) == [L("Salva"), L("Non salvare"), L("Annulla")] && sheet.messageText.contains("merge_pdf.py")
               && FileEditor.leaveChoice(.alertFirstButtonReturn) == .save && FileEditor.leaveChoice(.alertSecondButtonReturn) == .discard
               && FileEditor.leaveChoice(.alertThirdButtonReturn) == .cancel, "the sheet's buttons")
        withExtendedLifetime(window) {}
    }

    /// Key events posted to the queue as the keyboard sends them, and run through the app's own path
    /// (NSApp.sendEvent, the local monitors) for `seconds`.
    static func press(_ window: NSWindow, _ code: UInt16, _ characters: String, _ plain: String, _ flags: NSEvent.ModifierFlags) {
        for type in [NSEvent.EventType.keyDown, .keyUp] {
            let event = NSEvent.keyEvent(with: type, location: .zero, modifierFlags: flags, timestamp: ProcessInfo.processInfo.systemUptime,
                                         windowNumber: window.windowNumber, context: nil, characters: characters,
                                         charactersIgnoringModifiers: plain, isARepeat: false, keyCode: code)!
            NSApp.postEvent(event, atStart: false)
            let end = Date().addingTimeInterval(0.35)
            while Date() < end {
                if let next = NSApp.nextEvent(matching: .any, until: Date().addingTimeInterval(0.02), inMode: .default, dequeue: true) { NSApp.sendEvent(next) }
            }
        }
    }

    /// The Files editor in a window beside a chat page, the app's Edit and View items (EditorCommands,
    /// with AppShortcuts' keys) and its menu-first monitor; real key events on the real editor page.
    /// Tester 2026-11-30 (C3): ⌘F and ⌘L showed nothing, ⌥Z typed «Ω» into the file instead of
    /// wrapping (CodeMirror never runs an ⌥-letter binding on macOS), and the Edit menu had no Find.
    static func editorKeys(_ folder: URL) {
        let main = NSMenu()
        let editItem = NSMenuItem(), viewItem = NSMenuItem()
        main.addItem(editItem)
        main.addItem(viewItem)
        let edit = NSMenu(title: "Modifica"), viewMenu = NSMenu(title: "Vista")
        editItem.submenu = edit
        viewItem.submenu = viewMenu
        edit.addItem(withTitle: "Annulla", action: Selector(("undo:")), keyEquivalent: "z").identifier = NSUserInterfaceItemIdentifier("undo")
        EditorCommands.editItems().forEach(edit.addItem)  // as installMenus adds them
        viewMenu.addItem(EditorCommands.wrapItem())
        AppShortcuts.apply(to: main, UserDefaults(suiteName: "earendel-panel-check-\(getpid())")!)
        let previousMenu = NSApp.mainMenu
        NSApp.mainMenu = main
        defer { NSApp.mainMenu = previousMenu }
        func item(_ id: String) -> NSMenuItem? { (edit.items + viewMenu.items).first { $0.identifier?.rawValue == id } }
        let keys = ["find", "findNext", "findPrevious", "goToLine", "toggleWrap"].map { id in
            item(id).map { item in
                let shift = item.keyEquivalentModifierMask.contains(.shift) || item.keyEquivalent != item.keyEquivalent.lowercased()
                return [item.keyEquivalentModifierMask.contains(.option) ? "⌥" : "", shift ? "⇧" : "", item.keyEquivalentModifierMask.contains(.command) ? "⌘" : "", item.keyEquivalent.lowercased()].joined()
            } ?? "-"
        }
        expect(keys == ["⌘f", "⌘g", "⇧⌘g", "⌘l", "⌥⌘z"], "Edit › Trova…, Trova successivo, Trova precedente, Vai alla riga…, View › A capo automatico with their keys: \(keys)")
        expect(item("find")?.title == L("Trova…") && item("toggleWrap")?.title == L("A capo automatico"), "the items' titles")
        expect(AppShortcuts.routedMenus(main).contains(viewMenu) && !AppShortcuts.routedMenus(main).contains(edit),
               "View's wrap is taken before the page (it types nothing); Edit's find lets the page take ⌘F first")
        let checkDefaults = UserDefaults(suiteName: "earendel-panel-check-\(getpid())")!
        expect(AppShortcuts.duplicates(checkDefaults).isEmpty && ["find", "findNext", "findPrevious", "goToLine", "toggleWrap"].allSatisfy { AppShortcuts.item($0) != nil },
               "the new keys are listed in Impostazioni › Scorciatoie and clash with none")

        let project = folder.appendingPathComponent("progetto-tasti", isDirectory: true)
        try! FileManager.default.createDirectory(at: project, withIntermediateDirectories: true)
        let file = project.appendingPathComponent("lungo.py")
        let text = (1...30).map { "riga_\($0) = \($0)" }.joined(separator: "\n") + "\n" + String(repeating: "x = 1; ", count: 60) + "\n"
        try! Data(text.utf8).write(to: file)
        let root = NSView(frame: NSRect(x: 0, y: 0, width: 1100, height: 500))
        let chat = WKWebView(frame: NSRect(x: 0, y: 0, width: 300, height: 500))
        chat.loadHTMLString("<html><body contenteditable>chat<script>window.__keys=0;document.addEventListener('keydown',()=>window.__keys++,true)</script></body></html>", baseURL: nil)
        let panel = ProjectPanelView(frame: .zero)
        panel.translatesAutoresizingMaskIntoConstraints = true
        panel.frame = NSRect(x: 300, y: 0, width: 800, height: 500)
        root.addSubview(chat)
        root.addSubview(panel)
        let window = NSWindow(contentRect: root.frame, styleMask: [.titled, .resizable], backing: .buffered, defer: false)
        window.contentView = root
        // Key events go only to a window on screen: this one is ordered in fully transparent, without
        // activating the check or taking the keyboard from the app in front.
        NSApp.setActivationPolicy(.accessory)
        window.alphaValue = 0
        window.ignoresMouseEvents = true
        window.orderFrontRegardless()
        defer { window.orderOut(nil) }
        let monitor = AppShortcuts.routeMenuFirst(in: window, menus: { AppShortcuts.routedMenus(NSApp.mainMenu) }, focusIsWeb: { responder in
            var view = responder as? NSView
            while let current = view { if current is WKWebView { return true }; view = current.superview }
            return false
        })
        defer { monitor.map(NSEvent.removeMonitor) }
        panel.show(folder: project, name: "progetto-tasti")
        panel.layoutSubtreeIfNeeded()
        panel.outline.selectRowIndexes([rows(panel.outline).firstIndex(of: "lungo.py")!], byExtendingSelection: false)
        let editor = panel.editor
        func js(_ script: String) -> Any? {
            var result: Any?
            var done = false
            editor.web!.callAsyncJavaScript(script, arguments: [:], in: nil, in: .page) { value in
                if case .success(let v) = value { result = v }
                done = true
            }
            wait(10) { done }
            return result
        }
        func count(_ selector: String) -> Int { js("return document.querySelectorAll('\(selector)').length") as? Int ?? -1 }
        func wrapped() -> Bool { js("return document.querySelector('.cm-content').classList.contains('cm-lineWrapping')") as? Bool == true }
        wait(20) { editor.isReady && count(".cm-line") >= 30 }
        expect(editor.isReady && count(".cm-line") >= 30, "the editor page shows the file")
        window.makeFirstResponder(editor.web)
        _ = js("EarendelEditor.focus(); return 1")
        press(window, 3, "f", "f", [.command])
        wait(3) { count(".cm-search") == 1 }
        expect(count(".cm-search") == 1, "⌘F in the editor opens the find bar")
        press(window, 53, "\u{1b}", "\u{1b}", [])
        wait(3) { count(".cm-search") == 0 }
        _ = js("EarendelEditor.focus(); return 1")
        press(window, 37, "l", "l", [.command])
        wait(3) { count("input[name=line]") == 1 }
        expect(count("input[name=line]") == 1, "⌘L in the editor opens go to line")
        press(window, 53, "\u{1b}", "\u{1b}", [])
        _ = js("EarendelEditor.focus(); return 1")
        press(window, 6, "Ω", "z", [.command, .option])
        wait(3) { wrapped() }
        expect(wrapped() && editor.editor.wrap && js("return EarendelEditor.text()") as? String == text && !editor.editor.dirty,
               "⌥⌘Z wraps the long line and types nothing into the file")
        press(window, 6, "Ω", "z", [.command, .option])
        wait(3) { !wrapped() }
        expect(!wrapped() && !editor.editor.wrap, "⌥⌘Z again unwraps it")
        // The items from the menu bar: validated and sent as AppKit does for a click on them.
        func perform(_ id: String) -> Bool {
            guard let item = item(id), let action = item.action, let target = item.target as? NSMenuItemValidation,
                  target.validateMenuItem(item) else { return false }
            return NSApp.sendAction(action, to: target, from: item)
        }
        expect(perform("toggleWrap"), "View › A capo automatico reaches the editor")
        wait(3) { wrapped() }
        expect(wrapped() && editor.editor.wrap && editor.wrapButton.state == .on && js("return EarendelEditor.text()") as? String == text,
               "View › A capo automatico wraps the long line; the text is unchanged")
        expect(perform("toggleWrap"), "again")
        wait(3) { !wrapped() }
        expect(!wrapped() && !editor.editor.wrap, "and unwraps it")
        expect(perform("goToLine"), "Edit › Vai alla riga… reaches the editor")
        wait(3) { count("input[name=line]") == 1 }
        expect(count("input[name=line]") == 1, "Edit › Vai alla riga… opens go to line")
        press(window, 53, "\u{1b}", "\u{1b}", [])
        // From the file tree: the editor answers (the Files panel's supplemental target).
        window.makeFirstResponder(panel.outline)
        expect(perform("find"), "Edit › Trova… from the file tree reaches the editor")
        wait(3) { count(".cm-search") == 1 }
        expect(count(".cm-search") == 1, "Edit › Trova… from the file tree opens the editor's find bar")
        _ = js("const i = document.querySelector('.cm-search input[name=search]'); i.value = 'riga_2'; i.dispatchEvent(new Event('input')); i.dispatchEvent(new Event('change')); return 1")
        func matchLine() -> Int { js("const s = document.querySelector('.cm-searchMatch-selected'); return s ? [...document.querySelectorAll('.cm-line')].indexOf(s.closest('.cm-line')) : -1") as? Int ?? -2 }
        expect(perform("findNext"), "Edit › Trova successivo reaches the editor")
        wait(1) { false }
        let first = matchLine()
        expect(perform("findNext"), "again")
        wait(1) { false }
        let second = matchLine()
        expect(perform("findPrevious"), "Edit › Trova precedente reaches the editor")
        wait(1) { false }
        let back = matchLine()
        expect(first == 1 && second == 19 && back == 1, "next and previous match move through «riga_2»: lines \(first) \(second) \(back)")
        // Elsewhere (the chat page): the items are off and the chat keeps its own keys.
        window.makeFirstResponder(chat)
        expect(!perform("find") && !perform("toggleWrap"), "with the focus in the chat the editor's items are off")

        // The file removed from disk under an unsaved edit (tester C5): the tree's refresh keeps the
        // edit, and ⌘S in the page writes it back at its own path inside the project.
        window.makeFirstResponder(editor.web)
        press(window, 53, "\u{1b}", "\u{1b}", [])
        _ = js("EarendelEditor.focus(); document.execCommand('insertText', false, '# ancora qui\\n'); return 1")
        wait(3) { editor.editor.dirty }
        let draft = js("return EarendelEditor.text()") as? String
        let moved = folder.appendingPathComponent("spostato-\(getpid()).py")
        try! FileManager.default.moveItem(at: file, to: moved)
        panel.reloadTree(nil)
        expect(editor.editor.dirty && editor.editor.file?.lastPathComponent == "lungo.py" && !rows(panel.outline).contains("lungo.py"),
               "the file gone from disk: the tree drops it, the editor keeps the edit")
        _ = js("EarendelEditor.focus(); return 1")
        press(window, 1, "s", "s", [.command])
        wait(3) { FileManager.default.fileExists(atPath: file.path) }
        expect(draft?.contains("# ancora qui") == true && (try? String(contentsOf: file, encoding: .utf8)) == draft && !editor.editor.dirty
               && (try? String(contentsOf: moved, encoding: .utf8)) == text,
               "⌘S recreates the file at its path inside the project with the edit, and leaves the moved copy alone")
        panel.reloadTree(nil)
        expect(rows(panel.outline).contains("lungo.py") && panel.outline.selectedURL?.lastPathComponent == "lungo.py"
               && editor.editor.file?.lastPathComponent == "lungo.py" && !editor.isHidden,
               "the refreshed tree lists it again, selected, and the editor keeps it open")
        // Opened again from the tree, the next ⌘S writes as before.
        panel.outline.selectRowIndexes([rows(panel.outline).firstIndex(of: "lungo.py")!], byExtendingSelection: false)
        wait(3) { count(".cm-line") >= 30 }
        window.makeFirstResponder(editor.web)  // a click in the editor
        _ = js("EarendelEditor.focus(); document.execCommand('insertText', false, '# di nuovo\\n'); return 1")
        wait(3) { editor.editor.dirty }
        let again = js("return EarendelEditor.text()") as? String
        press(window, 1, "s", "s", [.command])
        wait(3) { !editor.editor.dirty }
        expect(again?.contains("# di nuovo") == true && (try? String(contentsOf: file, encoding: .utf8)) == again && !editor.editor.dirty,
               "⌘S after reopening the file writes it")
        withExtendedLifetime(window) {}
    }

    // MARK: Terminal tabs

    static func dock(_ folder: URL) {
        let panel = ProjectPanelView(frame: .zero)
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 400, height: 700), styleMask: [.titled, .resizable], backing: .buffered, defer: false)
        WindowChrome.apply(window)
        window.contentView = panel
        let arc = TerminalPresenter()
        let page = arc.view
        page.embed()
        expect(page.embedded, "embedded")
        let dock = panel.terminals
        dock.arcView = page
        panel.show(folder: folder, name: "prova")
        panel.layoutSubtreeIfNeeded()
        expect(page.superview != nil && !page.isHidden && page.close.keyEquivalent.isEmpty, "Arc's page sits in the panel without its way back")
        expect(page.heading.window == nil && page.summary.superview == nil, "no title in the panel")
        var tabs = dock.tabsBar.tabViews
        expect(tabs.map(\.title.stringValue) == ["Comandi di Arc"] && tabs[0].active && tabs[0].close.isHidden && !dock.stop.isEnabled, "Arc's tab first, no Stop")
        expect(dock.stop.toolTip == "Arc non sta lavorando.", "Arc idle: Stop off and says why: \(dock.stop.toolTip ?? "")")
        // Build d3769b0d: on Arc's tab this Stop only interrupted shells, so it stayed off while a job
        // ran and a hundred presses sent nothing. Now, while Arc works, it sends the chat Stop.
        var asked: [String] = []
        var finish: ((Bool) -> Void)?
        dock.onArcStop = { chat, started, done in asked.append(chat); started(); finish = done }
        dock.arcChat = "chat-7f3a"
        expect(dock.stop.isEnabled && dock.stop.title == "Stop" && dock.stop.toolTip == "Ferma il lavoro di Arc in questa sessione", "Arc works: Stop on")
        dock.stop.performClick(nil)
        expect(asked == ["chat-7f3a"] && !dock.stop.isEnabled && dock.stop.title == "Fermo in corso…", "pressed: the chat Stop, and the button says so at once")
        dock.stop.performClick(nil)
        expect(asked.count == 1, "no second stop while one is in flight")
        finish?(false)
        expect(dock.stop.isEnabled && dock.stop.title == "Stop", "refused: Stop is on again")
        dock.stop.performClick(nil)
        finish?(true)
        expect(asked.count == 2 && dock.arcStopping && !dock.stop.isEnabled, "taken: «Fermo in corso…» until Arc ends")
        dock.arcChat = nil
        expect(!dock.arcStopping && !dock.stop.isEnabled && dock.stop.title == "Stop", "Arc ended: Stop off, as before")
        // Which chat: the open one when Arc works in it, else the only one; none when ambiguous.
        let two = AgentsState.parse(["active": true, "jobs": [], "chat": [
            ["id": "chat:m1", "status": "working", "chat_id": "c1", "stoppable": true],
            ["id": "chat:m2", "status": "working", "chat_id": "c2", "stoppable": true]]])
        expect(arcStopChat(two, openChat: "c2") == "c2" && arcStopChat(two, openChat: "c9") == nil && arcStopChat(nil, openChat: "c1") == nil,
               "the open chat first, never a guess")
        let one = AgentsState.parse(["active": true, "jobs": [["id": "j1", "status": "working", "chat_id": "c3", "stoppable": true]]])
        expect(arcStopChat(one, openChat: nil) == "c3" && agentStopChat("chat:m1", state: two) == "c1", "the only job's chat; a chat row's Ferma")
        // Live on de314b63: while a job's first turn ran, the panel read «Arc non sta lavorando.» and
        // Background activity showed no step. The host's row as /earendel/agents gives it (the board's
        // id is the journal's job id; the chat from the turn), the journal as it stood (no tool call yet).
        let line = "Project: generating the changes · step 1 of 80 · Time elapsed 0:23 · Phase 0:21 · Data received 1,970 B · Last data from the model 0 s ago"
        let running = AgentsState.parse(["active": true, "jobs": [["id": "20261130T023920852Z-61e80b11", "status": "working", "role_text": "Arc",
            "goal": "Make a simple to-do list web app in one HTML file that saves to the browser.", "chat_id": "0dbed5f6-8bca-43c0-83af-ae69dade3410",
            "stoppable": true, "elapsed_ms": 69000, "last_step": ["text": line], "agents": []]], "chat": []])!
        let open = "0dbed5f6-8bca-43c0-83af-ae69dade3410"
        let rows = terminalBackground(running)
        expect(panelBackground(rows, trees: running.trees, jobIDs: [], openChat: nil).isEmpty, "before: no project, nothing listed")
        expect(panelBackground(rows, trees: running.trees, jobIDs: [], openChat: open).map(\.id) == ["20261130T023920852Z-61e80b11"],
               "the open chat's running job is listed with no project yet")
        expect(panelBackground(rows, trees: running.trees, jobIDs: [], openChat: "another").isEmpty, "another chat's job is not")
        expect(rows.first?.lastStep == line, "its row says what happens now")
        let journal = JournalReader.parse("""
        {"v":1,"seq":1,"t":"2026-11-30T02:39:20.852Z","kind":"job_start","job_id":"20261130T023920852Z-61e80b11","route":"developer"}
        {"v":1,"seq":2,"t":"2026-11-30T02:39:20.852Z","kind":"request","text":"Make a simple to-do list web app in one HTML file that saves to the browser."}
        {"v":1,"seq":3,"t":"2026-11-30T02:39:20.852Z","kind":"baseline","files":{}}
        """, jobID: "20261130T023920852Z-61e80b11", project: "progetto-df92259e42a3", streams: nil)
        expect(activitySteps(journal).isEmpty, "the journal alone has no step yet")
        expect(runningNow(journal, trees: running.trees) == line, "the running job's card shows the host's step")
        expect(runningNow(journal, trees: []) == nil, "no live row, nothing invented")
        // The side panel's Background activity is the open chat's only (founder, 2026-11-30): its
        // running job on top, its finished jobs below; another chat's work is not there.
        var mine = journal
        mine.chatID = open
        var finished = journal
        finished.jobID = "20261129T100000000Z-aaaa"
        finished.ended = true
        finished.outcome = "failed"
        finished.chatID = open
        var elsewhere = finished
        elsewhere.jobID = "20261129T090000000Z-bbbb"
        elsewhere.outcome = "delivered"
        elsewhere.chatID = "another"
        let other = AgentsState.parse(["active": true, "jobs": [["id": "j-other", "status": "working", "chat_id": "another", "stoppable": true]], "chat": []])!
        let both = terminalBackground(running) + terminalBackground(other)
        let trees = running.trees + other.trees
        let activity = chatActivity(background: both, trees: trees, jobs: [mine, finished, elsewhere], chat: open, now: Date())
        expect(activity.running.map(\.id) == ["20261130T023920852Z-61e80b11"] && activity.finished.map(\.jobID) == [finished.jobID] && activity.failed == 1,
               "only the open chat's: \(activity.running.map(\.id)) \(activity.finished.map(\.jobID))")
        expect(chatActivity(background: both, trees: trees, jobs: [mine, finished, elsewhere], chat: "another", now: Date()).running.map(\.id) == ["j-other"],
               "switching chat switches the list")
        expect(chatActivity(background: both, trees: trees, jobs: [mine], chat: nil, now: Date()) == ChatActivity(), "no chat, nothing")
        // Second 1 of a new chat's request (live 2026-11-30: «Running 0 · Open a chat…»): the host's row of
        // the request being routed names no chat yet; with no chat open it is the work running.
        let sent = AgentsState.parse(["active": true, "jobs": [], "chat": [["id": "chat:m-new", "status": "working", "chat_id": NSNull(), "role_text": "Arc",
                                                                         "last_step": ["text": "Arc reads the request"], "elapsed_ms": 1000]]])!
        expect(chatActivity(background: both + terminalBackground(sent), trees: trees, jobs: [mine], chat: nil, now: Date()).running.map(\.id) == ["chat:m-new"],
               "a request just sent from a new chat is running at once")
        expect(chatActivity(background: both + terminalBackground(sent), trees: trees, jobs: [mine], chat: open, now: Date()).running.map(\.id) == ["20261130T023920852Z-61e80b11"],
               "an open chat shows only its own")
        let presenter = TerminalPresenter()
        let compact = presenter.view
        compact.compactInPanel()
        compact.chatFilter = open
        compact.show(TerminalState(background: both, jobs: [mine, finished, elsewhere], agentsKnown: true), trees: trees)
        expect(compact.compact && compact.chatShown.running.count == 1 && compact.chatShown.finished.count == 1, "the panel page shows the chat's")
        func texts(_ view: NSView) -> [String] {
            ((view as? NSTextField).map { [$0.stringValue] } ?? (view as? NSButton).map { [$0.title] } ?? []) + view.subviews.flatMap(texts)
        }
        let said = texts(compact)
        expect(said.contains("In corso 1") && said.contains("Finiti 1 · 1 non riuscito") && !said.contains(where: { $0.contains("j-other") }),
               "heading, card and the finished line: \(said)")
        expect(compact.stopButtons["agent:20261130T023920852Z-61e80b11"] != nil, "the running card has its Stop")
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        let chatPage = WKWebView(frame: .zero, configuration: config)
        let startup = try! String(contentsOfFile: "chat-startup.js", encoding: .utf8)
        let fakeHost = """
        localStorage.setItem('token', 'test-login');
        window.requests = [];
        window.fetch = async (request) => {
          if (request instanceof Request) {
            window.requests.push([request.method, new URL(request.url).pathname,
              request.headers.get('Authorization'), request.headers.get('X-Earendel-Window')].join(' '));
          }
          return new Response('{}', {status: 403});
        };
        """
        chatPage.configuration.userContentController.addUserScript(WKUserScript(source: fakeHost + "\n" + startup, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        chatPage.loadHTMLString("<body><div id='message-input-container'></div></body>", baseURL: URL(string: "http://127.0.0.1:47321/c/" + open))
        wait(10) { !chatPage.isLoading }
        var status: Int?
        presenter.stopChat = { chat, done in
            runChatStop(in: chatPage, chat: chat) { code in status = code; done(code) }
        }
        ConfirmAction.answer = { _ in false }
        compact.stopButtons["agent:" + mine.jobID]!.performClick(nil)
        ConfirmAction.answer = nil
        expect(texts(compact).contains("Fermo in corso") && compact.stopButtons.isEmpty, "the card reflects the pending request")
        wait(10) { status != nil }
        var requests: [String]?
        chatPage.evaluateJavaScript("window.requests") { value, _ in requests = value as? [String] }
        wait(5) { requests != nil }
        expect(requests == ["POST /api/tasks/chat/" + open + "/stop Bearer test-login test-window"], "only the selected job's authenticated Stop: \(requests ?? [])")
        expect(status == 403 && compact.stopButtons["agent:" + mine.jobID]?.isEnabled == true, "a refused Stop can be retried")
        expect(stepsSummary([ActivityStep(text: "a", ok: true, command: nil, times: 3), ActivityStep(text: "b", ok: false, command: nil)], helpersRunning: 2)
               == "4 passi, 2 in corso, 1 non riuscito", "the steps folded in one line")
        expect(stepsSummary([ActivityStep(text: "a", ok: true, command: nil)], helpersRunning: 0) == "1 passo", "zero parts left out")
        // Founder, 2026-11-30: «0 steps» under a job whose model was thinking read as nothing happening.
        let thinking = runningLines([], helpersRunning: 0, now: nil)
        expect(thinking.steps == nil && thinking.now == "Sto pensando…", "before the first step the card says the model thinks: \(thinking)")
        let working = runningLines([ActivityStep(text: "a", ok: true, command: nil)], helpersRunning: 0, now: "Eseguo npm test…")
        expect(working.steps == "1 passo" && working.now == "Eseguo npm test…", "the steps, then what happens now in plain words: \(working)")
        compact.toggle("finished")
        expect(compact.opened.contains("finished") && texts(compact).contains(where: { $0.hasPrefix("Make a simple") }), "the finished line opens the jobs")
        compact.chatFilter = "another"
        expect(!compact.opened.contains("finished") && compact.chatShown.running.map(\.id) == ["j-other"] && compact.chatShown.finished.map(\.jobID) == [elsewhere.jobID],
               "another chat: its own list, folded again")
        // The session's project for the panel: chat-files says none until a delivery; the row names it.
        expect(statusProject(files: nil, row: "progetto-df92259e42a3") == "progetto-df92259e42a3", "the row's project")
        var started: [URL] = []
        dock.start = { directory, columns, rows in
            started.append(directory)
            return ShellSession(shell: "/bin/sh", directory: directory, columns: columns, rows: rows)
        }
        expect(dock.openShell(), "a shell opens")
        // Live test 2026-11-29 (J4): `python3 main.py` failed in the project's terminal (no numpy): the job had
        // put its libraries in build/venv. A shell in a project with that environment starts inside it.
        let venv = folder.appendingPathComponent("build/venv/bin")
        expect(ShellSession.activation(directory: folder, shell: "/bin/zsh") == nil, "no environment, nothing typed")
        try? FileManager.default.createDirectory(at: venv, withIntermediateDirectories: true)
        FileManager.default.createFile(atPath: venv.appendingPathComponent("activate").path, contents: Data())
        FileManager.default.createFile(atPath: venv.appendingPathComponent("activate.fish").path, contents: Data())
        expect(ShellSession.activation(directory: folder, shell: "/bin/zsh") == ". build/venv/bin/activate\r"
               && ShellSession.activation(directory: folder, shell: "/opt/homebrew/bin/fish") == "source build/venv/bin/activate.fish\r",
               "the project's Python first: \(ShellSession.activation(directory: folder, shell: "/bin/zsh") ?? "none")")
        try? FileManager.default.removeItem(at: folder.appendingPathComponent("build"))
        let name = (ShellSession.loginShell() as NSString).lastPathComponent
        tabs = dock.tabsBar.tabViews
        expect(tabs.map(\.title.stringValue) == ["Comandi di Arc", "\(name) 1"] && tabs[1].active && page.isHidden && started == [folder] && dock.stop.isEnabled,
               "the shell's tab, in the project folder: \(tabs.map(\.title.stringValue)) \(started)")
        dock.openShell()
        expect(dock.shells.count == 2 && dock.active == 2, "a second shell")
        // Live C-038: zsh 3's screen was read while zsh 4 showed; a hidden tab's screen is out of
        // accessibility (VoiceOver), the shown one is in.
        expect(!dock.shells[0].view.isAccessibilityElement() && dock.shells[1].view.isAccessibilityElement(),
               "only the shown terminal is an accessibility element")
        let first = dock.shells[0].session!
        var exited = false
        first.onExit = { _ in exited = true }
        dock.closeShell(1)
        wait(10) { exited }
        tabs = dock.tabsBar.tabViews
        expect(exited && tabs.count == 2 && dock.active == 1 && tabs[1].title.stringValue == "\(name) 2", "closing a tab hangs its shell up")
        dock.select(0)
        expect(!page.isHidden && dock.shells[0].view.isHidden && !dock.stop.isEnabled, "back to Arc's tab")
        // Quitting the app hangs up every shell, not only the window going away (final26).
        let second = dock.shells[0].session!
        var ended = false
        second.onExit = { _ in ended = true }
        dock.closeAll()
        wait(10) { ended }
        expect(ended && second.exited, "every shell ends when the app quits")
        tabBar()
        fonts()
        withExtendedLifetime((window, arc)) {}
    }

    // MARK: The window never grows

    /// The width `view` keeps when something at priority 501 asks for zero: what a window must give it.
    static func squeezed(_ view: NSView) -> CGFloat {
        let box = NSView(frame: NSRect(x: 0, y: 0, width: 3_000, height: 900))
        view.removeFromSuperview()
        view.translatesAutoresizingMaskIntoConstraints = false
        box.addSubview(view)
        let zero = view.widthAnchor.constraint(equalToConstant: 0)
        zero.priority = NSLayoutConstraint.Priority(501)
        NSLayoutConstraint.activate([view.leadingAnchor.constraint(equalTo: box.leadingAnchor), view.topAnchor.constraint(equalTo: box.topAnchor),
                                     view.bottomAnchor.constraint(equalTo: box.bottomAnchor), zero])
        box.layoutSubtreeIfNeeded()
        let width = view.frame.width
        view.removeFromSuperview()
        return width
    }

    static func attachmentWidth() {
        let root = NSView(), sidebar = SessionsSidebarView(frame: .zero), chat = WKWebView(frame: .zero)
        chat.translatesAutoresizingMaskIntoConstraints = false
        let host = ChatPanelHost(frame: .zero), status = StatusBarView(frame: .zero)
        let layout = layoutWorkspace(root: root, sidebar: sidebar, chat: chat, right: host, status: status)
        let window = NSWindow(contentRect: NSRect(x: -3000, y: -3000, width: 1100, height: 720),
                              styleMask: [.titled, .resizable], backing: .buffered, defer: false)
        window.contentView = root
        window.alphaValue = 0
        window.orderFront(nil)
        defer { window.orderOut(nil) }
        layout.showSidebar(true, sidebar, animated: false)
        layout.showPanel(false)
        let editor = CodeEditorView(frame: .zero)
        let panel = NSView(), page = WKWebView(frame: .zero)
        let close = NSButton(title: "Close", target: nil, action: nil)
        for view in [panel, close, page] { view.translatesAutoresizingMaskIntoConstraints = false }
        [close, page, editor].forEach(panel.addSubview)
        root.addSubview(panel)
        NSLayoutConstraint.activate([
            panel.trailingAnchor.constraint(equalTo: root.trailingAnchor), panel.widthAnchor.constraint(equalToConstant: 440),
            panel.topAnchor.constraint(equalTo: root.safeAreaLayoutGuide.topAnchor), panel.bottomAnchor.constraint(equalTo: status.topAnchor),
            close.topAnchor.constraint(equalTo: panel.topAnchor, constant: 10), close.trailingAnchor.constraint(equalTo: panel.trailingAnchor, constant: -12),
            page.topAnchor.constraint(equalTo: close.bottomAnchor, constant: 8), page.bottomAnchor.constraint(equalTo: panel.bottomAnchor),
            page.leadingAnchor.constraint(equalTo: panel.leadingAnchor), page.trailingAnchor.constraint(equalTo: panel.trailingAnchor),
            editor.topAnchor.constraint(equalTo: page.topAnchor), editor.bottomAnchor.constraint(equalTo: page.bottomAnchor),
            editor.leadingAnchor.constraint(equalTo: page.leadingAnchor), editor.trailingAnchor.constraint(equalTo: page.trailingAnchor),
        ])
        page.isHidden = true
        var played = false
        editor.onOpenHTML = { html, name in played = html == "<canvas></canvas>" && name == "game.html" }
        editor.showAttachment(text: "<canvas></canvas>", name: "game.html", html: true)
        let beside = chat.trailingAnchor.constraint(equalTo: panel.leadingAnchor)
        layout.showFilePreview(beside: beside)
        for width in [1100, 900] {
            window.setContentSize(NSSize(width: width, height: 720))
            layout.refit()
            root.layoutSubtreeIfNeeded()
            expect(!layout.chatToEnd.isActive && beside.isActive && abs(editor.frame.width - 440) < 1,
                   "the attachment keeps its visible 440 pt after a refit: editor=\(editor.frame.width), end=\(layout.chatToEnd.isActive)")
            let button = editor.browserButton
            let point = button.convert(NSPoint(x: button.bounds.midX, y: button.bounds.midY), to: nil)
            expect(root.hitTest(root.convert(point, from: nil)) === button, "mouse reaches Open in browser at its visible centre")
        }
        let button = editor.browserButton
        let point = button.convert(NSPoint(x: button.bounds.midX, y: button.bounds.midY), to: nil)
        func mouse(_ type: NSEvent.EventType) -> NSEvent {
            NSEvent.mouseEvent(with: type, location: point, modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime,
                               windowNumber: window.windowNumber, context: nil, eventNumber: 1, clickCount: 1, pressure: 1)!
        }
        NSApp.postEvent(mouse(.leftMouseUp), atStart: true)
        window.sendEvent(mouse(.leftMouseDown))
        window.sendEvent(mouse(.leftMouseUp))
        expect(played, "clicking the editor button opens this attachment")
        layout.showFilePreview(beside: nil)
        expect(layout.chatToEnd.isActive, "closing the attachment returns the chat to the window edge")
    }

    /// Live 2026-12-01: a fresh 910 pt window opened the side panel (Background activity) as a strip
    /// 67 pt wide that no drag could widen, the saved width being 460. The window is laid out with the
    /// panel closed, as at launch, then the panel opens: in every window width, with the sessions shown
    /// and hidden, with and without the bottom section, the panel is at least its minimum and as wide as
    /// the fit says; a drag of its edge widens it and narrows it down to the minimum, never below.
    static func panelFloor() {
        let least = CGFloat(PaneWidths.panelRange.lowerBound)
        for width in [900.0, 1000.0, 1200.0, 1440.0] {
            for sessions in [true, false] {
                for bottom in [false, true] {
                    let name = "window \(Int(width)), sessions \(sessions ? "shown" : "hidden"), bottom \(bottom ? "shown" : "hidden")"
                    let suite = "earendel-floor-\(getpid())"
                    let defaults = UserDefaults(suiteName: suite)!
                    defer { defaults.removePersistentDomain(forName: suite) }
                    defaults.set(460.0, forKey: PaneWidths.panelKey)
                    let root = NSView()
                    let sidebar = SessionsSidebarView(frame: .zero)
                    let chat = NSView()
                    chat.translatesAutoresizingMaskIntoConstraints = false
                    let host = ChatPanelHost(frame: .zero)
                    host.show(ChatPanelTabs(open: [.activity], selected: .activity))
                    let activity = TerminalPageView()
                    activity.compactInPanel()
                    activity.show(TerminalState(background: [], jobs: [], agentsKnown: true), trees: [])
                    let layout = layoutWorkspace(root: root, sidebar: sidebar, chat: chat, right: host, status: StatusBarView(frame: .zero),
                                                 widths: PaneWidths(defaults: defaults))
                    let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: width, height: 800), styleMask: [.titled, .resizable, .closable],
                                          backing: .buffered, defer: false)
                    WindowChrome.apply(window)
                    window.minSize = NSSize(width: 760, height: 650)
                    window.contentView = root
                    // On screen, as at launch (fully transparent, never key): a window never shown kept
                    // the panel's width where the real one did not.
                    window.alphaValue = 0
                    window.orderFront(nil)
                    defer { window.orderOut(nil) }
                    func settle() { window.layoutIfNeeded(); root.layoutSubtreeIfNeeded(); wait(0.1) { false } }
                    layout.showSidebar(sessions, sidebar, animated: false)
                    layout.showTerminal(bottom)
                    layout.showPanel(false)
                    settle()
                    // As openPanel does: the section goes in, then the panel opens.
                    host.place(activity)
                    layout.showPanel(true)
                    settle()
                    let side = sessions ? CGFloat(layout.sidebarWidth.constant) : 0
                    let wanted = max(least, min(460, CGFloat(width) - side - CGFloat(PaneWidths.chatMin)))
                    FileHandle.standardError.write(Data("panel floor: \(name): panel \(host.frame.width), chat \(chat.frame.width)\n".utf8))
                    expect(host.frame.width >= least - 0.5, "\(name): the panel keeps its minimum \(least): \(host.frame.width)")
                    expect(abs(host.frame.width - wanted) < 0.5, "\(name): the panel is \(wanted) wide: \(host.frame.width)")
                    expect(abs(host.frame.maxX - root.bounds.width) < 0.5, "\(name): the panel ends at the window's edge: \(host.frame)")
                    expect(chat.frame.width >= CGFloat(PaneWidths.chatMin) - 0.5, "\(name): the chat keeps its minimum, covered if need be: \(chat.frame.width)")
                    expect(window.frame.width == CGFloat(width), "\(name): the window keeps its width: \(window.frame.width)")
                    // Dragged to the window's left edge: as wide as leaves the chat its minimum, never below the minimum.
                    layout.panelEdge.onDrag?(0)
                    settle()
                    let widest = max(least, min(CGFloat(PaneWidths.panelRange.upperBound), CGFloat(width) - side - CGFloat(PaneWidths.chatMin)))
                    expect(abs(host.frame.width - widest) < 0.5, "\(name): a drag widens the panel to \(widest): \(host.frame.width)")
                    // Dragged to the window's right edge: the minimum.
                    layout.panelEdge.onDrag?(CGFloat(width))
                    settle()
                    expect(abs(host.frame.width - least) < 0.5, "\(name): a drag narrows the panel to its minimum: \(host.frame.width)")
                }
            }
        }
    }

    /// Live on final20: dragging a column edge grew the window to 1646 pt, past the screen, and it
    /// never came back. Dragging only shares the window's width; the window keeps its size whatever
    /// the panel holds (three terminals) and wherever the edges are dragged.
    static func limits() {
        let defaults = UserDefaults(suiteName: "earendel-limits-\(getpid())")!
        defer { defaults.removePersistentDomain(forName: "earendel-limits-\(getpid())") }
        let root = NSView()
        let sidebar = SessionsSidebarView(frame: .zero)
        let chat = NSView()
        chat.translatesAutoresizingMaskIntoConstraints = false
        let panel = ProjectPanelView(frame: .zero)
        let layout = layoutWorkspace(root: root, sidebar: sidebar, chat: chat, right: panel, status: StatusBarView(frame: .zero),
                                     widths: PaneWidths(defaults: defaults))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1280, height: 800), styleMask: [.titled, .resizable, .closable], backing: .buffered, defer: false)
        WindowChrome.apply(window)
        window.minSize = NSSize(width: 760, height: 650)
        window.contentView = root
        layout.showSidebar(true, sidebar, animated: false)
        layout.showPanel(true)
        panel.terminals.start = { _, _, _ in nil }
        for _ in 0..<3 { panel.terminals.openShell() }
        layout.tabs.show((0..<10).map { .init(title: "Sessione con un titolo lungo \($0)", state: "idle") }, active: 9)
        root.layoutSubtreeIfNeeded()
        let width = window.frame.width
        expect(width == 1280, "the window starts at 1280: \(width)")
        func settle() { window.layoutIfNeeded(); root.layoutSubtreeIfNeeded() }
        for _ in 0..<20 {
            layout.panelEdge.onDrag?(0)
            settle()
            layout.sidebarEdge.onDrag?(5_000)
            settle()
        }
        expect(window.frame.width == width && root.bounds.width == width, "dragging never grows the window: \(window.frame.width)")
        // On screen a window grows for any width its content holds at priority 500
        // (windowSizeStayPut) or more. Squeezed just above that, nothing may need more than the
        // narrowest column or window.
        let crowded = ProjectPanelView(frame: .zero)
        crowded.terminals.start = { _, _, _ in nil }
        for _ in 0..<3 { crowded.terminals.openShell() }
        crowded.terminals.arcView = { let page = TerminalPageView(); page.embed(); return page }()
        expect(squeezed(crowded) <= CGFloat(PaneWidths.panelRange.lowerBound) + 0.5, "the panel with three terminals fits its narrowest width: \(squeezed(crowded))")
        let arc = TerminalPageView()
        arc.embed()
        expect(squeezed(arc) <= CGFloat(PaneWidths.panelRange.lowerBound), "Comandi di Arc fits the panel: \(squeezed(arc))")
        // The side panel's tabs and sections fit its narrowest width too (2026-11-30).
        let host = ChatPanelHost(frame: .zero)
        var open = ChatPanelTabs()
        ChatSidePanel.allCases.forEach { open.show($0) }
        host.show(open)
        host.clearable = true
        let activity = TerminalPageView()
        activity.compactInPanel()
        for (name, view) in [("the tabbed panel", host), ("Modifiche", ChangesPanelView(frame: .zero)), ("Attività in background", activity),
                             ("File", ProjectPanelView(frame: .zero))] as [(String, NSView)] {
            expect(squeezed(view) <= CGFloat(PaneWidths.panelRange.lowerBound) + 0.5, "\(name) fits the panel: \(squeezed(view))")
        }
        for (name, page) in [("Attività di Arc", TerminalPageView()), ("Capacità", CapabilitiesPresenter().view), ("Memoria", MemoryPresenter().view)] as [(String, NSView)] {
            expect(squeezed(page) <= CGFloat(PaneWidths.chatMin), "\(name) fits the narrowest chat: \(squeezed(page))")
        }
        expect(squeezed(SessionsSidebarView(frame: .zero)) <= CGFloat(PaneWidths.sidebarRange.lowerBound), "the sidebar fits its narrowest width")
        let chatFrame = chat.convert(chat.bounds, to: nil)
        expect(chatFrame.width >= CGFloat(PaneWidths.chatMin) - 0.5, "the chat keeps its minimum: \(chatFrame.width)")
        expect(panel.frame.width == layout.rightWidth.constant && sidebar.frame.width == layout.sidebarInner.constant,
               "each column is as wide as its constraint, its content fits inside: panel \(panel.frame.width)/\(layout.rightWidth.constant)")
        // The narrowest window: everything at its minimum, still no growth.
        window.setFrame(NSRect(x: 0, y: 0, width: 760, height: 800), display: false)
        layout.refit()
        settle()
        layout.panelEdge.onDrag?(0)
        settle()
        expect(window.frame.width == 760, "a narrow window stays narrow: \(window.frame.width)")
        expect(root.fittingSize.width <= 760, "nothing inside asks for more width: \(root.fittingSize.width)")
    }

    /// The terminal's tab bar (final25: "zsh 1", "+", "Stop" and "×" drew over one another and
    /// "Comandi di…" was cut): at the panel's narrowest and at a roomy width, nothing overlaps,
    /// Stop stays whole, and with room the titles are whole.
    static func tabBar() {
        for (width, shells) in [(CGFloat(PaneWidths.panelRange.lowerBound), 3), (CGFloat(280), 1), (CGFloat(700), 3)] {
            let dock = TerminalDockView(frame: .zero)
            dock.start = { _, _, _ in nil }
            for _ in 0..<shells { dock.openShell() }
            let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: width, height: 300), styleMask: [.titled], backing: .buffered, defer: false)
            window.contentView = dock
            dock.layoutSubtreeIfNeeded()
            dock.tabsBar.layoutSubtreeIfNeeded()
            let shown = dock.tabsBar.tabViews.filter { !$0.isHidden }.map { $0.convert($0.bounds, to: nil) }
            let plus = dock.add.convert(dock.add.bounds, to: nil), stop = dock.stop.convert(dock.stop.bounds, to: nil)
            let parts = shown + [plus, stop]
            for (i, a) in parts.enumerated() {
                for b in parts[(i + 1)...] { expect(!a.insetBy(dx: 0.5, dy: 0.5).intersects(b.insetBy(dx: 0.5, dy: 0.5)), "\(width) pt: nothing overlaps: \(a) \(b)") }
            }
            expect(stop.maxX <= width && stop.width >= dock.stop.intrinsicContentSize.width - 1 && dock.tabsBar.tabViews[dock.active].isHidden == false,
                   "\(width) pt: Stop whole, the shown tab in sight: \(stop)")
            if width >= 700 {
                for tab in dock.tabsBar.tabViews {
                    expect(tab.title.frame.width >= tab.title.intrinsicContentSize.width - 1, "with room the title is whole: \(tab.title.stringValue) \(tab.title.frame.width)")
                }
            }
            expect(dock.tabsBar.tabViews[0].title.stringValue == "Comandi di Arc" && dock.tabsBar.tabViews[0].close.isHidden, "Comandi di Arc cannot close")
            withExtendedLifetime(window) {}
        }
    }

    /// The terminal's font (final25: a zsh prompt showed "?"): the bundled Nerd Font registers and
    /// has the prompt's glyphs; SF Mono lacks them but draws them through the fallback; the choices
    /// list the installed Nerd Fonts; a choice reaches the open terminal.
    static func fonts() {
        let folder = URL(fileURLWithPath: #filePath).deletingLastPathComponent().appendingPathComponent("fonts")
        expect(TerminalFont.registerBundled(folder: folder), "the bundled Nerd Font registers for this process")
        let bundled = NSFont(name: "JetBrainsMonoNFM-Regular", size: 12)!
        expect(TerminalFont.covers(bundled, TerminalFont.promptGlyphs), "the Nerd Font has the prompt's glyphs")
        let plain = NSFont.monospacedSystemFont(ofSize: 12, weight: .regular)
        expect(!TerminalFont.covers(plain, TerminalFont.promptGlyphs), "SF Mono alone lacks them (the \"?\" of final25)")
        for family in ["SF Mono", "Menlo", TerminalFont.bundledFamily] {
            expect(TerminalFont.draws(TerminalFont.font(family), TerminalFont.samplePrompt), "\(family) draws the whole prompt with its fallback")
        }
        expect(TerminalFont.font(TerminalFont.bundledFamily).familyName == TerminalFont.bundledFamily, "the bundled family by name")
        let choices = TerminalFont.choices(installed: ["Arial", "Hack Nerd Font", "Menlo", "Hack Nerd Font Mono", TerminalFont.bundledFamily])
        expect(choices == [TerminalFont.bundledFamily, "Hack Nerd Font Mono", "Hack Nerd Font", "SF Mono", "Menlo"], "choices: \(choices)")
        let defaults = UserDefaults(suiteName: "earendel-terminal-font-\(getpid())")!
        defer { defaults.removePersistentDomain(forName: "earendel-terminal-font-\(getpid())") }
        expect(TerminalFont.chosen(defaults) == TerminalFont.bundledFamily, "the bundled font by default")
        TerminalFont.choose("Menlo", defaults)
        expect(TerminalFont.chosen(defaults) == "Menlo", "a choice is saved")
        TerminalFont.choose(TerminalFont.bundledFamily, defaults)
        expect(defaults.string(forKey: TerminalFont.key) == nil, "back to the default: nothing saved")
        // An open terminal follows a change: new font, new cell, the shell told its new size.
        let view = ShellTerminalView(frame: NSRect(x: 0, y: 0, width: 600, height: 300))
        var sizes: [(Int, Int)] = []
        view.onResize = { sizes.append(($0, $1)) }
        view.useFont(NSFont(name: "Menlo", size: 16)!, bold: NSFont(name: "Menlo-Bold", size: 16)!)
        expect(view.font.familyName == "Menlo" && sizes.count == 1 && sizes[0].0 < 80, "the grid follows the font: \(sizes)")
    }
}
