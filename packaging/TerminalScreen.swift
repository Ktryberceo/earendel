import Foundation

/// The screen of the project panel's shell (ShellTerminal.swift): a grid of cells fed with the
/// bytes a shell writes, interpreting the part of xterm's control sequences that shells, prompts,
/// `less`, `top` and editors use (cursor moves, erase, insert/delete, scroll region, colours,
/// the alternate screen, bracketed paste, application cursor keys). Pure: no view, no process, so
/// TerminalCheck.swift drives it with byte strings. Not handled: double-width cells (a CJK
/// character or an emoji takes one cell), mouse reporting, sixel and other images.
struct TerminalCell: Equatable {
    var character: Character = " "
    var style = TerminalStyle()
}

enum TerminalColor: Equatable {
    case standard
    /// 0–255: the 16 ANSI colours, the 6×6×6 cube, the greys.
    case indexed(Int)
    case rgb(Int, Int, Int)
}

struct TerminalStyle: Equatable {
    var foreground = TerminalColor.standard
    var background = TerminalColor.standard
    var bold = false
    var faint = false
    var italic = false
    var underline = false
    var inverse = false
}

struct TerminalScreen {
    private(set) var columns: Int
    private(set) var rows: Int
    /// The shown grid, top line first.
    private(set) var lines: [[TerminalCell]]
    /// Lines scrolled off the top of the main screen, oldest first.
    private(set) var scrollback: [[TerminalCell]] = []
    static let scrollbackLimit = 5_000
    private(set) var cursorRow = 0
    private(set) var cursorColumn = 0
    private(set) var cursorVisible = true
    /// DECCKM: arrows send ESC O A instead of ESC [ A.
    private(set) var applicationCursor = false
    private(set) var bracketedPaste = false
    private(set) var alternate = false
    /// The window title a program set (OSC 0/2).
    private(set) var title = ""
    /// Replies the shell asked for (cursor position, device attributes), to write back.
    var replies: [String] = []

    private var style = TerminalStyle()
    private var top = 0
    private var bottom: Int
    private var pendingWrap = false
    private var autowrap = true
    private var saved: (row: Int, column: Int, style: TerminalStyle) = (0, 0, TerminalStyle())
    private var mainLines: [[TerminalCell]] = []
    private var mainCursor = (row: 0, column: 0)
    // Parser state.
    private enum State { case ground, escape, csi, osc, oscEscape, charset }
    private var state = State.ground
    private var parameters = ""
    private var intermediate = ""
    private var oscText = ""
    private var utf8: [UInt8] = []

    init(columns: Int, rows: Int) {
        self.columns = max(columns, 2)
        self.rows = max(rows, 2)
        bottom = self.rows - 1
        lines = Array(repeating: Self.blank(self.columns), count: self.rows)
    }

    static func blank(_ width: Int, style: TerminalStyle = TerminalStyle()) -> [TerminalCell] {
        Array(repeating: TerminalCell(character: " ", style: TerminalStyle(background: style.background)), count: width)
    }

    /// A shown line as text, without trailing spaces.
    func text(_ row: Int) -> String {
        String(lines[row].map(\.character)).replacingOccurrences(of: "\\s+$", with: "", options: .regularExpression)
    }

    /// Every line, scrollback included, as text (for copying).
    func allText() -> String {
        (scrollback + lines).map { String($0.map(\.character)).replacingOccurrences(of: "\\s+$", with: "", options: .regularExpression) }
            .joined(separator: "\n").replacingOccurrences(of: "\\n+$", with: "", options: .regularExpression)
    }

    // MARK: Size

    mutating func resize(columns newColumns: Int, rows newRows: Int) {
        let width = max(newColumns, 2), height = max(newRows, 2)
        guard width != columns || height != rows else { return }
        lines = lines.map { line in line.count >= width ? Array(line.prefix(width)) : line + Self.blank(width - line.count) }
        scrollback = scrollback.map { line in line.count >= width ? Array(line.prefix(width)) : line + Self.blank(width - line.count) }
        if height < rows {
            // Keep the cursor's line in sight: lines above it go to the scrollback first.
            let drop = max(0, min(rows - height, cursorRow - (height - 1)))
            if drop > 0 {
                if !alternate { pushScrollback(Array(lines.prefix(drop))) }
                lines.removeFirst(drop)
                cursorRow -= drop
            }
            lines = Array(lines.prefix(height))
        } else if height > rows {
            lines += Array(repeating: Self.blank(width), count: height - rows)
        }
        if alternate {
            // The shell's screen, kept behind the alternate one, takes the new size too.
            mainLines = Array(mainLines.map { line in line.count >= width ? Array(line.prefix(width)) : line + Self.blank(width - line.count) }.suffix(height))
            mainLines += Array(repeating: Self.blank(width), count: max(0, height - mainLines.count))
            mainCursor = (min(mainCursor.row, height - 1), min(mainCursor.column, width - 1))
        }
        columns = width
        rows = height
        top = 0
        bottom = rows - 1
        cursorRow = min(cursorRow, rows - 1)
        cursorColumn = min(cursorColumn, columns - 1)
        pendingWrap = false
    }

    // MARK: Input

    mutating func feed(_ text: String) { feed(Data(text.utf8)) }

    mutating func feed(_ data: Data) {
        for byte in data { consume(byte) }
    }

    private mutating func consume(_ byte: UInt8) {
        switch state {
        case .ground:
            ground(byte)
        case .escape:
            escape(byte)
        case .csi:
            if (0x30...0x3f).contains(byte) {
                if parameters.utf8.count < 256 { parameters.append(Character(UnicodeScalar(byte))) }
            } else if (0x20...0x2f).contains(byte) {
                intermediate.append(Character(UnicodeScalar(byte)))
            } else if (0x40...0x7e).contains(byte) {
                state = .ground
                csi(Character(UnicodeScalar(byte)))
            } else if byte == 0x1b {
                state = .escape
            } else if byte < 0x20 {
                control(byte)
            } else {
                state = .ground
            }
        case .osc:
            if byte == 0x07 { state = .ground; osc() } else if byte == 0x1b { state = .oscEscape } else if oscText.utf8.count < 4096 { oscText.unicodeScalars.append(UnicodeScalar(byte)) }
        case .oscEscape:
            // ESC \ ends the title; ESC and anything else ends it and starts a new sequence.
            state = .ground
            osc()
            if byte != 0x5c { escape(byte) }
        case .charset:
            state = .ground
        }
    }

    private mutating func ground(_ byte: UInt8) {
        if byte == 0x1b {
            utf8.removeAll()
            state = .escape
            return
        }
        if byte < 0x20 || byte == 0x7f {
            utf8.removeAll()
            control(byte)
            return
        }
        if byte < 0x80 {
            utf8.removeAll()
            put(Character(UnicodeScalar(byte)))
            return
        }
        utf8.append(byte)
        let expected = utf8[0] >= 0xf0 ? 4 : utf8[0] >= 0xe0 ? 3 : utf8[0] >= 0xc0 ? 2 : 1
        if utf8.count >= expected {
            let decoded = String(decoding: utf8, as: UTF8.self)
            utf8.removeAll()
            for character in decoded { put(character) }
        }
    }

    private mutating func control(_ byte: UInt8) {
        switch byte {
        case 0x08: cursorColumn = max(0, cursorColumn - 1); pendingWrap = false
        case 0x09:
            cursorColumn = min(columns - 1, (cursorColumn / 8 + 1) * 8)
            pendingWrap = false
        case 0x0a, 0x0b, 0x0c: lineFeed()
        case 0x0d: cursorColumn = 0; pendingWrap = false
        default: break
        }
    }

    private mutating func escape(_ byte: UInt8) {
        state = .ground
        switch byte {
        case 0x5b: state = .csi; parameters = ""; intermediate = ""
        case 0x5d: state = .osc; oscText = ""
        case 0x28, 0x29, 0x2a, 0x2b: state = .charset
        case 0x37: saved = (cursorRow, cursorColumn, style)
        case 0x38: restoreCursor()
        case 0x44: lineFeed()
        case 0x45: cursorColumn = 0; lineFeed()
        case 0x4d: reverseIndex()
        case 0x63: reset()
        default: break  // ESC = / ESC >: keypad modes, nothing to do
        }
    }

    private mutating func put(_ character: Character) {
        if pendingWrap {
            pendingWrap = false
            if autowrap {
                cursorColumn = 0
                lineFeed()
            }
        }
        lines[cursorRow][cursorColumn] = TerminalCell(character: character, style: style)
        if cursorColumn == columns - 1 {
            pendingWrap = true
        } else {
            cursorColumn += 1
        }
    }

    private mutating func lineFeed() {
        pendingWrap = false
        if cursorRow == bottom {
            scrollUp(1)
        } else if cursorRow < rows - 1 {
            cursorRow += 1
        }
    }

    private mutating func reverseIndex() {
        pendingWrap = false
        if cursorRow == top { scrollDown(1) } else if cursorRow > 0 { cursorRow -= 1 }
    }

    private mutating func scrollUp(_ count: Int) {
        for _ in 0..<min(count, bottom - top + 1) {
            let gone = lines.remove(at: top)
            if top == 0 && !alternate { pushScrollback([gone]) }
            lines.insert(Self.blank(columns, style: style), at: bottom)
        }
    }

    private mutating func scrollDown(_ count: Int) {
        for _ in 0..<min(count, bottom - top + 1) {
            lines.remove(at: bottom)
            lines.insert(Self.blank(columns, style: style), at: top)
        }
    }

    private mutating func pushScrollback(_ gone: [[TerminalCell]]) {
        scrollback += gone
        if scrollback.count > Self.scrollbackLimit { scrollback.removeFirst(scrollback.count - Self.scrollbackLimit) }
    }

    private mutating func restoreCursor() {
        cursorRow = min(saved.row, rows - 1)
        cursorColumn = min(saved.column, columns - 1)
        style = saved.style
        pendingWrap = false
    }

    private mutating func reset() {
        let size = (columns, rows)
        self = TerminalScreen(columns: size.0, rows: size.1)
    }

    // MARK: Sequences

    private mutating func osc() {
        let parts = oscText.split(separator: ";", maxSplits: 1, omittingEmptySubsequences: false)
        if parts.count == 2, parts[0] == "0" || parts[0] == "2" { title = String(parts[1]) }
    }

    private mutating func csi(_ final: Character) {
        let privateMode = parameters.hasPrefix("?")
        let raw = parameters.trimmingCharacters(in: CharacterSet(charactersIn: "?>=<"))
        // Capped as xterm does, so no parameter can overflow the arithmetic below.
        let values = raw.split(separator: ";", omittingEmptySubsequences: false).map { min(Int($0) ?? 0, 9_999) }
        func value(_ index: Int, _ fallback: Int = 1) -> Int {
            index < values.count && values[index] > 0 ? values[index] : fallback
        }
        guard intermediate.isEmpty else { return }  // DECSCUSR and the like: nothing to draw
        switch final {
        case "A": cursorRow = max(cursorRow >= top ? top : 0, cursorRow - value(0)); pendingWrap = false
        case "B", "e": cursorRow = min(cursorRow <= bottom ? bottom : rows - 1, cursorRow + value(0)); pendingWrap = false
        case "C", "a": cursorColumn = min(columns - 1, cursorColumn + value(0)); pendingWrap = false
        case "D": cursorColumn = max(0, cursorColumn - value(0)); pendingWrap = false
        case "E": cursorColumn = 0; cursorRow = min(rows - 1, cursorRow + value(0)); pendingWrap = false
        case "F": cursorColumn = 0; cursorRow = max(0, cursorRow - value(0)); pendingWrap = false
        case "G", "`": cursorColumn = min(columns - 1, value(0) - 1); pendingWrap = false
        case "d": cursorRow = min(rows - 1, value(0) - 1); pendingWrap = false
        case "H", "f":
            cursorRow = min(rows - 1, value(0) - 1)
            cursorColumn = min(columns - 1, value(1) - 1)
            pendingWrap = false
        case "J": eraseDisplay(values.first ?? 0)
        case "K": eraseLine(values.first ?? 0)
        case "L": if (top...bottom).contains(cursorRow) { insertLines(value(0)) }
        case "M": if (top...bottom).contains(cursorRow) { deleteLines(value(0)) }
        case "@":
            let count = min(value(0), columns - cursorColumn)
            lines[cursorRow].insert(contentsOf: Self.blank(count, style: style), at: cursorColumn)
            lines[cursorRow].removeLast(count)
        case "P":
            let count = min(value(0), columns - cursorColumn)
            lines[cursorRow].removeSubrange(cursorColumn..<(cursorColumn + count))
            lines[cursorRow] += Self.blank(count, style: style)
        case "X":
            let end = min(columns, cursorColumn + value(0))
            for column in cursorColumn..<end { lines[cursorRow][column] = TerminalCell(character: " ", style: TerminalStyle(background: style.background)) }
        case "S": scrollUp(value(0))
        case "T": scrollDown(value(0))
        case "m": graphics(values.isEmpty ? [0] : values)
        case "r":
            let first = value(0) - 1, last = min(rows, value(1, rows)) - 1
            if first < last { top = first; bottom = last }
            cursorRow = 0
            cursorColumn = 0
            pendingWrap = false
        case "s": saved = (cursorRow, cursorColumn, style)
        case "u": restoreCursor()
        case "h", "l": if privateMode { mode(values, on: final == "h") }
        case "n":
            if values.first == 6 { replies.append("\u{1b}[\(cursorRow + 1);\(cursorColumn + 1)R") }
            if values.first == 5 { replies.append("\u{1b}[0n") }
        case "c":
            if !parameters.hasPrefix(">") { replies.append("\u{1b}[?1;2c") }
        default:
            break
        }
    }

    private mutating func mode(_ values: [Int], on: Bool) {
        for value in values {
            switch value {
            case 1: applicationCursor = on
            case 7: autowrap = on
            case 25: cursorVisible = on
            case 2004: bracketedPaste = on
            case 47, 1047, 1049:
                guard on != alternate else { continue }
                if on {
                    if value == 1049 { saved = (cursorRow, cursorColumn, style) }
                    mainLines = lines
                    mainCursor = (cursorRow, cursorColumn)
                    lines = Array(repeating: Self.blank(columns), count: rows)
                    alternate = true
                } else {
                    lines = mainLines.count == rows ? mainLines : Array(repeating: Self.blank(columns), count: rows)
                    alternate = false
                    cursorRow = mainCursor.row
                    cursorColumn = mainCursor.column
                    if value == 1049 { restoreCursor() }
                }
                top = 0
                bottom = rows - 1
                pendingWrap = false
            default:
                break
            }
        }
    }

    private mutating func eraseDisplay(_ how: Int) {
        let blank = TerminalCell(character: " ", style: TerminalStyle(background: style.background))
        switch how {
        case 0:
            eraseLine(0)
            for row in (cursorRow + 1)..<rows { lines[row] = Array(repeating: blank, count: columns) }
        case 1:
            eraseLine(1)
            for row in 0..<cursorRow { lines[row] = Array(repeating: blank, count: columns) }
        case 2:
            lines = Array(repeating: Array(repeating: blank, count: columns), count: rows)
        case 3:
            scrollback.removeAll()
        default:
            break
        }
        pendingWrap = false
    }

    private mutating func eraseLine(_ how: Int) {
        let blank = TerminalCell(character: " ", style: TerminalStyle(background: style.background))
        let range: Range<Int>
        switch how {
        case 0: range = cursorColumn..<columns
        case 1: range = 0..<(cursorColumn + 1)
        default: range = 0..<columns
        }
        for column in range { lines[cursorRow][column] = blank }
        pendingWrap = false
    }

    private mutating func insertLines(_ count: Int) {
        for _ in 0..<min(count, bottom - cursorRow + 1) {
            lines.remove(at: bottom)
            lines.insert(Self.blank(columns, style: style), at: cursorRow)
        }
        cursorColumn = 0
        pendingWrap = false
    }

    private mutating func deleteLines(_ count: Int) {
        for _ in 0..<min(count, bottom - cursorRow + 1) {
            lines.remove(at: cursorRow)
            lines.insert(Self.blank(columns, style: style), at: bottom)
        }
        cursorColumn = 0
        pendingWrap = false
    }

    private mutating func graphics(_ values: [Int]) {
        var index = 0
        while index < values.count {
            let code = values[index]
            switch code {
            case 0: style = TerminalStyle()
            case 1: style.bold = true
            case 2: style.faint = true
            case 3: style.italic = true
            case 4: style.underline = true
            case 7: style.inverse = true
            case 22: style.bold = false; style.faint = false
            case 23: style.italic = false
            case 24: style.underline = false
            case 27: style.inverse = false
            case 30...37: style.foreground = .indexed(code - 30)
            case 39: style.foreground = .standard
            case 40...47: style.background = .indexed(code - 40)
            case 49: style.background = .standard
            case 90...97: style.foreground = .indexed(code - 90 + 8)
            case 100...107: style.background = .indexed(code - 100 + 8)
            case 38, 48:
                var color: TerminalColor?
                if index + 2 < values.count, values[index + 1] == 5 {
                    color = .indexed(min(255, max(0, values[index + 2])))
                    index += 2
                } else if index + 4 < values.count, values[index + 1] == 2 {
                    color = .rgb(values[index + 2], values[index + 3], values[index + 4])
                    index += 4
                }
                if let color { if code == 38 { style.foreground = color } else { style.background = color } }
            default:
                break
            }
            index += 1
        }
    }
}

/// What a key sends to the shell, as xterm does. `characters` is what macOS typed (already with
/// Option's characters); `control` folds a letter to its control code.
enum TerminalKey {
    case up, down, right, left, home, end, pageUp, pageDown, forwardDelete
    case text(String)

    func bytes(applicationCursor: Bool) -> String {
        let prefix = applicationCursor ? "\u{1b}O" : "\u{1b}["
        switch self {
        case .up: return prefix + "A"
        case .down: return prefix + "B"
        case .right: return prefix + "C"
        case .left: return prefix + "D"
        case .home: return prefix + "H"
        case .end: return prefix + "F"
        case .pageUp: return "\u{1b}[5~"
        case .pageDown: return "\u{1b}[6~"
        case .forwardDelete: return "\u{1b}[3~"
        case .text(let text): return text
        }
    }

    /// Ctrl with a letter or one of @[\]^_: its control code.
    static func control(_ character: Character) -> String? {
        guard let ascii = character.lowercased().first?.asciiValue else { return nil }
        switch ascii {
        case 0x61...0x7a: return String(UnicodeScalar(ascii - 0x60))
        case 0x40, 0x32: return "\u{0}"
        case 0x5b: return "\u{1b}"
        case 0x5c: return "\u{1c}"
        case 0x5d: return "\u{1d}"
        case 0x5e, 0x36: return "\u{1e}"
        case 0x5f, 0x2d: return "\u{1f}"
        default: return nil
        }
    }

    /// A paste, wrapped when the program asked for bracketed paste (so a pasted newline does not run
    /// a half-pasted command). Newlines go as carriage returns, as typed.
    static func paste(_ text: String, bracketed: Bool) -> String {
        let body = text.replacingOccurrences(of: "\r\n", with: "\r").replacingOccurrences(of: "\n", with: "\r")
        return bracketed ? "\u{1b}[200~" + body + "\u{1b}[201~" : body
    }
}
