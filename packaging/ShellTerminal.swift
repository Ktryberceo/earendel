import Cocoa
import Darwin

/// The person's own shell in a pseudo-terminal, in the session's project folder: the terminal of
/// the project panel (ProjectPanel.swift). It runs as the person, like Terminal.app, with nothing
/// of Arc's confinement: it is the person typing, not Arc. Closing the tab or quitting Earendel
/// hangs it up (SIGHUP to its process group), as closing a Terminal window does.
final class ShellSession {
    let pid: pid_t
    let directory: URL
    private let master: Int32
    private var reader: DispatchSourceRead?
    private var watcher: DispatchSourceProcess?
    private(set) var exited = false
    /// The shell's output, on the main queue.
    var onOutput: ((Data) -> Void)?
    /// The shell ended (exit status as `waitpid` gives it), on the main queue.
    var onExit: ((Int32) -> Void)?
    private static let io = DispatchQueue(label: "earendel.shell", qos: .userInitiated)

    /// The person's login shell: their account's, else $SHELL, else zsh.
    static func loginShell() -> String {
        if let entry = getpwuid(getuid()), let shell = entry.pointee.pw_shell, let path = String(validatingUTF8: shell),
           FileManager.default.isExecutableFile(atPath: path) {
            return path
        }
        if let shell = ProcessInfo.processInfo.environment["SHELL"], FileManager.default.isExecutableFile(atPath: shell) { return shell }
        return "/bin/zsh"
    }

    /// The environment of the shell: the app's, as a terminal sets it. Earendel's own test and
    /// engine variables stay out of the person's shell. `extra` (Impostazioni › Spazio di lavoro ›
    /// Terminale) comes first, so the terminal's own variables below always win.
    static func environment(shell: String, directory: URL, base: [String: String] = ProcessInfo.processInfo.environment,
                            extra: [String: String] = [:]) -> [String] {
        var values = base.filter { !$0.key.hasPrefix("EARENDEL_") && $0.key != "OLDPWD" }
        for (key, value) in extra where !key.hasPrefix("EARENDEL_") && !["PATH", "HOME", "SHELL", "PWD", "OLDPWD", "TERM", "TERM_PROGRAM", "USER", "LOGNAME", "TMPDIR"].contains(key) {
            values[key] = value
        }
        values["TERM"] = "xterm-256color"
        values["COLORTERM"] = "truecolor"
        values["TERM_PROGRAM"] = "Earendel"
        values["SHELL"] = shell
        values["PWD"] = directory.path
        values["LANG"] = values["LANG"] ?? "it_IT.UTF-8"
        values["HOME"] = values["HOME"] ?? FileManager.default.homeDirectoryForCurrentUser.path
        return values.map { "\($0.key)=\($0.value)" }.sorted()
    }

    /// What the shell is given to type first in a project whose programs use the project's own Python
    /// (`build/venv`, where Arc's jobs install libraries): its activation, so `python3 main.py` runs
    /// there as it ran in the job (live test 2026-11-29, J4: «No module named 'numpy'»). The login
    /// shell's profile rewrites PATH, so the environment is entered after it, as typed input. Nil
    /// without that environment.
    static func activation(directory: URL, shell: String) -> String? {
        let fish = (shell as NSString).lastPathComponent == "fish"
        let script = fish ? "build/venv/bin/activate.fish" : "build/venv/bin/activate"
        guard FileManager.default.fileExists(atPath: directory.appendingPathComponent(script).path) else { return nil }
        return (fish ? "source " : ". ") + script + "\r"
    }

    /// Starts `shell` as a login shell (`-zsh`, as Terminal does) in `directory`. Nil when the
    /// pseudo-terminal or the process cannot be made.
    init?(shell: String = ShellSession.loginShell(), directory: URL, columns: Int, rows: Int, extra: [String: String] = [:]) {
        self.directory = directory
        var size = winsize(ws_row: UInt16(max(rows, 2)), ws_col: UInt16(max(columns, 2)), ws_xpixel: 0, ws_ypixel: 0)
        // Everything the child needs is made before the fork: after it only chdir, execve and
        // _exit run, which are safe in a forked child of a threaded process.
        let name = "-" + (shell as NSString).lastPathComponent
        let argv = [name].map { strdup($0) } + [nil]
        let envp = Self.environment(shell: shell, directory: directory, extra: extra).map { strdup($0) } + [nil]
        let path = strdup(shell), folder = strdup(directory.path)
        defer {
            argv.forEach { free($0) }
            envp.forEach { free($0) }
            free(path)
            free(folder)
        }
        var fd: Int32 = -1
        let child = forkpty(&fd, nil, nil, &size)
        if child == 0 {
            if let folder { _ = chdir(folder) }
            execve(path, argv, envp)
            _exit(127)
        }
        guard child > 0, fd >= 0 else { return nil }
        pid = child
        master = fd
        _ = fcntl(master, F_SETFL, fcntl(master, F_GETFL) | O_NONBLOCK)
        _ = fcntl(master, F_SETFD, FD_CLOEXEC)
        let reader = DispatchSource.makeReadSource(fileDescriptor: master, queue: Self.io)
        reader.setEventHandler { [weak self] in self?.drain() }
        reader.setCancelHandler { [master] in close(master) }
        reader.resume()
        self.reader = reader
        let watcher = DispatchSource.makeProcessSource(identifier: pid, eventMask: .exit, queue: Self.io)
        watcher.setEventHandler { [weak self] in self?.reap() }
        watcher.resume()
        self.watcher = watcher
    }

    deinit {
        terminate()
    }

    private func drain() {
        var buffer = [UInt8](repeating: 0, count: 65_536)
        var chunk = Data()
        while true {
            let count = read(master, &buffer, buffer.count)
            if count > 0 {
                chunk.append(buffer, count: count)
                if chunk.count > 262_144 { break }
                continue
            }
            if count == 0 || (errno != EAGAIN && errno != EINTR) {
                // EOF or EIO: the shell side closed.
                reader?.cancel()
            }
            break
        }
        guard !chunk.isEmpty else { return }
        DispatchQueue.main.async { [weak self] in self?.onOutput?(chunk) }
    }

    private func reap() {
        var status: Int32 = 0
        _ = waitpid(pid, &status, WNOHANG)
        watcher?.cancel()
        DispatchQueue.main.async { [weak self] in
            guard let self, !self.exited else { return }
            self.exited = true
            self.onExit?(status)
        }
    }

    func write(_ text: String) { write(Data(text.utf8)) }

    func write(_ data: Data) {
        guard !exited else { return }
        Self.io.async { [master] in
            data.withUnsafeBytes { raw in
                var offset = 0
                var tries = 0
                while offset < raw.count, tries < 200 {
                    let written = Darwin.write(master, raw.baseAddress! + offset, raw.count - offset)
                    if written > 0 { offset += written; continue }
                    if errno == EAGAIN || errno == EINTR { tries += 1; usleep(2_000); continue }
                    break
                }
            }
        }
    }

    func resize(columns: Int, rows: Int) {
        var size = winsize(ws_row: UInt16(max(rows, 2)), ws_col: UInt16(max(columns, 2)), ws_xpixel: 0, ws_ypixel: 0)
        _ = ioctl(master, TIOCSWINSZ, &size)
    }

    /// Stop: Ctrl-C, as typed, so the shell's line discipline interrupts the running command.
    func interrupt() { write("\u{03}") }

    /// Hangs the shell up and everything it started in its process group.
    func terminate() {
        guard !exited else { return }
        kill(-pid, SIGHUP)
        kill(pid, SIGHUP)
    }
}

/// Draws a TerminalScreen and sends keys and pastes to the shell. Text is selectable by dragging
/// and copied with ⌘C; the wheel scrolls back through what scrolled away.
final class ShellTerminalView: NSView {
    private(set) var screen = TerminalScreen(columns: 80, rows: 24)
    /// Bytes for the shell: keys, pastes, replies to its questions.
    var onInput: ((String) -> Void)?
    /// The grid changed size (the shell is told).
    var onResize: ((Int, Int) -> Void)?
    /// The chosen terminal font with the Nerd Font behind it for the prompt's glyphs (TerminalFont).
    private(set) var font = TerminalFont.font()
    private var bold = TerminalFont.font(weight: .bold)
    private var fontObserver: NSObjectProtocol?
    private(set) var cell = NSSize(width: 7, height: 15)
    /// Lines scrolled back from the bottom (0: the live screen).
    private(set) var scrollOffset = 0
    private var selection: (start: (row: Int, column: Int), end: (row: Int, column: Int))?
    private var focused = false { didSet { needsDisplay = true } }

    override init(frame: NSRect) {
        super.init(frame: frame)
        measure()
        setAccessibilityElement(true)
        setAccessibilityRole(.textArea)
        setAccessibilityLabel(L("Terminale"))
        fontObserver = NotificationCenter.default.addObserver(forName: TerminalFont.changed, object: nil, queue: .main) { [weak self] _ in
            self?.useFont(TerminalFont.font(), bold: TerminalFont.font(weight: .bold))
        }
    }

    deinit {
        if let fontObserver { NotificationCenter.default.removeObserver(fontObserver) }
    }

    private func measure() {
        let advance = ("M" as NSString).size(withAttributes: [.font: font]).width
        cell = NSSize(width: ceil(advance * 2) / 2, height: ceil(font.ascender - font.descender + font.leading) + 2)
    }

    /// A new font: the cell size changes, so the grid and the shell's size follow.
    func useFont(_ regular: NSFont, bold heavy: NSFont) {
        font = regular
        bold = heavy
        measure()
        let size = frame.size
        screen.resize(columns: max(10, Int((size.width - 12) / cell.width)), rows: max(3, Int((size.height - 8) / cell.height)))
        onResize?(screen.columns, screen.rows)
        needsDisplay = true
    }

    required init?(coder: NSCoder) { nil }

    override var isFlipped: Bool { true }
    override var acceptsFirstResponder: Bool { true }
    override func becomeFirstResponder() -> Bool { focused = true; return true }
    override func resignFirstResponder() -> Bool { focused = false; return true }

    override func accessibilityValue() -> Any? { screen.allText() }
    /// A terminal in a tab not shown is out of accessibility: VoiceOver read zsh 3 while zsh 4 showed (C-038).
    override func isAccessibilityElement() -> Bool { !isHiddenOrHasHiddenAncestor && super.isAccessibilityElement() }
    override func isAccessibilityHidden() -> Bool { isHiddenOrHasHiddenAncestor || super.isAccessibilityHidden() }

    func feed(_ data: Data) {
        screen.feed(data)
        let replies = screen.replies
        screen.replies.removeAll()
        replies.forEach { onInput?($0) }
        scrollOffset = 0
        needsDisplay = true
    }

    /// The grid for the view's size; the shell learns it through `onResize`.
    override func setFrameSize(_ newSize: NSSize) {
        super.setFrameSize(newSize)
        let columns = max(10, Int((newSize.width - 12) / cell.width))
        let rows = max(3, Int((newSize.height - 8) / cell.height))
        guard columns != screen.columns || rows != screen.rows else { return }
        screen.resize(columns: columns, rows: rows)
        onResize?(columns, rows)
        needsDisplay = true
    }

    // MARK: Drawing

    /// The 16 ANSI colours: the logo's palette for the accents, Terminal's for the rest.
    private static let ansi: [NSColor] = [
        0x1d1f24, 0xd0544f, 0x5fae6f, 0xd7a541, 0x5b8fd6, 0xb06fc8, 0x4fb3bf, 0xc8ccd2,
        0x6b7079, 0xf0716b, 0x7fcb8d, 0xf2c262, 0x7ca9ee, 0xcb8ce0, 0x6fd0db, 0xf2f4f7,
    ].map { NSColor(srgbRed: CGFloat($0 >> 16 & 0xff) / 255, green: CGFloat($0 >> 8 & 0xff) / 255, blue: CGFloat($0 & 0xff) / 255, alpha: 1) }

    static func color(_ color: TerminalColor, fallback: NSColor) -> NSColor {
        switch color {
        case .standard: return fallback
        case .indexed(let index) where index < 16: return ansi[index]
        case .indexed(let index) where index < 232:
            let n = index - 16
            let level = { (v: Int) in CGFloat(v == 0 ? 0 : 55 + v * 40) / 255 }
            return NSColor(srgbRed: level(n / 36), green: level(n / 6 % 6), blue: level(n % 6), alpha: 1)
        case .indexed(let index):
            let grey = CGFloat(8 + (index - 232) * 10) / 255
            return NSColor(srgbRed: grey, green: grey, blue: grey, alpha: 1)
        case .rgb(let r, let g, let b):
            return NSColor(srgbRed: CGFloat(r) / 255, green: CGFloat(g) / 255, blue: CGFloat(b) / 255, alpha: 1)
        }
    }

    /// The lines shown now: the end of the scrollback while scrolled back, then the screen.
    private var shownLines: [[TerminalCell]] {
        let all = Array(screen.scrollback.suffix(scrollOffset)) + screen.lines
        return Array(all.prefix(screen.rows))
    }

    override func draw(_ dirtyRect: NSRect) {
        TerminalPalette.background.setFill()
        bounds.fill()
        let origin = NSPoint(x: 6, y: 4)
        let text = TerminalPalette.text
        for (row, line) in shownLines.enumerated() {
            let y = origin.y + CGFloat(row) * cell.height
            guard y < dirtyRect.maxY, y + cell.height > dirtyRect.minY else { continue }
            var column = 0
            while column < line.count {
                // A run of cells with the same style draws as one string.
                let style = line[column].style
                var end = column + 1
                while end < line.count, line[end].style == style { end += 1 }
                var foreground = Self.color(style.foreground, fallback: text)
                var background = Self.color(style.background, fallback: .clear)
                if style.inverse {
                    (foreground, background) = (background == .clear ? TerminalPalette.background : background, foreground)
                }
                if style.bold, case .indexed(let index) = style.foreground, index < 8 { foreground = Self.ansi[index + 8] }
                if style.faint { foreground = foreground.withAlphaComponent(0.6) }
                let rect = NSRect(x: origin.x + CGFloat(column) * cell.width, y: y, width: CGFloat(end - column) * cell.width, height: cell.height)
                if background != .clear {
                    background.setFill()
                    rect.fill()
                }
                let run = String(line[column..<end].map(\.character))
                if run.contains(where: { $0 != " " }) {
                    var attributes: [NSAttributedString.Key: Any] = [.font: style.bold ? bold : font, .foregroundColor: foreground]
                    if style.underline { attributes[.underlineStyle] = NSUnderlineStyle.single.rawValue }
                    if style.italic { attributes[.obliqueness] = 0.15 }
                    // Cell by cell, so a glyph wider than the cell never shifts the rest of the line.
                    for (offset, character) in run.enumerated() where character != " " {
                        (String(character) as NSString).draw(at: NSPoint(x: rect.minX + CGFloat(offset) * cell.width, y: y + 1), withAttributes: attributes)
                    }
                }
                column = end
            }
        }
        drawSelection(origin: origin)
        if screen.cursorVisible, scrollOffset == 0 {
            let rect = NSRect(x: origin.x + CGFloat(screen.cursorColumn) * cell.width, y: origin.y + CGFloat(screen.cursorRow) * cell.height,
                              width: cell.width, height: cell.height)
            EarendelPalette.accent.withAlphaComponent(focused ? 0.75 : 0.0).setFill()
            rect.fill()
            if !focused {
                EarendelPalette.accent.setStroke()
                NSBezierPath(rect: rect.insetBy(dx: 0.5, dy: 0.5)).stroke()
            }
        }
    }

    private func drawSelection(origin: NSPoint) {
        guard let (start, end) = orderedSelection() else { return }
        EarendelPalette.accent.withAlphaComponent(0.3).setFill()
        for row in start.row...end.row {
            let first = row == start.row ? start.column : 0
            let last = row == end.row ? end.column : screen.columns - 1
            guard last >= first else { continue }
            NSRect(x: origin.x + CGFloat(first) * cell.width, y: origin.y + CGFloat(row) * cell.height,
                   width: CGFloat(last - first + 1) * cell.width, height: cell.height).fill()
        }
    }

    // MARK: Keys

    override func keyDown(with event: NSEvent) {
        if event.modifierFlags.contains(.command) {
            super.keyDown(with: event)
            return
        }
        selection = nil
        let applicationCursor = screen.applicationCursor
        let key: TerminalKey?
        switch Int(event.keyCode) {
        case 126: key = .up
        case 125: key = .down
        case 124: key = .right
        case 123: key = .left
        case 115: key = .home
        case 119: key = .end
        case 116: key = .pageUp
        case 121: key = .pageDown
        case 117: key = .forwardDelete
        case 51: key = .text("\u{7f}")
        case 36, 76: key = .text("\r")
        case 53: key = .text("\u{1b}")
        case 48: key = .text(event.modifierFlags.contains(.shift) ? "\u{1b}[Z" : "\t")
        default:
            if event.modifierFlags.contains(.control), let character = event.charactersIgnoringModifiers?.first,
               let code = TerminalKey.control(character) {
                key = .text(code)
            } else if let text = event.characters, !text.isEmpty {
                key = .text(text)
            } else {
                key = nil
            }
        }
        guard let key else { return }
        onInput?(key.bytes(applicationCursor: applicationCursor))
        scrollOffset = 0
        needsDisplay = true
    }

    @objc func paste(_ sender: Any?) {
        guard let text = NSPasteboard.general.string(forType: .string), !text.isEmpty else { return }
        onInput?(TerminalKey.paste(text, bracketed: screen.bracketedPaste))
    }

    @objc func copy(_ sender: Any?) {
        guard let text = selectedText(), !text.isEmpty else { return }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
    }

    override func selectAll(_ sender: Any?) {
        selection = ((0, 0), (screen.rows - 1, screen.columns - 1))
        needsDisplay = true
    }

    // MARK: Mouse

    private func position(_ event: NSEvent) -> (row: Int, column: Int) {
        let point = convert(event.locationInWindow, from: nil)
        let row = min(screen.rows - 1, max(0, Int((point.y - 4) / cell.height)))
        let column = min(screen.columns - 1, max(0, Int((point.x - 6) / cell.width)))
        return (row, column)
    }

    override func mouseDown(with event: NSEvent) {
        window?.makeFirstResponder(self)
        let start = position(event)
        selection = nil
        needsDisplay = true
        while let next = window?.nextEvent(matching: [.leftMouseDragged, .leftMouseUp]) {
            let end = position(next)
            if end != start || selection != nil { selection = (start, end) }
            needsDisplay = true
            if next.type == .leftMouseUp { break }
        }
    }

    override func scrollWheel(with event: NSEvent) {
        let lines = Int((event.scrollingDeltaY / (event.hasPreciseScrollingDeltas ? cell.height : 1)).rounded())
        guard lines != 0, !screen.alternate else { return }
        scrollOffset = min(screen.scrollback.count, max(0, scrollOffset + lines))
        needsDisplay = true
    }

    private func orderedSelection() -> ((row: Int, column: Int), (row: Int, column: Int))? {
        guard let selection else { return nil }
        let (a, b) = (selection.start, selection.end)
        return (a.row, a.column) <= (b.row, b.column) ? (a, b) : (b, a)
    }

    func selectedText() -> String? {
        guard let (start, end) = orderedSelection() else { return nil }
        let lines = shownLines
        return (start.row...end.row).map { row -> String in
            let first = row == start.row ? start.column : 0
            let last = row == end.row ? end.column : screen.columns - 1
            guard row < lines.count, last >= first else { return "" }
            return String(lines[row][first...last].map(\.character)).replacingOccurrences(of: "\\s+$", with: "", options: .regularExpression)
        }.joined(separator: "\n")
    }
}

extension ShellTerminalView: NSMenuItemValidation {
    func validateMenuItem(_ menuItem: NSMenuItem) -> Bool {
        switch menuItem.action {
        case #selector(copy(_:)): return orderedSelection() != nil
        case #selector(paste(_:)): return NSPasteboard.general.string(forType: .string) != nil
        default: return true
        }
    }
}

/// The terminal's colours: the logo's Night and Paper in both appearances, like the dark shell
/// people know.
enum TerminalPalette {
    static let background = EarendelPalette.night
    static let text = EarendelPalette.paper
}
