import AppKit
import ApplicationServices
import CoreGraphics
import Foundation

// live: drives a running Earendel.app in the background, for tests/live. It never moves the
// pointer and never posts to the HID stream except `hidkey`, which only the Quick Entry scenario
// uses and only when the runner was given --hid-hotkey. Keys and text go to one pid
// (CGEvent.postToPid); everything else is accessibility (AXPress, AXValue, AXFocused, AXRaise).
// The menu bar is searched only by `menu`/`menuitems`, and never its first menu (Apple: Log Out,
// Restart, Shut Down live there).
//
// Element match (title or description unless said otherwise):
//   "=text" exact · "^text" prefix · "~text" or "text" contains · "#id" DOM id ·
//   "v=text" value exact · "v~text" value contains · "*" anything.
// Options: --window <exact title> (default: every window), --sheet (inside a sheet only),
//   --web (inside the web area only), --within <match> (inside the first element of any role
//   that matches), --nth <n> (the n-th match, from 1), --json (find: one JSON object a line).
// Exit codes: 0 done, 2 usage, 3 not found, 4 the accessibility call failed.

let args = Array(CommandLine.arguments.dropFirst())

func fail(_ code: Int32, _ message: String) -> Never {
    FileHandle.standardError.write((message + "\n").data(using: .utf8)!)
    exit(code)
}

struct Options {
    var positional: [String] = []
    var window: String?
    var sheet = false
    var web = false
    var within: String?
    var nth = 1
    var json = false
}

func parse(_ raw: [String]) -> Options {
    var o = Options()
    var i = 0
    while i < raw.count {
        switch raw[i] {
        case "--window": i += 1; o.window = i < raw.count ? raw[i] : nil
        case "--sheet": o.sheet = true
        case "--web": o.web = true
        case "--json": o.json = true
        case "--within": i += 1; o.within = i < raw.count ? raw[i] : nil
        case "--nth": i += 1; o.nth = i < raw.count ? Int(raw[i]) ?? 1 : 1
        default: o.positional.append(raw[i])
        }
        i += 1
    }
    return o
}

func attr(_ e: AXUIElement, _ name: String) -> String {
    var v: CFTypeRef?
    guard AXUIElementCopyAttributeValue(e, name as CFString, &v) == .success, let v else { return "" }
    if let s = v as? String { return s }
    if let n = v as? NSNumber { return n.stringValue }
    return ""
}

func children(_ e: AXUIElement) -> [AXUIElement] {
    var v: CFTypeRef?
    guard AXUIElementCopyAttributeValue(e, kAXChildrenAttribute as CFString, &v) == .success else { return [] }
    return (v as? [AXUIElement]) ?? []
}

struct Node {
    let element: AXUIElement
    let depth: Int
    let window: String
    let inSheet: Bool
    let inWeb: Bool
    let inside: Bool
    var role: String { attr(element, "AXRole") }
    var title: String { attr(element, "AXTitle") }
    var desc: String { attr(element, "AXDescription") }
    var value: String { attr(element, "AXValue") }
    var help: String { attr(element, "AXHelp") }
    var dom: String { attr(element, "AXDOMIdentifier") }
}

/// Every element of the app's windows, depth first, the menu bar left out.
func nodes(_ pid: pid_t, _ o: Options) -> [Node] {
    let app = AXUIElementCreateApplication(pid)
    var out: [Node] = []
    func walk(_ e: AXUIElement, _ depth: Int, _ window: String, _ sheet: Bool, _ web: Bool, _ inside: Bool) {
        if depth > 60 { return }
        let role = attr(e, "AXRole")
        if role == "AXMenuBar" { return }
        let w = role == "AXWindow" ? attr(e, "AXTitle") : window
        if role == "AXWindow", let want = o.window, w != want { return }
        let s = sheet || role == "AXSheet"
        let wb = web || role == "AXWebArea"
        var node = Node(element: e, depth: depth, window: w, inSheet: s, inWeb: wb, inside: inside)
        let enters = !inside && o.within.map { matches(node, role: "*", $0) } == true
        if enters { node = Node(element: e, depth: depth, window: w, inSheet: s, inWeb: wb, inside: true) }
        out.append(node)
        for k in children(e) { walk(k, depth + 1, w, s, wb, node.inside) }
    }
    walk(app, 0, "", false, false, false)
    return out.filter { (!o.sheet || $0.inSheet) && (!o.web || $0.inWeb) && (o.within == nil || $0.inside) }
}

func matches(_ n: Node, role: String, _ m: String) -> Bool {
    if role != "*" && n.role != role { return false }
    if m == "*" { return true }
    if m.hasPrefix("#") { return n.dom == String(m.dropFirst()) }
    if m.hasPrefix("v=") { return n.value == String(m.dropFirst(2)) }
    if m.hasPrefix("v~") { return n.value.localizedCaseInsensitiveContains(String(m.dropFirst(2))) }
    let names = [n.title, n.desc]
    if m.hasPrefix("=") { let t = String(m.dropFirst()); return names.contains(t) }
    if m.hasPrefix("^") { let t = String(m.dropFirst()); return names.contains { $0.hasPrefix(t) } }
    let t = m.hasPrefix("~") ? String(m.dropFirst()) : m
    return (names + [n.help]).contains { $0.localizedCaseInsensitiveContains(t) }
}

func line(_ n: Node) -> String {
    let value = n.value.replacingOccurrences(of: "\n", with: "⏎")
    var text = "\(n.role) · \(n.title) · \(n.desc) · \(String(value.prefix(300)))"
    if !n.help.isEmpty { text += " ?\(n.help.replacingOccurrences(of: "\n", with: "⏎"))" }
    if !n.dom.isEmpty { text += " #\(n.dom)" }
    return "[\(n.window)]\(n.inSheet ? "[sheet]" : "") " + String(repeating: " ", count: min(n.depth, 14)) + text
}

func pidArg(_ o: Options, _ i: Int = 0) -> pid_t {
    guard o.positional.count > i, let p = pid_t(o.positional[i]) else { fail(2, "missing pid") }
    return p
}

func target(_ o: Options) -> Node {
    guard o.positional.count >= 3 else { fail(2, "usage: <cmd> <pid> <role> <match>") }
    let found = nodes(pidArg(o), o).filter { matches($0, role: o.positional[1], o.positional[2]) }
    guard found.count >= o.nth else { fail(3, "not found: \(o.positional[1]) \(o.positional[2])") }
    return found[o.nth - 1]
}

func check(_ r: AXError, _ what: String, _ n: Node) {
    if r != .success { fail(4, "\(what) failed (\(r.rawValue)): \(line(n))") }
    print("\(what): \(line(n))")
}

func flags(_ text: String) -> CGEventFlags {
    var f = CGEventFlags()
    for m in text.split(separator: ",") {
        switch m {
        case "cmd": f.insert(.maskCommand)
        case "shift": f.insert(.maskShift)
        case "ctrl": f.insert(.maskControl)
        case "opt": f.insert(.maskAlternate)
        default: fail(2, "unknown modifier \(m)")
        }
    }
    return f
}

/// The app's menus as (bar title, item) pairs, the Apple menu (the first) left out.
func menuBar(_ pid: pid_t) -> [AXUIElement] {
    let app = AXUIElementCreateApplication(pid)
    var bar: CFTypeRef?
    guard AXUIElementCopyAttributeValue(app, kAXMenuBarAttribute as CFString, &bar) == .success, let bar else { return [] }
    return Array(children(bar as! AXUIElement).dropFirst())
}

func menuItems(_ barItem: AXUIElement) -> [AXUIElement] {
    children(barItem).flatMap { children($0) }.filter { attr($0, "AXRole") == "AXMenuItem" }
}

/// Key and text events to a pid come from a private event source: they never count as the
/// person's input in the HID system state that `idle` reads (--foreground's guard).
let privateSource = CGEventSource(stateID: .privateState)

/// The general pasteboard, or a private one named by LIVE_PASTEBOARD (tests/test_live_suite.py).
let board = ProcessInfo.processInfo.environment["LIVE_PASTEBOARD"].map { NSPasteboard(name: NSPasteboard.Name($0)) } ?? .general

guard let command = args.first else {
    fail(2, "usage: live <windows|tree|find|press|focus|raise|set|value|texts|menu|menuitems|key|type|cgwindows|frontmost|idle|activate|hidkey|pasteboard-save|pasteboard-restore|pasteboard-file|pasteboard-text> …")
}
let o = parse(Array(args.dropFirst()))

switch command {
case "trusted":
    print(AXIsProcessTrusted() ? "yes" : "no")

case "windows":
    for n in nodes(pidArg(o), o) where n.role == "AXWindow" {
        print("\(n.title)\tmain=\(attr(n.element, "AXMain"))\tfocused=\(attr(n.element, "AXFocused"))\tminimized=\(attr(n.element, "AXMinimized"))")
    }

case "tree":
    for n in nodes(pidArg(o), o) where n.depth > 0 { print(line(n)) }

case "find":
    let all = nodes(pidArg(o), o).filter { matches($0, role: o.positional[1], o.positional.count > 2 ? o.positional[2] : "*") }
    if all.isEmpty { fail(3, "not found") }
    for n in all {
        if o.json {
            let row = ["window": n.window, "role": n.role, "title": n.title, "desc": n.desc, "value": n.value,
                       "help": n.help, "dom": n.dom, "sheet": n.inSheet ? "1" : "0", "web": n.inWeb ? "1" : "0"]
            print(String(data: try! JSONSerialization.data(withJSONObject: row, options: [.sortedKeys]), encoding: .utf8)!)
        } else {
            print(line(n))
        }
    }

case "press":
    let n = target(o)
    check(AXUIElementPerformAction(n.element, kAXPressAction as CFString), "press", n)

case "showmenu":
    let n = target(o)
    check(AXUIElementPerformAction(n.element, "AXShowMenu" as CFString), "showmenu", n)

case "focus":
    let n = target(o)
    check(AXUIElementSetAttributeValue(n.element, "AXFocused" as CFString, kCFBooleanTrue), "focus", n)

case "raise":
    // raise <pid> <window title>: the window becomes the app's main and key window, without
    // activating the app, so keys posted to the pid reach it (not Impostazioni's search field).
    guard o.positional.count >= 2 else { fail(2, "usage: raise <pid> <window title>") }
    var opt = o
    opt.window = o.positional[1]
    guard let w = nodes(pidArg(o), opt).first(where: { $0.role == "AXWindow" }) else { fail(3, "no window \(o.positional[1])") }
    _ = AXUIElementSetAttributeValue(w.element, "AXMain" as CFString, kCFBooleanTrue)
    check(AXUIElementPerformAction(w.element, "AXRaise" as CFString), "raise", w)

case "set":
    guard o.positional.count >= 4 else { fail(2, "usage: set <pid> <role> <match> <value>") }
    let n = target(o)
    check(AXUIElementSetAttributeValue(n.element, kAXValueAttribute as CFString, o.positional[3] as CFString), "set", n)

case "value":
    print(target(o).value)

case "texts":
    // Every static text (and text area value) in order, one per line: what a person reads.
    for n in nodes(pidArg(o), o) where n.role == "AXStaticText" || n.role == "AXTextArea" {
        if !n.value.isEmpty { print(n.value.replacingOccurrences(of: "\n", with: " ")) }
    }

case "menu":
    // menu <pid> <bar title> <item title> [<sub item title>]: exact titles; never the Apple menu.
    guard o.positional.count >= 3 else { fail(2, "usage: menu <pid> <bar> <item> [sub]") }
    let path = Array(o.positional.dropFirst())
    guard let bar = menuBar(pidArg(o)).first(where: { attr($0, "AXTitle") == path[0] }) else { fail(3, "no menu \(path[0])") }
    var items = menuItems(bar)
    var chosen: AXUIElement?
    for (i, title) in path.dropFirst().enumerated() {
        guard let item = items.first(where: { attr($0, "AXTitle") == title }) else { fail(3, "no menu item \(title)") }
        chosen = item
        if i < path.count - 2 { items = menuItems(item) }
    }
    if attr(chosen!, "AXEnabled") == "0" { fail(4, "menu item disabled: \(path.last!)") }
    let r = AXUIElementPerformAction(chosen!, kAXPressAction as CFString)
    if r != .success { fail(4, "menu press failed (\(r.rawValue)): \(path.joined(separator: " › "))") }
    print("menu: \(path.joined(separator: " › "))")

case "menuitems":
    guard o.positional.count >= 2 else { fail(2, "usage: menuitems <pid> <bar>") }
    let bars = menuBar(pidArg(o))
    if o.positional[1] == "*" { bars.forEach { print(attr($0, "AXTitle")) }; exit(0) }
    guard let bar = bars.first(where: { attr($0, "AXTitle") == o.positional[1] }) else { fail(3, "no menu \(o.positional[1])") }
    for item in menuItems(bar) where !attr(item, "AXTitle").isEmpty {
        print("\(attr(item, "AXTitle"))\tenabled=\(attr(item, "AXEnabled"))")
    }

case "key":
    // key <pid> <keycode> [cmd,shift,ctrl,opt]: one press posted to that app only.
    guard o.positional.count >= 2, let code = CGKeyCode(o.positional[1]) else { fail(2, "usage: key <pid> <keycode> [mods]") }
    let f = flags(o.positional.count > 2 ? o.positional[2] : "")
    for down in [true, false] {
        let e = CGEvent(keyboardEventSource: privateSource, virtualKey: code, keyDown: down)!
        e.flags = f
        e.postToPid(pidArg(o))
        usleep(40_000)
    }

case "type":
    // type <pid> <text>: Unicode key events to that app only (no pasteboard, so no encoding trap).
    guard o.positional.count >= 2 else { fail(2, "usage: type <pid> <text>") }
    for unit in o.positional[1].utf16 {
        for down in [true, false] {
            let e = CGEvent(keyboardEventSource: privateSource, virtualKey: 0, keyDown: down)!
            var c = unit
            e.keyboardSetUnicodeString(stringLength: 1, unicodeString: &c)
            e.postToPid(pidArg(o))
        }
        usleep(8_000)
    }

case "cgwindows":
    // cgwindows <pid>: window ids for `screencapture -l`, with name, size and on-screen state.
    let pid = Int(pidArg(o))
    let list = CGWindowListCopyWindowInfo([.optionAll], kCGNullWindowID) as? [[String: Any]] ?? []
    for w in list where (w[kCGWindowOwnerPID as String] as? Int) == pid && (w[kCGWindowLayer as String] as? Int) == 0 {
        let b = w[kCGWindowBounds as String] as? [String: Any] ?? [:]
        print("\(w[kCGWindowNumber as String]!)\t\(w[kCGWindowName as String] ?? "")\t\(b["Width"] ?? "")x\(b["Height"] ?? "")\tonscreen=\(w[kCGWindowIsOnscreen as String] as? Bool ?? false)")
    }

case "hidkey":
    // hidkey <keycode> [mods]: a key press on the HID stream, the only way to reach a global hot
    // key (Quick Entry). The runner allows it only with --hid-hotkey.
    guard o.positional.count >= 1, let code = CGKeyCode(o.positional[0]) else { fail(2, "usage: hidkey <keycode> [mods]") }
    let f = flags(o.positional.count > 1 ? o.positional[1] : "")
    for down in [true, false] {
        let e = CGEvent(keyboardEventSource: CGEventSource(stateID: .hidSystemState), virtualKey: code, keyDown: down)!
        e.flags = f
        e.post(tap: .cghidEventTap)
        usleep(50_000)
    }

case "pasteboard-save":
    // pasteboard-save <file>: every item and type of the general pasteboard, to put back later.
    guard o.positional.count >= 1 else { fail(2, "usage: pasteboard-save <file>") }
    let items = (board.pasteboardItems ?? []).map { item in
        Dictionary(uniqueKeysWithValues: item.types.compactMap { t in item.data(forType: t).map { (t.rawValue, $0) } })
    }
    let data = try! PropertyListSerialization.data(fromPropertyList: items, format: .binary, options: 0)
    try! data.write(to: URL(fileURLWithPath: o.positional[0]))
    print("saved \(items.count) items, change \(board.changeCount)")

case "pasteboard-restore":
    // pasteboard-restore <file> <change>: puts the saved items back, but only while the pasteboard
    // still holds what this tool wrote (change count <change>): a copy the person made since wins.
    guard o.positional.count >= 2, let expected = Int(o.positional[1]),
          let data = FileManager.default.contents(atPath: o.positional[0]),
          let items = try? PropertyListSerialization.propertyList(from: data, format: nil) as? [[String: Data]] else {
        fail(2, "usage: pasteboard-restore <file> <change count>")
    }
    if board.changeCount != expected {
        print("kept: the pasteboard changed since (\(board.changeCount) ≠ \(expected))")
        exit(0)
    }
    board.clearContents()
    let restored = items.map { types -> NSPasteboardItem in
        let item = NSPasteboardItem()
        for (t, d) in types { item.setData(d, forType: NSPasteboard.PasteboardType(t)) }
        return item
    }
    if !restored.isEmpty { board.writeObjects(restored) }
    print("restored \(restored.count) items")

case "pasteboard-file", "pasteboard-text":
    // pasteboard-file <path> / pasteboard-text <text>: what ⌘V will paste; prints the change count.
    guard o.positional.count >= 1 else { fail(2, "usage: \(command) <path|text>") }
    board.clearContents()
    if command == "pasteboard-file" {
        board.writeObjects([URL(fileURLWithPath: o.positional[0]) as NSURL])
    } else {
        board.setString(o.positional[0], forType: .string)
    }
    print(board.changeCount)

case "idle":
    // idle: seconds since the last real keyboard, mouse or trackpad event (HID); events posted to a
    // pid do not count, so the suite's own driving never looks like a person.
    print(CGEventSource.secondsSinceLastEventType(.hidSystemState, eventType: CGEventType(rawValue: ~0)!))

case "activate":
    // activate <pid>: Earendel in front with its windows (only in --foreground runs, nobody at the Mac).
    guard let app = NSRunningApplication(processIdentifier: pidArg(o)) else { fail(3, "no app") }
    print(app.activate(options: [.activateAllWindows]) ? "activated" : "not activated")

case "frontmost":
    // frontmost: the pid of the app in front (the open panel shows only when Earendel is).
    print(NSWorkspace.shared.frontmostApplication?.processIdentifier ?? -1)

default:
    fail(2, "unknown command \(command)")
}
