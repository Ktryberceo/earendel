import AppKit
import ApplicationServices
import CoreGraphics
import Foundation

// live: drives a running Earendel.app in the background, for tests/live. It never moves the
// pointer and never posts to the HID stream except `hidkey` and `click`, which the runner uses only
// with --hid-hotkey (Quick Entry) or --foreground (nobody at the Mac, Earendel in front). Keys and text go to one pid
// (CGEvent.postToPid, from a private event source); everything else is accessibility (AXPress,
// AXValue, AXFocused, AXRaise). The menu bar is searched only by `menu`/`menuitems`, and never its
// first menu (Apple: Log Out, Restart, Shut Down live there).
//
// `live serve` keeps one process for a whole run: commands arrive as JSON arrays on stdin, one a
// line, and each answer is one JSON line {"code", "out", "ms"}. It caches the web area and every
// --within root and action target it found, re-checking each cached element before use, so a
// lookup does not walk the whole tree again (live run 2026-11-03: a full walk of a web view after a
// day of chats took 4–11 s). `reset` empties the cache.
//
// Lookups are narrow on purpose: windows come from AXWindows, native lookups never descend into the
// web area, --web lookups start from it, --within lookups search only below their root, and actions
// stop at the first match. One IPC per element (AXUIElementCopyMultipleAttributeValues), 3 s
// messaging timeout.
//
// Element match (title or description unless said otherwise):
//   "=text" exact · "^text" prefix · "~text" or "text" contains · "#id" DOM id ·
//   "v=text" value exact · "v~text" value contains · "*" anything.
// Options: --window <exact title> (default: every window), --sheet (inside a sheet only),
//   --web (inside the web area only), --within <match> (inside the first element of any role
//   that matches; a "#id" root is looked up in the web area), --nth <n> (the n-th match, from 1),
//   --json (find: one JSON object a line), --limit <n> (find: stop after n matches),
//   --depth <n> (deepest level searched, default 40).
// Exit codes: 0 done, 2 usage, 3 not found, 4 the accessibility call failed.

struct Failure: Error {
    let code: Int32
    let message: String
}

struct Options {
    var positional: [String] = []
    var window: String?
    var sheet = false
    var web = false
    var within: String?
    var nth = 1
    var json = false
    var depth = 40
    var limit = Int.max
}

func parse(_ raw: [String]) -> Options {
    var o = Options()
    var i = 0
    while i < raw.count {
        let next = { () -> String? in i += 1; return i < raw.count ? raw[i] : nil }
        switch raw[i] {
        case "--window": o.window = next()
        case "--sheet": o.sheet = true
        case "--web": o.web = true
        case "--within": o.within = next()
        case "--nth": o.nth = next().flatMap(Int.init) ?? 1
        case "--json": o.json = true
        case "--depth": o.depth = next().flatMap(Int.init) ?? 40
        case "--limit": o.limit = next().flatMap(Int.init) ?? Int.max
        default: o.positional.append(raw[i])
        }
        i += 1
    }
    return o
}

// MARK: - elements

let attributeNames = ["AXRole", "AXTitle", "AXDescription", "AXValue", "AXHelp", "AXDOMIdentifier", "AXChildren"] as CFArray

func text(_ v: Any?) -> String {
    if let s = v as? String { return s }
    if let n = v as? NSNumber { return n.stringValue }
    return ""
}

struct Node {
    let element: AXUIElement
    let depth: Int
    let window: String
    let inSheet: Bool
    let inWeb: Bool
    let role, title, desc, value, help, dom: String
    let children: [AXUIElement]

    /// One IPC for every attribute the walk needs.
    init?(_ e: AXUIElement, depth: Int, window: String, sheet: Bool, web: Bool) {
        var values: CFArray?
        guard AXUIElementCopyMultipleAttributeValues(e, attributeNames, [], &values) == .success,
              let list = values as? [Any], list.count == 7 else { return nil }
        role = text(list[0]); title = text(list[1]); desc = text(list[2]); value = text(list[3])
        help = text(list[4]); dom = text(list[5])
        children = (list[6] as? [AXUIElement]) ?? []
        element = e
        self.depth = depth
        self.window = role == "AXWindow" ? title : window
        inSheet = sheet || role == "AXSheet"
        inWeb = web || role == "AXWebArea"
    }
}

func attr(_ e: AXUIElement, _ name: String) -> String {
    var v: CFTypeRef?
    guard AXUIElementCopyAttributeValue(e, name as CFString, &v) == .success, let v else { return "" }
    return text(v)
}

func elements(_ e: AXUIElement, _ name: String) -> [AXUIElement] {
    var v: CFTypeRef?
    guard AXUIElementCopyAttributeValue(e, name as CFString, &v) == .success else { return [] }
    return (v as? [AXUIElement]) ?? []
}

func matches(_ n: Node, role: String, _ m: String) -> Bool {
    if role != "*" && n.role != role { return false }
    if m == "*" { return true }
    if m.hasPrefix("#") { return n.dom == String(m.dropFirst()) }
    if m.hasPrefix("v=") { return n.value == String(m.dropFirst(2)) }
    if m.hasPrefix("v~") { return n.value.localizedCaseInsensitiveContains(String(m.dropFirst(2))) }
    let labels = [n.title, n.desc]
    if m.hasPrefix("=") { return labels.contains(String(m.dropFirst())) }
    if m.hasPrefix("^") { let t = String(m.dropFirst()); return labels.contains { $0.hasPrefix(t) } }
    let t = m.hasPrefix("~") ? String(m.dropFirst()) : m
    return (labels + [n.help]).contains { $0.localizedCaseInsensitiveContains(t) }
}

func line(_ n: Node) -> String {
    let value = n.value.replacingOccurrences(of: "\n", with: "⏎")
    var s = "\(n.role) · \(n.title) · \(n.desc) · \(String(value.prefix(300)))"
    if !n.help.isEmpty { s += " ?\(n.help.replacingOccurrences(of: "\n", with: "⏎"))" }
    if !n.dom.isEmpty { s += " #\(n.dom)" }
    return "[\(n.window)]\(n.inSheet ? "[sheet]" : "") " + String(repeating: " ", count: min(n.depth, 14)) + s
}

/// The element's frame in screen points (top-left origin), nil when it has none.
/// Accessibility frames and CGEvent share one space: global points, origin at the top left of the
/// main display, y negative on a display above it (AppKit's NSScreen frames are the flipped,
/// bottom-left one and are not used here). A point on no display is refused.
func onDisplay(_ x: Double, _ y: Double, _ what: String) throws -> CGPoint {
    let at = CGPoint(x: x, y: y)
    var displays = [CGDirectDisplayID](repeating: 0, count: 8), count: UInt32 = 0
    guard CGGetDisplaysWithPoint(at, 8, &displays, &count) == .success, count > 0 else {
        throw Failure(code: 4, message: "\(what): \(Int(x)) \(Int(y)) is on no display")
    }
    return at
}

/// One pointer event on the HID stream; `clicks` is the click count (2 for the second click of a double click).
func pointer(_ type: CGEventType, _ at: CGPoint, _ button: CGMouseButton, _ f: CGEventFlags, clicks: Int64 = 0) {
    let e = CGEvent(mouseEventSource: CGEventSource(stateID: .hidSystemState), mouseType: type, mouseCursorPosition: at, mouseButton: button)!
    if clicks > 0 { e.setIntegerValueField(.mouseEventClickState, value: clicks) }
    if button == .center { e.setIntegerValueField(.mouseEventButtonNumber, value: 2) }
    if !f.isEmpty { e.flags = f }
    e.post(tap: .cghidEventTap)
}

func frame(_ e: AXUIElement) -> CGRect? {
    var p: CFTypeRef?, z: CFTypeRef?
    var origin = CGPoint.zero, size = CGSize.zero
    guard AXUIElementCopyAttributeValue(e, "AXPosition" as CFString, &p) == .success,
          AXUIElementCopyAttributeValue(e, "AXSize" as CFString, &z) == .success,
          AXValueGetValue(p as! AXValue, .cgPoint, &origin), AXValueGetValue(z as! AXValue, .cgSize, &size),
          size.width > 0, size.height > 0 else { return nil }
    return CGRect(origin: origin, size: size)
}

func json(_ n: Node) -> String {
    let row = ["window": n.window, "role": n.role, "title": n.title, "desc": n.desc, "value": n.value,
               "help": n.help, "dom": n.dom, "sheet": n.inSheet ? "1" : "0", "web": n.inWeb ? "1" : "0"]
    return String(data: try! JSONSerialization.data(withJSONObject: row, options: [.sortedKeys]), encoding: .utf8)!
}

// MARK: - lookups (serve mode keeps the cache between commands)

var cache: [String: AXUIElement] = [:]

/// A cached element still answers (it was not destroyed) and, when a match is given, still matches.
func usable(_ e: AXUIElement, role: String? = nil, match: String? = nil, window: String = "") -> Node? {
    guard let n = Node(e, depth: 0, window: window, sheet: false, web: false) else { return nil }
    if let role, let match, !matches(n, role: role, match) { return nil }
    return n
}

func app(_ pid: pid_t) -> AXUIElement {
    let a = AXUIElementCreateApplication(pid)
    AXUIElementSetMessagingTimeout(a, 3)
    return a
}

/// The app's windows straight from AXWindows (no walk), filtered by exact title.
func windows(_ pid: pid_t, _ title: String? = nil) -> [AXUIElement] {
    elements(app(pid), "AXWindows").filter { title == nil || attr($0, "AXTitle") == title }
}

/// A walk below `root`: into a web area only when `enterWeb`, never deeper than `maxDepth`,
/// stopping once `limit` nodes passed `keep`.
func walk(_ root: AXUIElement, window: String, web: Bool, enterWeb: Bool, depth maxDepth: Int,
          limit: Int = .max, keep: (Node) -> Bool) -> [Node] {
    var out: [Node] = []
    func go(_ e: AXUIElement, _ depth: Int, _ w: String, _ s: Bool, _ wb: Bool) {
        if out.count >= limit || depth > maxDepth { return }
        guard let n = Node(e, depth: depth, window: w, sheet: s, web: wb) else { return }
        if n.role == "AXMenuBar" { return }
        if keep(n) { out.append(n) }
        if n.role == "AXWebArea" && !enterWeb && !wb { return }
        for k in n.children { go(k, depth + 1, n.window, n.inSheet, n.inWeb) }
    }
    go(root, 0, window, false, web)
    return out
}

/// The web area of a window, found once (a shallow native walk) and cached.
func webArea(_ pid: pid_t, _ window: AXUIElement, _ title: String) -> AXUIElement? {
    let key = "\(pid)|web|\(title)"
    if let e = cache[key], usable(e) != nil { return e }
    guard let found = walk(window, window: title, web: false, enterWeb: false, depth: 12, limit: 1,
                           keep: { $0.role == "AXWebArea" }).first else { return nil }
    cache[key] = found.element
    return found.element
}

/// The roots a lookup searches: windows, or their web areas, or the --within element.
func roots(_ pid: pid_t, _ o: Options) throws -> [(AXUIElement, String, Bool)] {
    let wins = windows(pid, o.window).map { ($0, attr($0, "AXTitle")) }
    if wins.isEmpty { throw Failure(code: 3, message: "no window \(o.window ?? "")") }
    var out: [(AXUIElement, String, Bool)] = []
    for (w, title) in wins {
        if o.web || (o.within?.hasPrefix("#") ?? false) {
            if let area = webArea(pid, w, title) { out.append((area, title, true)) }
        } else {
            out.append((w, title, false))
        }
    }
    guard let within = o.within else { return out }
    let key = "\(pid)|within|\(o.window ?? "")|\(o.web)|\(within)"
    if let e = cache[key], usable(e, role: "*", match: within) != nil, let first = out.first {
        return [(e, first.1, first.2)]
    }
    for (root, title, web) in out {
        if let n = walk(root, window: title, web: web, enterWeb: web, depth: o.depth, limit: 1,
                        keep: { matches($0, role: "*", within) }).first {
            cache[key] = n.element
            return [(n.element, title, web)]
        }
    }
    throw Failure(code: 3, message: "not found: within \(within)")
}

func search(_ pid: pid_t, _ o: Options, role: String, match: String, limit: Int = .max) throws -> [Node] {
    var found: [Node] = []
    for (root, title, web) in try roots(pid, o) {
        found += walk(root, window: title, web: web, enterWeb: web, depth: o.depth, limit: limit - found.count,
                      keep: { (!o.sheet || $0.inSheet) && matches($0, role: role, match) })
        if found.count >= limit { break }
    }
    return found
}

/// The element an action applies to: the cached one while it still matches, else the n-th match.
func target(_ pid: pid_t, _ o: Options) throws -> Node {
    guard o.positional.count >= 3 else { throw Failure(code: 2, message: "usage: <cmd> <pid> <role> <match>") }
    let role = o.positional[1], match = o.positional[2]
    let key = "\(pid)|target|\(o.window ?? "")|\(o.web)|\(o.sheet)|\(o.within ?? "")|\(o.nth)|\(role)|\(match)"
    if let e = cache[key], let n = usable(e, role: role, match: match, window: o.window ?? "") { return n }
    let found = try search(pid, o, role: role, match: match, limit: o.nth)
    guard found.count >= o.nth else { throw Failure(code: 3, message: "not found: \(role) \(match)") }
    cache[key] = found[o.nth - 1].element
    return found[o.nth - 1]
}

func check(_ r: AXError, _ what: String, _ n: Node) throws -> String {
    if r != .success { throw Failure(code: 4, message: "\(what) failed (\(r.rawValue)): \(line(n))") }
    return "\(what): \(line(n))"
}

func flags(_ text: String) throws -> CGEventFlags {
    var f = CGEventFlags()
    for m in text.split(separator: ",") {
        switch m {
        case "cmd": f.insert(.maskCommand)
        case "shift": f.insert(.maskShift)
        case "ctrl": f.insert(.maskControl)
        case "opt", "alt": f.insert(.maskAlternate)
        default: throw Failure(code: 2, message: "unknown modifier \(m)")
        }
    }
    return f
}

/// The app's menus, the Apple menu (the first) left out.
func menuBar(_ pid: pid_t) -> [AXUIElement] {
    var bar: CFTypeRef?
    guard AXUIElementCopyAttributeValue(app(pid), kAXMenuBarAttribute as CFString, &bar) == .success, let bar else { return [] }
    return Array(elements(bar as! AXUIElement, "AXChildren").dropFirst())
}

/// The menus the app shows now outside its menu bar: the application's AXMenu children, else one
/// under a window, else the menu holding the system-wide focus (a menu being tracked has it).
func openMenus(_ p: pid_t) -> [AXUIElement] {
    let a = app(p)
    var found = elements(a, "AXChildren").filter { attr($0, "AXRole") == "AXMenu" }
    if found.isEmpty {
        for w in elements(a, "AXWindows") { found += elements(w, "AXChildren").filter { attr($0, "AXRole") == "AXMenu" } }
    }
    if found.isEmpty {
        var raw: CFTypeRef?
        var e: AXUIElement?
        if AXUIElementCopyAttributeValue(AXUIElementCreateSystemWide(), "AXFocusedUIElement" as CFString, &raw) == .success,
           let raw, CFGetTypeID(raw) == AXUIElementGetTypeID() { e = (raw as! AXUIElement) }
        var hops = 0
        while let current = e, hops < 8 {
            if attr(current, "AXRole") == "AXMenu" && attr(current, "AXRole") != "AXMenuBar" { found.append(current); break }
            var parent: CFTypeRef?
            if AXUIElementCopyAttributeValue(current, "AXParent" as CFString, &parent) == .success, let parent,
               CFGetTypeID(parent) == AXUIElementGetTypeID() { e = (parent as! AXUIElement) } else { e = nil }
            hops += 1
        }
    }
    return found
}

func menuItems(_ barItem: AXUIElement) -> [AXUIElement] {
    elements(barItem, "AXChildren").flatMap { elements($0, "AXChildren") }.filter { attr($0, "AXRole") == "AXMenuItem" }
}

/// Key and text events to a pid come from a private event source: they never count as the
/// person's input in the HID system state that `idle` reads (--foreground's guard).
let privateSource = CGEventSource(stateID: .privateState)

/// The general pasteboard, or a private one named by LIVE_PASTEBOARD (tests/test_live_suite.py).
let board = ProcessInfo.processInfo.environment["LIVE_PASTEBOARD"].map { NSPasteboard(name: NSPasteboard.Name($0)) } ?? .general

// MARK: - commands

func execute(_ args: [String]) throws -> String {
    guard let command = args.first else {
        throw Failure(code: 2, message: "usage: live <serve|reset|trusted|windows|tree|find|press|showmenu|focus|raise|set|value|texts|center|click|menu|menuitems|key|type|cgwindows|frontmost|idle|activate|hidkey|pasteboard-save|pasteboard-restore|pasteboard-file|pasteboard-text> …")
    }
    let o = parse(Array(args.dropFirst()))
    func pid() throws -> pid_t {
        guard let first = o.positional.first, let p = pid_t(first) else { throw Failure(code: 2, message: "missing pid") }
        return p
    }
    var out: [String] = []

    switch command {
    case "trusted":
        out.append(AXIsProcessTrusted() ? "yes" : "no")

    case "reset":
        cache.removeAll()

    case "windows":
        for w in windows(try pid()) {
            out.append("\(attr(w, "AXTitle"))\tmain=\(attr(w, "AXMain"))\tfocused=\(attr(w, "AXFocused"))\tminimized=\(attr(w, "AXMinimized"))")
        }

    case "tree":
        for (root, title, web) in try roots(try pid(), o) {
            out += walk(root, window: title, web: web, enterWeb: web, depth: o.depth,
                        keep: { !o.sheet || $0.inSheet }).map(line)
        }

    case "find":
        let found = try search(try pid(), o, role: o.positional.count > 1 ? o.positional[1] : "*",
                               match: o.positional.count > 2 ? o.positional[2] : "*", limit: o.limit)
        if found.isEmpty { throw Failure(code: 3, message: "not found") }
        out += found.map { o.json ? json($0) : line($0) }

    case "press":
        let n = try target(try pid(), o)
        out.append(try check(AXUIElementPerformAction(n.element, kAXPressAction as CFString), "press", n))

    case "showmenu":
        let n = try target(try pid(), o)
        out.append(try check(AXUIElementPerformAction(n.element, "AXShowMenu" as CFString), "showmenu", n))

    // Inventory parts A and E (tests/live/inventory_parts): pop-up menus, window attributes, unhide.
    case "popupitems", "popup":
        // popupitems <pid> [item…]: the items of the menu the app shows now (a pop-up or right-click
        // menu: the application's AXMenu children), or of the submenu at that path, as
        // "title\tenabled=…\tmark=…". popup <pid> <item> [<sub item>…]: presses that item. Each
        // title is a prefix («Raggruppa» for «Raggruppa  Per data»).
        let path = Array(o.positional.dropFirst())
        if command == "popup" && path.isEmpty { throw Failure(code: 2, message: "usage: popup <pid> <item> [sub]") }
        var items = openMenus(try pid()).flatMap { elements($0, "AXChildren") }.filter { attr($0, "AXRole") == "AXMenuItem" }
        var chosen: AXUIElement?
        for (i, title) in path.enumerated() {
            guard let item = items.first(where: { attr($0, "AXTitle").hasPrefix(title) }) else { throw Failure(code: 3, message: "no open menu item \(title)") }
            chosen = item
            if command == "popupitems" || i < path.count - 1 { items = menuItems(item) }
        }
        if command == "popup", let chosen {
            if attr(chosen, "AXEnabled") == "0" { throw Failure(code: 4, message: "menu item disabled: \(path.last!)") }
            let r = AXUIElementPerformAction(chosen, kAXPressAction as CFString)
            if r != .success { throw Failure(code: 4, message: "popup press failed (\(r.rawValue)): \(path.joined(separator: " › "))") }
            out.append("popup: \(path.joined(separator: " › "))")
        } else {
            out += items.filter { !attr($0, "AXTitle").isEmpty }
                .map { "\(attr($0, "AXTitle"))\tenabled=\(attr($0, "AXEnabled"))\tmark=\(attr($0, "AXMenuItemMarkChar"))" }
        }

    case "menuwindows":
        // menuwindows <pid>: the app's on-screen windows above the normal layer (a pop-up or context
        // menu is one, at layer 101): proof that a menu opened even when accessibility cannot read it.
        let p = Int(try pid())
        let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as? [[String: Any]] ?? []
        for w in list where (w[kCGWindowOwnerPID as String] as? Int) == p && ((w[kCGWindowLayer as String] as? Int) ?? 0) > 0 {
            let b = w[kCGWindowBounds as String] as? [String: Any] ?? [:]
            out.append("layer=\(w[kCGWindowLayer as String]!)\t\(b["X"] ?? "") \(b["Y"] ?? "") \(b["Width"] ?? "") \(b["Height"] ?? "")")
        }

    case "winattr":
        // winattr <pid> <window title> <AXPosition|AXSize|AXMinimized|AXFullScreen> [value]: reads one
        // attribute of a window ("x y", "w h", "0"/"1"), after setting it when a value is given.
        guard o.positional.count >= 3 else { throw Failure(code: 2, message: "usage: winattr <pid> <window> <attribute> [value]") }
        guard let w = windows(try pid(), o.positional[1]).first else { throw Failure(code: 3, message: "no window \(o.positional[1])") }
        let name = o.positional[2]
        if o.positional.count >= 4 {
            let given = o.positional[3]
            let n = given.split(separator: " ").compactMap { Double($0) }
            var value: CFTypeRef = (given == "1" ? kCFBooleanTrue : kCFBooleanFalse) as CFTypeRef
            if name == "AXPosition" || name == "AXSize" {
                guard n.count == 2 else { throw Failure(code: 2, message: "\(name) takes two numbers") }
                var p = CGPoint(x: n[0], y: n[1]), s = CGSize(width: n[0], height: n[1])
                value = (name == "AXPosition" ? AXValueCreate(.cgPoint, &p) : AXValueCreate(.cgSize, &s))!
            }
            let r = AXUIElementSetAttributeValue(w, name as CFString, value)
            if r != .success { throw Failure(code: 4, message: "set \(name) failed (\(r.rawValue))") }
        }
        var raw: CFTypeRef?
        AXUIElementCopyAttributeValue(w, name as CFString, &raw)
        if let raw, CFGetTypeID(raw) == AXValueGetTypeID() {
            var p = CGPoint.zero, s = CGSize.zero
            if AXValueGetValue(raw as! AXValue, .cgPoint, &p) { out.append("\(Int(p.x)) \(Int(p.y))") }
            else if AXValueGetValue(raw as! AXValue, .cgSize, &s) { out.append("\(Int(s.width)) \(Int(s.height))") }
        } else {
            out.append(text(raw))
        }

    case "winbutton":
        // winbutton <pid> <window title> <close|minimize|zoom|fullscreen> [press]: a window's traffic
        // light through its own attribute (AXCloseButton…): they have no title or description, only a
        // role description, so a match by name cannot find them (live run 2026-11-03, A-035…A-037).
        guard o.positional.count >= 3 else { throw Failure(code: 2, message: "usage: winbutton <pid> <window> <kind> [press]") }
        guard let w = windows(try pid(), o.positional[1]).first else { throw Failure(code: 3, message: "no window \(o.positional[1])") }
        let names = ["close": "AXCloseButton", "minimize": "AXMinimizeButton", "zoom": "AXZoomButton", "fullscreen": "AXFullScreenButton"]
        guard let name = names[o.positional[2]] else { throw Failure(code: 2, message: "kind: close, minimize, zoom or fullscreen") }
        var raw: CFTypeRef?
        guard AXUIElementCopyAttributeValue(w, name as CFString, &raw) == .success, let raw,
              CFGetTypeID(raw) == AXUIElementGetTypeID() else { throw Failure(code: 3, message: "no \(name) on \(o.positional[1])") }
        let button = raw as! AXUIElement
        if o.positional.count >= 4 {
            let r = AXUIElementPerformAction(button, kAXPressAction as CFString)
            if r != .success { throw Failure(code: 4, message: "press \(name) failed (\(r.rawValue))") }
        }
        out.append("\(name)\tenabled=\(attr(button, "AXEnabled"))")

    case "unhide":
        // unhide <pid> [check]: the app's windows back after «Nascondi Earendel», without activating
        // it; with "check" only says whether the app is hidden ("hidden=1").
        guard let running = NSRunningApplication(processIdentifier: try pid()) else { throw Failure(code: 3, message: "no app") }
        if o.positional.count < 2 { _ = running.unhide() }
        out.append("hidden=\(running.isHidden ? 1 : 0)")

    case "focus":
        let n = try target(try pid(), o)
        out.append(try check(AXUIElementSetAttributeValue(n.element, "AXFocused" as CFString, kCFBooleanTrue), "focus", n))

    case "focused":
        // focused <pid> <role> <match>: "yes" when the element has the keyboard focus (AXFocused).
        let n = try target(try pid(), o)
        out.append(attr(n.element, "AXFocused") == "1" || attr(n.element, "AXFocused") == "true" ? "yes" : "no")

    case "raise":
        // raise <pid> <window title>: the app's main and key window, without activating the app,
        // so keys posted to the pid reach it (not Impostazioni's search field).
        guard o.positional.count >= 2 else { throw Failure(code: 2, message: "usage: raise <pid> <window title>") }
        guard let w = windows(try pid(), o.positional[1]).first, let n = usable(w) else {
            throw Failure(code: 3, message: "no window \(o.positional[1])")
        }
        _ = AXUIElementSetAttributeValue(w, "AXMain" as CFString, kCFBooleanTrue)
        out.append(try check(AXUIElementPerformAction(w, "AXRaise" as CFString), "raise", n))

    case "set":
        guard o.positional.count >= 4 else { throw Failure(code: 2, message: "usage: set <pid> <role> <match> <value>") }
        let n = try target(try pid(), o)
        out.append(try check(AXUIElementSetAttributeValue(n.element, kAXValueAttribute as CFString, o.positional[3] as CFString), "set", n))

    case "value":
        out.append(try target(try pid(), o).value)

    case "center":
        // center <pid> <role> <match>: the element's middle in screen points, for `click`.
        let n = try target(try pid(), o)
        guard let f = frame(n.element) else { throw Failure(code: 4, message: "no frame: \(line(n))") }
        out.append("\(Int(f.midX)) \(Int(f.midY))")

    case "frames":
        // Like `tree`, each line led by the element's frame in screen points (x y w h): for checking
        // where a click would land.
        for (root, title, web) in try roots(try pid(), o) {
            out += walk(root, window: title, web: web, enterWeb: web, depth: o.depth,
                        keep: { !o.sheet || $0.inSheet }).map { n in
                let f = frame(n.element).map { "\(Int($0.minX)) \(Int($0.minY)) \(Int($0.width)) \(Int($0.height))" } ?? "-"
                return "\(f)  \(line(n))"
            }
        }

    case "texts":
        // Every static text (and text area value) in order, one per line: what a person reads.
        for (root, title, web) in try roots(try pid(), o) {
            out += walk(root, window: title, web: web, enterWeb: web, depth: o.depth,
                        keep: { (!o.sheet || $0.inSheet) && ($0.role == "AXStaticText" || $0.role == "AXTextArea") && !$0.value.isEmpty })
                .map { $0.value.replacingOccurrences(of: "\n", with: " ") }
        }

    case "menu":
        // menu <pid> <bar title> <item title> [<sub item title>]: exact titles; never the Apple menu.
        guard o.positional.count >= 3 else { throw Failure(code: 2, message: "usage: menu <pid> <bar> <item> [sub]") }
        let path = Array(o.positional.dropFirst())
        guard let bar = menuBar(try pid()).first(where: { attr($0, "AXTitle") == path[0] }) else { throw Failure(code: 3, message: "no menu \(path[0])") }
        var items = menuItems(bar)
        var chosen: AXUIElement?
        for (i, title) in path.dropFirst().enumerated() {
            guard let item = items.first(where: { attr($0, "AXTitle") == title }) else { throw Failure(code: 3, message: "no menu item \(title)") }
            chosen = item
            if i < path.count - 2 { items = menuItems(item) }
        }
        if attr(chosen!, "AXEnabled") == "0" { throw Failure(code: 4, message: "menu item disabled: \(path.last!)") }
        let r = AXUIElementPerformAction(chosen!, kAXPressAction as CFString)
        if r != .success { throw Failure(code: 4, message: "menu press failed (\(r.rawValue)): \(path.joined(separator: " › "))") }
        out.append("menu: \(path.joined(separator: " › "))")

    case "menuitems":
        guard o.positional.count >= 2 else { throw Failure(code: 2, message: "usage: menuitems <pid> <bar>") }
        let bars = menuBar(try pid())
        if o.positional[1] == "*" {
            out += bars.map { attr($0, "AXTitle") }
        } else {
            guard let bar = bars.first(where: { attr($0, "AXTitle") == o.positional[1] }) else { throw Failure(code: 3, message: "no menu \(o.positional[1])") }
            for item in menuItems(bar) where !attr(item, "AXTitle").isEmpty {
                out.append("\(attr(item, "AXTitle"))\tenabled=\(attr(item, "AXEnabled"))")
            }
        }

    case "key":
        // key <pid> <keycode> [cmd,shift,ctrl,opt]: one press posted to that app only.
        guard o.positional.count >= 2, let code = CGKeyCode(o.positional[1]) else { throw Failure(code: 2, message: "usage: key <pid> <keycode> [mods]") }
        let f = try flags(o.positional.count > 2 ? o.positional[2] : "")
        let p = try pid()
        for down in [true, false] {
            let e = CGEvent(keyboardEventSource: privateSource, virtualKey: code, keyDown: down)!
            e.flags = f
            e.postToPid(p)
            usleep(40_000)
        }

    case "type":
        // type <pid> <text>: Unicode key events to that app only (no pasteboard, so no encoding trap).
        guard o.positional.count >= 2 else { throw Failure(code: 2, message: "usage: type <pid> <text>") }
        let p = try pid()
        for unit in o.positional[1].utf16 {
            for down in [true, false] {
                let e = CGEvent(keyboardEventSource: privateSource, virtualKey: 0, keyDown: down)!
                var c = unit
                e.keyboardSetUnicodeString(stringLength: 1, unicodeString: &c)
                e.postToPid(p)
            }
            usleep(8_000)
        }

    case "cgwindows":
        // cgwindows <pid>: window ids for `screencapture -l`, with name, size and on-screen state.
        let p = Int(try pid())
        let list = CGWindowListCopyWindowInfo([.optionAll], kCGNullWindowID) as? [[String: Any]] ?? []
        for w in list where (w[kCGWindowOwnerPID as String] as? Int) == p && (w[kCGWindowLayer as String] as? Int) == 0 {
            let b = w[kCGWindowBounds as String] as? [String: Any] ?? [:]
            out.append("\(w[kCGWindowNumber as String]!)\t\(w[kCGWindowName as String] ?? "")\t\(b["Width"] ?? "")x\(b["Height"] ?? "")\tonscreen=\(w[kCGWindowIsOnscreen as String] as? Bool ?? false)")
        }

    case "hidkey":
        // hidkey <keycode> [mods]: a key press on the HID stream, the only way to reach a global hot
        // key (Quick Entry). The runner allows it only with --hid-hotkey.
        guard o.positional.count >= 1, let code = CGKeyCode(o.positional[0]) else { throw Failure(code: 2, message: "usage: hidkey <keycode> [mods]") }
        let f = try flags(o.positional.count > 1 ? o.positional[1] : "")
        for down in [true, false] {
            let e = CGEvent(keyboardEventSource: CGEventSource(stateID: .hidSystemState), virtualKey: code, keyDown: down)!
            e.flags = f
            e.post(tap: .cghidEventTap)
            usleep(50_000)
        }

    case "hidchord":
        // hidchord <keycode> <mods>: like hidkey, but each modifier key is held down first (its own
        // flagsChanged event) and let go after, as a person types the chord. A Carbon hot key
        // (RegisterEventHotKey: Quick Entry) is matched against the modifier keys held, which a
        // lone key event with flags set does not change (inventory B-097…B-104, 2026-11-04).
        guard o.positional.count >= 1, let code = CGKeyCode(o.positional[0]) else { throw Failure(code: 2, message: "usage: hidchord <keycode> [mods]") }
        let names = o.positional.count > 1 ? o.positional[1].split(separator: ",").map(String.init) : []
        let keys: [String: (CGKeyCode, CGEventFlags)] = ["cmd": (55, .maskCommand), "shift": (56, .maskShift),
                                                         "opt": (58, .maskAlternate), "alt": (58, .maskAlternate), "ctrl": (59, .maskControl)]
        let source = CGEventSource(stateID: .hidSystemState)
        var held = CGEventFlags()
        for name in names {
            guard let (key, flag) = keys[name] else { throw Failure(code: 2, message: "unknown modifier \(name)") }
            held.insert(flag)
            let e = CGEvent(keyboardEventSource: source, virtualKey: key, keyDown: true)!
            e.flags = held
            e.post(tap: .cghidEventTap)
            usleep(40_000)
        }
        for down in [true, false] {
            let e = CGEvent(keyboardEventSource: source, virtualKey: code, keyDown: down)!
            e.flags = held
            e.post(tap: .cghidEventTap)
            usleep(50_000)
        }
        for name in names.reversed() {
            let (key, flag) = keys[name]!
            held.remove(flag)
            let e = CGEvent(keyboardEventSource: source, virtualKey: key, keyDown: false)!
            e.flags = held
            e.post(tap: .cghidEventTap)
            usleep(40_000)
        }

    case "click", "dclick", "rclick", "mclick":
        // click <x> <y> [mods] · dclick <x> <y> · rclick <x> <y> · mclick <x> <y>: a real pointer
        // click at screen points (left with modifiers, double, right, middle). Only --foreground runs
        // use them, after the idle check (nobody at the Mac): some controls answer only a real pointer
        // event (Open WebUI's menus, a sidebar row's menu, ⇧-click, a tab's middle click).
        guard o.positional.count >= 2, let x = Double(o.positional[0]), let y = Double(o.positional[1]) else {
            throw Failure(code: 2, message: "usage: \(command) <x> <y>\(command == "click" ? " [mods]" : "")")
        }
        let at = try onDisplay(x, y, command)
        let f = try flags(command == "click" && o.positional.count > 2 ? o.positional[2] : "")
        let (down, up, button): (CGEventType, CGEventType, CGMouseButton) =
            command == "rclick" ? (.rightMouseDown, .rightMouseUp, .right)
            : command == "mclick" ? (.otherMouseDown, .otherMouseUp, .center) : (.leftMouseDown, .leftMouseUp, .left)
        pointer(.mouseMoved, at, .left, f)
        usleep(80_000)
        for click in Int64(1)...(command == "dclick" ? 2 : 1) {
            for type in [down, up] {
                pointer(type, at, button, f, clicks: click)
                usleep(60_000)
            }
        }

    case "drag":
        // drag <x1> <y1> <x2> <y2> [… <xn> <yn>]: left button down at the first point, dragged
        // through the others in order, up at the last. The caller sends the small steps (livekit
        // drag_path), so a view that tracks leftMouseDragged (a divider, the title bar) sees them.
        let n = o.positional.compactMap(Double.init)
        guard n.count >= 4, n.count % 2 == 0, n.count == o.positional.count else {
            throw Failure(code: 2, message: "usage: drag <x1> <y1> <x2> <y2> [<x> <y> …]")
        }
        let points = try stride(from: 0, to: n.count, by: 2).map { try onDisplay(n[$0], n[$0 + 1], "drag") }
        pointer(.mouseMoved, points[0], .left, [])
        usleep(80_000)
        pointer(.leftMouseDown, points[0], .left, [], clicks: 1)
        usleep(120_000)
        for p in points.dropFirst() {
            pointer(.leftMouseDragged, p, .left, [])
            usleep(25_000)
        }
        usleep(100_000)
        pointer(.leftMouseUp, points.last!, .left, [], clicks: 1)

    case "scroll":
        // scroll <x> <y> <lines>: the pointer moved to (x, y), then one scroll-wheel event of `lines`
        // lines (positive: up, toward older text). Only --foreground runs use it (a terminal's
        // scroll-back, a long chat's header line).
        guard o.positional.count >= 3, let x = Double(o.positional[0]), let y = Double(o.positional[1]),
              let lines = Int32(o.positional[2]) else { throw Failure(code: 2, message: "usage: scroll <x> <y> <lines>") }
        let at = try onDisplay(x, y, "scroll")
        pointer(.mouseMoved, at, .left, [])
        usleep(80_000)
        let e = CGEvent(scrollWheelEvent2Source: CGEventSource(stateID: .hidSystemState), units: .line, wheelCount: 1,
                        wheel1: lines, wheel2: 0, wheel3: 0)!
        e.location = at
        e.post(tap: .cghidEventTap)
        usleep(120_000)

    case "frame":
        // frame <pid> <role> <match>: the element's frame in global screen points, "x y w h".
        let n = try target(try pid(), o)
        guard let f = frame(n.element) else { throw Failure(code: 4, message: "no frame: \(line(n))") }
        out.append("\(Int(f.minX)) \(Int(f.minY)) \(Int(f.width)) \(Int(f.height))")

    case "displays":
        // displays: each active display's bounds in global points ("x y w h", top-left origin, the
        // same space as accessibility frames and CGEvent; y is negative on a display above the main one).
        var ids = [CGDirectDisplayID](repeating: 0, count: 16), count: UInt32 = 0
        CGGetActiveDisplayList(16, &ids, &count)
        for id in ids.prefix(Int(count)) {
            let b = CGDisplayBounds(id)
            out.append("\(Int(b.minX)) \(Int(b.minY)) \(Int(b.width)) \(Int(b.height))")
        }

    case "pasteboard-save":
        // pasteboard-save <file>: every item and type of the pasteboard, to put back later.
        guard o.positional.count >= 1 else { throw Failure(code: 2, message: "usage: pasteboard-save <file>") }
        let items = (board.pasteboardItems ?? []).map { item in
            Dictionary(uniqueKeysWithValues: item.types.compactMap { t in item.data(forType: t).map { (t.rawValue, $0) } })
        }
        let data = try PropertyListSerialization.data(fromPropertyList: items, format: .binary, options: 0)
        try data.write(to: URL(fileURLWithPath: o.positional[0]))
        out.append("saved \(items.count) items, change \(board.changeCount)")

    case "pasteboard-restore":
        // pasteboard-restore <file> <change>: puts the saved items back, but only while the pasteboard
        // still holds what this tool wrote (change count <change>): a copy the person made since wins.
        guard o.positional.count >= 2, let expected = Int(o.positional[1]),
              let data = FileManager.default.contents(atPath: o.positional[0]),
              let items = try? PropertyListSerialization.propertyList(from: data, format: nil) as? [[String: Data]] else {
            throw Failure(code: 2, message: "usage: pasteboard-restore <file> <change count>")
        }
        if board.changeCount != expected {
            out.append("kept: the pasteboard changed since (\(board.changeCount) ≠ \(expected))")
            break
        }
        board.clearContents()
        let restored = items.map { types -> NSPasteboardItem in
            let item = NSPasteboardItem()
            for (t, d) in types { item.setData(d, forType: NSPasteboard.PasteboardType(t)) }
            return item
        }
        if !restored.isEmpty { board.writeObjects(restored) }
        out.append("restored \(restored.count) items")

    case "pasteboard-file", "pasteboard-text":
        // pasteboard-file <path> / pasteboard-text <text>: what ⌘V will paste; prints the change count.
        guard o.positional.count >= 1 else { throw Failure(code: 2, message: "usage: \(command) <path|text>") }
        board.clearContents()
        if command == "pasteboard-file" {
            board.writeObjects([URL(fileURLWithPath: o.positional[0]) as NSURL])
        } else {
            board.setString(o.positional[0], forType: .string)
        }
        out.append(String(board.changeCount))

    case "idle":
        // idle: seconds since the last real keyboard, mouse or trackpad event (HID); events posted to a
        // pid from the private source do not count, so the suite's own driving never looks like a person.
        out.append(String(CGEventSource.secondsSinceLastEventType(.hidSystemState, eventType: CGEventType(rawValue: ~0)!)))

    case "activate":
        // activate <pid>: Earendel in front with its windows (only in --foreground runs, nobody at the Mac).
        guard let a = NSRunningApplication(processIdentifier: try pid()) else { throw Failure(code: 3, message: "no app") }
        out.append(a.activate(options: [.activateAllWindows]) ? "activated" : "not activated")

    case "frontmost":
        // frontmost: the pid of the app in front (the open panel shows only when Earendel is).
        out.append(String(NSWorkspace.shared.frontmostApplication?.processIdentifier ?? -1))

    default:
        throw Failure(code: 2, message: "unknown command \(command)")
    }
    return out.joined(separator: "\n")
}

// MARK: - entry

let args = Array(CommandLine.arguments.dropFirst())
if args.first == "serve" {
    // One JSON array a line in, one {"code","out","ms"} line out, the cache kept in between.
    while let input = readLine(strippingNewline: true) {
        let t0 = DispatchTime.now().uptimeNanoseconds
        var code: Int32 = 0
        var output = ""
        if let data = input.data(using: .utf8), let argv = (try? JSONSerialization.jsonObject(with: data)) as? [String] {
            do { output = try execute(argv) } catch let f as Failure { code = f.code; output = f.message } catch { code = 4; output = "\(error)" }
        } else {
            code = 2
            output = "not a JSON array of strings"
        }
        let ms = Double(DispatchTime.now().uptimeNanoseconds - t0) / 1e6
        let reply: [String: Any] = ["code": Int(code), "out": output, "ms": (ms * 10).rounded() / 10]
        print(String(data: try! JSONSerialization.data(withJSONObject: reply), encoding: .utf8)!)
        fflush(stdout)
    }
    exit(0)
}
do {
    let output = try execute(args)
    if !output.isEmpty { print(output) }
} catch let f as Failure {
    FileHandle.standardError.write((f.message + "\n").data(using: .utf8)!)
    exit(f.code)
}
