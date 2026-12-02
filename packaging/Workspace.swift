import CoreGraphics
import Foundation

/// What the workspace panels need besides the host's data: the person's view choices and the
/// pure formatting of rows. The host decides every state; nothing here guesses one.
/// Design: docs/design/journal-and-workspace-ui.md §3.2, §3.6, §3.7.

enum ViewMode: String {
    case simple, advanced
}

enum Appearance: String {
    case system, light, dark
}

/// Saved in UserDefaults. Simple is the default; dark stays the default appearance, as before
/// the workspace existed.
struct WorkspacePrefs {
    static let modeKey = "EarendelViewMode"
    static let appearanceKey = "EarendelAppearance"
    static let rightColumnKey = "EarendelRightColumn"
    static let webSidebarKey = "EarendelWebSidebar"

    var defaults: UserDefaults = .standard

    var mode: ViewMode {
        get { ViewMode(rawValue: defaults.string(forKey: Self.modeKey) ?? "") ?? .simple }
        nonmutating set { defaults.set(newValue.rawValue, forKey: Self.modeKey) }
    }
    var appearance: Appearance {
        get { Appearance(rawValue: defaults.string(forKey: Self.appearanceKey) ?? "") ?? .dark }
        nonmutating set { defaults.set(newValue.rawValue, forKey: Self.appearanceKey) }
    }
    /// The project panel (files and terminal) is closed until the person opens it, in either view.
    var rightColumnOpen: Bool {
        get { defaults.bool(forKey: Self.rightColumnKey) }
        nonmutating set { defaults.set(newValue, forKey: Self.rightColumnKey) }
    }
    /// Fallback: show Open WebUI's own sidebar instead of the native one.
    var webSidebar: Bool {
        get { defaults.bool(forKey: Self.webSidebarKey) }
        nonmutating set { defaults.set(newValue, forKey: Self.webSidebarKey) }
    }
    static let terminalBottomKey = "EarendelTerminalBottom"
    static let terminalShownKey = "EarendelTerminalShown"
    /// The terminals at the window's bottom, across its whole width (layout Sviluppo, like a
    /// terminal deck), instead of under the files in the project panel.
    var terminalBottom: Bool {
        get { defaults.bool(forKey: Self.terminalBottomKey) }
        nonmutating set { defaults.set(newValue, forKey: Self.terminalBottomKey) }
    }
    /// Whether the bottom terminal is open (⌃⌘T); it opens with its layout.
    var terminalShown: Bool {
        get { defaults.object(forKey: Self.terminalShownKey) as? Bool ?? true }
        nonmutating set { defaults.set(newValue, forKey: Self.terminalShownKey) }
    }
}

/// One row of `GET /earendel/sessions`.
struct SessionRow: Equatable {
    var chatID: String
    var title: String
    var updatedAt: Double
    var pinned: Bool
    var project: String?
    var state: String
    var stateText: String
    var routingMessage: String?

    init?(_ value: [String: Any]) {
        guard let id = value["chat_id"] as? String, !id.isEmpty else { return nil }
        chatID = id
        let raw = oneLine(value["title"] as? String ?? "")
        title = raw.isEmpty ? L("Sessione senza titolo") : raw
        updatedAt = (value["updated_at"] as? NSNumber)?.doubleValue ?? 0
        pinned = value["pinned"] as? Bool ?? false
        project = value["project"] as? String
        state = value["state"] as? String ?? "idle"
        stateText = value["state_text"] as? String ?? ""
        routingMessage = value["routing_message_id"] as? String
    }
}

/// How the sidebar groups, orders and filters the sessions (the menu beside the search field).
/// Saved in UserDefaults, except which sections are collapsed, which lasts while the app runs.
enum SessionGrouping: String, CaseIterable {
    case date, project
    var title: String { self == .date ? L("Per data") : L("Per progetto") }
}

enum SessionOrder: String, CaseIterable {
    case recent, title
    var title: String { self == .recent ? L("Ultima attività") : L("Titolo (A–Z)") }
}

/// The host's states (`dotStyle`), grouped the way a person looks for them.
enum SessionStateFilter: String, CaseIterable {
    case all, working, unread, attention, quiet
    var title: String {
        switch self {
        case .all: return L("Tutte")
        case .working: return L("In corso")
        case .unread: return L("Da leggere")
        case .attention: return L("Da guardare")
        case .quiet: return L("Concluse")
        }
    }

    func admits(_ state: String) -> Bool {
        switch self {
        case .all: return true
        case .working: return state == "working"
        case .unread: return state == "unread"
        case .attention: return state == "needs_input" || state == "failed"
        case .quiet: return state == "done" || state == "idle"
        }
    }
}

struct SessionFilter: Equatable {
    static let groupingKey = "EarendelSessionGrouping"
    static let orderKey = "EarendelSessionOrder"
    static let stateKey = "EarendelSessionState"
    static let archivedKey = "EarendelSessionArchived"

    var grouping = SessionGrouping.date
    var order = SessionOrder.recent
    var state = SessionStateFilter.all
    var showArchived = false
    var collapsed: Set<String> = []

    static func load(_ defaults: UserDefaults = .standard) -> SessionFilter {
        var filter = SessionFilter()
        filter.grouping = SessionGrouping(rawValue: defaults.string(forKey: groupingKey) ?? "") ?? .date
        filter.order = SessionOrder(rawValue: defaults.string(forKey: orderKey) ?? "") ?? .recent
        filter.state = SessionStateFilter(rawValue: defaults.string(forKey: stateKey) ?? "") ?? .all
        filter.showArchived = defaults.bool(forKey: archivedKey)
        return filter
    }

    func save(_ defaults: UserDefaults = .standard) {
        defaults.set(grouping.rawValue, forKey: Self.groupingKey)
        defaults.set(order.rawValue, forKey: Self.orderKey)
        defaults.set(state.rawValue, forKey: Self.stateKey)
        defaults.set(showArchived, forKey: Self.archivedKey)
    }

    /// Anything besides the defaults narrows or reorders the list: the menu's button says so.
    var isCustom: Bool { grouping != .date || order != .recent || state != .all || showArchived }
}

/// The token a native panel (Progetti, an import, Verifica) sends: the chat's own, or nil when the
/// chat has none yet and the panel must sign in. Signing in again at every opening ran into Open
/// WebUI's sign-in limit (429) and left the panel with no token (live inventory B-133/B-140).
func panelToken(chat: String) -> String? {
    chat.isEmpty ? nil : chat
}

/// The host's search in the sessions' content (`GET /earendel/sessions/search`) for what the
/// person typed, or nil while it is too short to ask.
func sessionSearchPath(_ typed: String) -> String? {
    let query = typed.trimmingCharacters(in: .whitespacesAndNewlines)
    guard query.count >= 2 else { return nil }
    var allowed = CharacterSet.urlQueryAllowed
    allowed.remove(charactersIn: "&+=?#")
    guard let encoded = query.addingPercentEncoding(withAllowedCharacters: allowed) else { return nil }
    return "/earendel/sessions/search?q=" + encoded
}

/// The host's answer: chat id → the snippet that matched (the first result of a chat wins).
func sessionContentMatches(_ value: [String: Any]?) -> [String: String] {
    var matches: [String: String] = [:]
    for result in value?["results"] as? [[String: Any]] ?? [] {
        guard let chat = result["chat_id"] as? String, !chat.isEmpty, matches[chat] == nil else { continue }
        matches[chat] = result["snippet"] as? String ?? ""
    }
    return matches
}

/// Sidebar sections, in order: pinned chats, then the others by recency (or by project), then,
/// when asked, the archived ones. The pinned section is always there, for its hint. A filter
/// keeps the rows whose title or project has it, and those the host found it in (`content`).
/// `projectNames`: a project folder's readable name, as `/earendel/projects` gives it (Nuova routine).
func sessionSections(_ rows: [SessionRow], now: Date, calendar: Calendar = .current, filter: String = "",
                     options: SessionFilter = SessionFilter(), archived: [SessionRow] = [],
                     content: [String: String] = [:], projectNames: [String: String] = [:]) -> [(title: String, rows: [SessionRow])] {
    let needle = filter.trimmingCharacters(in: .whitespaces).lowercased()
    let matches = { (row: SessionRow) in
        needle.isEmpty || row.title.lowercased().contains(needle) || (row.project ?? "").lowercased().contains(needle)
            || (projectNames[row.project ?? ""] ?? "").lowercased().contains(needle) || content[row.chatID] != nil
    }
    let ordered = { (rows: [SessionRow]) -> [SessionRow] in
        switch options.order {
        case .recent: return rows.sorted { $0.updatedAt > $1.updatedAt }
        case .title: return rows.sorted { $0.title.localizedStandardCompare($1.title) == .orderedAscending }
        }
    }
    let shown = rows.filter { matches($0) && options.state.admits($0.state) }.sorted { $0.updatedAt > $1.updatedAt }
    var sections: [(title: String, rows: [SessionRow])] = [(L("FISSATE"), ordered(shown.filter { $0.pinned }))]
    var rest = shown.filter { !$0.pinned }
    switch options.grouping {
    case .date:
        let today = calendar.startOfDay(for: now)
        let bands: [(String, Date)] = [
            (L("OGGI"), today),
            (L("IERI"), calendar.date(byAdding: .day, value: -1, to: today) ?? today),
            (L("ULTIMI 7 GIORNI"), calendar.date(byAdding: .day, value: -7, to: today) ?? today),
            (L("PRECEDENTI"), .distantPast),
        ]
        for (title, start) in bands {
            let inBand = rest.filter { Date(timeIntervalSince1970: $0.updatedAt) >= start }
            rest.removeAll { Date(timeIntervalSince1970: $0.updatedAt) >= start }
            if !inBand.isEmpty { sections.append((title, ordered(inBand))) }
        }
    case .project:
        // Projects by their latest activity (rest is newest first), sessions without one last.
        var names: [String] = []
        for row in rest { if let name = row.project, !name.isEmpty, !names.contains(name) { names.append(name) } }
        for name in names { sections.append(((projectNames[name] ?? name).uppercased(), ordered(rest.filter { $0.project == name }))) }
        let loose = rest.filter { ($0.project ?? "").isEmpty }
        if !loose.isEmpty { sections.append((L("SENZA PROGETTO"), ordered(loose))) }
    }
    if options.showArchived {
        sections.append((L("ARCHIVIATE"), ordered(archived.filter(matches))))
    }
    return sections
}

/// The sessions still marked unread, for "Segna tutte come lette".
func unreadSessions(_ rows: [SessionRow]) -> [String] {
    rows.filter { $0.state == "unread" }.map(\.chatID)
}

// MARK: - Session tabs

/// The sessions open as tabs above the chat, left to right; one shows. A tab without a chat is a
/// new session not yet sent. The page's address decides what shows (`follow`), so a tab, a sidebar
/// row, a notification and Open WebUI's own links all end in the same place.
struct SessionTabs: Equatable {
    /// More than this and the leftmost tab not shown closes: the sidebar keeps the full list.
    static let limit = 10
    static let openKey = "EarendelSessionTabs"
    static let selectedKey = "EarendelSessionSelected"
    private(set) var chats: [String?] = [nil]
    private(set) var active = 0

    var activeChat: String? { chats[active] }
    private var draftMessage: String?

    mutating func beginDraft(_ message: String) {
        if activeChat == nil { draftMessage = message }
    }

    mutating func endDraft(_ message: String) {
        if draftMessage == message { draftMessage = nil }
    }

    /// The ID can arrive after a sidebar click. Bind the original draft without selecting it.
    mutating func bindDraft(_ message: String, to chat: String) -> Bool {
        guard draftMessage == message, let draft = chats.firstIndex(of: nil) else { return false }
        draftMessage = nil
        if let opened = chats.firstIndex(of: chat) {
            if active == draft { active = opened }
            _ = close(draft)
        } else {
            chats[draft] = chat
        }
        return true
    }

    init() {}

    /// The tabs saved at the last launch ("" is a new session's tab); a malformed value is one new
    /// session's tab, a duplicate is kept once, a selection out of range shows the first tab.
    init(_ defaults: UserDefaults) {
        guard let names = defaults.object(forKey: Self.openKey) as? [String] else {
            if defaults.object(forKey: Self.openKey) != nil { NSLog("Earendel: malformed session tabs, starting with a new session") }
            return
        }
        var chats: [String?] = []
        for name in names.prefix(Self.limit) {
            let chat: String? = name.isEmpty ? nil : name
            if !chats.contains(chat) { chats.append(chat) }
        }
        guard !chats.isEmpty else { return }
        self.chats = chats
        let selected = defaults.integer(forKey: Self.selectedKey)
        active = chats.indices.contains(selected) ? selected : 0
    }

    func save(_ defaults: UserDefaults) {
        defaults.set(chats.map { $0 ?? "" }, forKey: Self.openKey)
        defaults.set(active, forKey: Self.selectedKey)
    }

    /// The page now shows `chat` (nil: a new session). The tab that has it comes forward; the shown
    /// tab takes it when that tab is a new session; otherwise it opens in a tab after the shown one.
    mutating func follow(_ chat: String?) {
        if chats[active] == chat { return }
        if let index = chats.firstIndex(of: chat) {
            active = index
            return
        }
        if chats[active] == nil, chat != nil, draftMessage == nil {
            chats[active] = chat
            return
        }
        chats.insert(chat, at: active + 1)
        active += 1
        while chats.count > Self.limit, let oldest = chats.indices.first(where: { $0 != active }) {
            if chats[oldest] == nil { draftMessage = nil }
            chats.remove(at: oldest)
            if oldest < active { active -= 1 }
        }
    }

    /// A deleted chat leaves its tab. True when the shown tab changed (the page must follow).
    @discardableResult
    mutating func forget(_ chat: String) -> Bool {
        guard let index = chats.firstIndex(of: chat) else { return false }
        return close(index)
    }

    /// "+": a new session's tab, the existing one if there is one.
    mutating func openNew() {
        // This replaces the reusable blank tab. A late save for its previous send
        // belongs to the old conversation, which remains available in the sidebar.
        draftMessage = nil
        follow(nil)
    }

    mutating func select(_ index: Int) {
        guard chats.indices.contains(index) else { return }
        active = index
    }

    /// The next (`step` 1) or previous (-1) tab, wrapping around.
    mutating func cycle(_ step: Int) {
        active = ((active + step) % chats.count + chats.count) % chats.count
    }

    /// Closes a tab. True when the shown tab changed, so the page must go to `activeChat`. Closing
    /// the last tab leaves a new session's tab.
    @discardableResult
    mutating func close(_ index: Int) -> Bool {
        guard chats.indices.contains(index) else { return false }
        if chats[index] == nil { draftMessage = nil }
        chats.remove(at: index)
        if chats.isEmpty {
            chats = [nil]
            active = 0
            return true
        }
        if index < active {
            active -= 1
            return false
        }
        if index == active {
            active = min(index, chats.count - 1)
            return true
        }
        return false
    }
}

// MARK: - Column widths

/// The widths of the sessions column and of the project panel, as the person dragged them, saved
/// across launches. `fit` gives the widths that leave the chat at least `chatMin`: the panel gives
/// way first, then the sidebar, neither below its minimum; when even that does not fit, the panel
/// keeps its minimum over the chat (`covered`).
struct PaneWidths {
    static let sidebarKey = "EarendelSidebarWidth"
    static let panelKey = "EarendelPanelWidth"
    static let sidebarRange: ClosedRange<Double> = 200...420
    /// The panel's least width: its tab bar with three sections readable (3 × 64 pt tabs, «+»,
    /// clear, expand and hide) and a card's text on lines of words (live 2026-12-01: 67 pt).
    static let panelRange: ClosedRange<Double> = 320...760
    static let sidebarDefault: Double = 260
    static let panelDefault: Double = 320
    static let chatMin: Double = 380

    var defaults: UserDefaults = .standard

    var sidebar: Double {
        get { Self.clamp(defaults.object(forKey: Self.sidebarKey) as? Double ?? Self.sidebarDefault, Self.sidebarRange) }
        nonmutating set { defaults.set(Self.clamp(newValue, Self.sidebarRange), forKey: Self.sidebarKey) }
    }
    var panel: Double {
        get { Self.clamp(defaults.object(forKey: Self.panelKey) as? Double ?? Self.panelDefault, Self.panelRange) }
        nonmutating set { defaults.set(Self.clamp(newValue, Self.panelRange), forKey: Self.panelKey) }
    }

    static func clamp(_ value: Double, _ range: ClosedRange<Double>) -> Double {
        value.isFinite ? min(max(value, range.lowerBound), range.upperBound) : range.lowerBound
    }

    /// The shown widths in a window `window` wide; nil for a column that is closed (width 0).
    /// An open panel is never narrower than its minimum: when even the narrowest sidebar, panel and
    /// chat do not fit, the panel covers the chat's right side (`covered`) instead of collapsing.
    static func fit(sidebar: Double?, panel: Double?, window: Double) -> (sidebar: Double, panel: Double) {
        var s = sidebar.map { clamp($0, sidebarRange) } ?? 0
        var p = panel.map { clamp($0, panelRange) } ?? 0
        var over = s + p + chatMin - window
        if over > 0, panel != nil {
            let give = min(over, p - panelRange.lowerBound)
            p -= give
            over -= give
        }
        if over > 0, sidebar != nil {
            s -= min(over, s - sidebarRange.lowerBound)
        }
        return (s, p)
    }

    /// How much of the chat's minimum width the panel covers in a window `window` wide (0 when
    /// everything fits): the chat keeps `chatMin` and runs under the panel.
    static func covered(sidebar: Double?, panel: Double?, window: Double) -> Double {
        guard panel != nil else { return 0 }
        let fit = fit(sidebar: sidebar, panel: panel, window: window)
        return max(0, fit.sidebar + fit.panel + chatMin - window)
    }

    /// A drag of the sidebar's edge to `proposed`: within its range and leaving the chat its minimum.
    static func dragSidebar(to proposed: Double, panel: Double, window: Double) -> Double {
        clamp(min(proposed, window - panel - chatMin), sidebarRange)
    }

    /// A drag of the panel's edge to `proposed`, the same way.
    static func dragPanel(to proposed: Double, sidebar: Double, window: Double) -> Double {
        clamp(min(proposed, window - sidebar - chatMin), panelRange)
    }

    // The bottom terminal's height, saved like the widths.
    static let terminalKey = "EarendelTerminalHeight"
    static let terminalRange: ClosedRange<Double> = 120...640
    static let terminalDefault: Double = 220
    /// The columns keep at least this much height above the bottom terminal: the sidebar's places,
    /// search and footer need 408 pt (measured by WindowLimitsCheck), the chat its composer.
    static let chatMinHeight: Double = 420

    var terminal: Double {
        get { Self.clamp(defaults.object(forKey: Self.terminalKey) as? Double ?? Self.terminalDefault, Self.terminalRange) }
        nonmutating set { defaults.set(Self.clamp(newValue, Self.terminalRange), forKey: Self.terminalKey) }
    }

    /// The bottom terminal's shown height in a content area `room` high (between the title bar and
    /// the status bar): the saved height, less when the chat would get shorter than its minimum, 0
    /// when not even the terminal's minimum fits.
    static func fitTerminal(_ height: Double, room: Double) -> Double {
        let most = room - chatMinHeight
        guard most >= terminalRange.lowerBound else { return 0 }
        return min(clamp(height, terminalRange), most)
    }

    /// A drag of the terminal's top edge to `proposed` height, within the same limits.
    static func dragTerminal(to proposed: Double, room: Double) -> Double {
        clamp(min(proposed, room - chatMinHeight), terminalRange)
    }
}

/// "ora", "5 min", "3 h", "2 g", then the date.
func relativeAge(_ seconds: Double, now: Date) -> String {
    let delta = max(0, now.timeIntervalSince1970 - seconds)
    switch delta {
    case ..<60: return L("ora")
    case ..<3600: return "\(Int(delta / 60)) min"
    case ..<86_400: return "\(Int(delta / 3600)) h"
    case ..<(7 * 86_400): return "\(Int(delta / 86_400)) g"
    default:
        let format = DateFormatter()
        format.locale = L10n.locale
        format.dateFormat = "d MMM"
        return format.string(from: Date(timeIntervalSince1970: seconds))
    }
}

/// "1:05" or "1:02:03".
func clockText(milliseconds: Double) -> String {
    guard let total = L10n.measuredInteger((max(0, milliseconds) / 1000).rounded(.down), field: "elapsed time") else { return "—" }
    let (h, m, s) = (total / 3600, (total % 3600) / 60, total % 60)
    return h > 0 ? String(format: "%lld:%02lld:%02lld", h, m, s) : String(format: "%d:%02d", m, s)
}

/// The chat a page path shows (`/c/<id>`), or nil.
func chatID(fromPath path: String) -> String? {
    let parts = path.split(separator: "/", omittingEmptySubsequences: true)
    guard parts.count >= 2, parts[0] == "c" else { return nil }
    let id = String(parts[1])
    guard (1...64).contains(id.count), id.allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-") }) else { return nil }
    return id
}

/// A first send may precede the chat's saved ID. Its message ID survives admission.
struct WindowTurn {
    private var id = ""
    private var chat: String?
    private var step: String?
    private var firstTitle: String?

    mutating func receive(id: String, chat: String?, line: String, title: String) {
        if self.id != id { firstTitle = nil }
        self.id = id
        self.chat = chat
        step = line
        if !title.isEmpty { firstTitle = title }
    }

    mutating func leaveDraft() {
        if chat == nil { self = WindowTurn() }
    }

    mutating func finish(id: String) {
        if self.id == id { step = nil }
    }

    func line(in shown: String?) -> String? { chat == shown ? step : nil }
    func title(in shown: String?) -> String? { chat == shown && step != nil ? firstTitle : nil }
}

/// The status bar's right side: activity first (load or download), then, in Advanced, how long
/// the shown chat has been working.
func statusRightText(status: [String: Any], mode: ViewMode, chat: String?) -> String {
    var parts: [String] = []
    if let activity = status["activity"] as? String, !activity.isEmpty { parts.append(activity) }
    if mode == .advanced, let chat, let busy = status["busy"] as? [[String: Any]],
       let turn = busy.first(where: { $0["chat_id"] as? String == chat }),
       let elapsed = (turn["elapsed_ms"] as? NSNumber)?.doubleValue {
        parts.append(L("In corso da \(clockText(milliseconds: elapsed))"))
    }
    return parts.joined(separator: "  ·  ")
}

/// The CSS the chat page gets at start: Open WebUI's sidebar hidden while the native one shows.
func webSidebarCSS(nativeSidebar: Bool) -> String {
    nativeSidebar ? "#sidebar{display:none!important}" : ""
}

/// Open WebUI's `localStorage.theme` for an appearance.
func webTheme(_ appearance: Appearance) -> String {
    switch appearance {
    case .system: return "system"
    case .light: return "light"
    case .dark: return "dark"
    }
}

// MARK: - Window frame

/// The status bar's project: the one the host reads for the chat's turn, else the newest job
/// receipt's. Empty names count as none.
func statusProject(files: String?, row: String?) -> String? {
    [files, row].compactMap { $0?.trimmingCharacters(in: .whitespacesAndNewlines) }.first { !$0.isEmpty }
}

/// A title for one line: every run of spaces, tabs and line breaks becomes one space, and a very
/// long one is cut (the label adds its own "…" where it no longer fits). Live on final22 a routine
/// monitor's title, many lines long, filled the sidebar.
func oneLine(_ text: String, limit: Int = 300) -> String {
    let words = text.split(whereSeparator: { $0.isWhitespace || $0.isNewline || $0 == "\u{2028}" || $0 == "\u{2029}" })
    let line = words.joined(separator: " ")
    return line.count > limit ? String(line.prefix(limit)) + "…" : line
}

/// Rinomina: the new title as one line, nil when empty or unchanged.
func renamedTitle(_ input: String, current: String) -> String? {
    let title = oneLine(input, limit: 200)
    return title.isEmpty || title == current ? nil : title
}

/// What the window says after `earendel-setup backup native` (host/crates/setup/src/native_backup.rs):
/// the archive's name, and how many files were not copied when some were (`skipped: N`).
func backupSummary(status: Int32, output: String) -> (title: String, detail: String) {
    let lines = output.split(whereSeparator: \.isNewline).map { $0.trimmingCharacters(in: .whitespaces) }
    guard status == 0 else {
        return (lines.last(where: { !$0.isEmpty }) ?? L("La copia non è riuscita."), "")
    }
    let path = lines.first(where: { $0.hasPrefix("backup:") }).map { $0.dropFirst("backup:".count).trimmingCharacters(in: .whitespaces) }
    let title = path.map { L("Copia fatta: ") + URL(fileURLWithPath: $0).lastPathComponent } ?? L("Copia fatta.")
    let skipped = lines.first(where: { $0.hasPrefix("skipped:") }).flatMap { Int($0.dropFirst("skipped:".count).trimmingCharacters(in: .whitespaces)) } ?? 0
    let detail: String
    switch skipped {
    case 1: detail = L("1 file non copiato: collegamento, file speciale o file sparito durante la copia.")
    case 2...: detail = L("\(skipped) file non copiati: collegamenti, file speciali o file spariti durante la copia.")
    default: detail = ""
    }
    return (title, detail)
}

/// What `earendel-setup backup restore` answered (exit 3: the copy needs the key of the Mac that made it).
enum RestoreOutcome: Equatable {
    case restored(files: Int, aside: String, keyInstalled: Bool)
    case needsKey(String)
    /// `servicesStopped`: the restore had stopped the host and the chat (`services: stopped`), so
    /// the app starts them again; everything it moved is back.
    case failed(String, servicesStopped: Bool)
}

func restoreOutcome(status: Int32, output: String) -> RestoreOutcome {
    let all = output.split(whereSeparator: \.isNewline).map { $0.trimmingCharacters(in: .whitespaces) }
    let stopped = all.contains("services: stopped")
    let lines = all.filter { $0 != "services: stopped" }
    let value = { (prefix: String) in lines.first(where: { $0.hasPrefix(prefix) }).map { $0.dropFirst(prefix.count).trimmingCharacters(in: .whitespaces) } }
    let reason = lines.last(where: { !$0.isEmpty }) ?? ""
    switch status {
    case 0:
        guard let count = value("restored:").flatMap({ Int($0.split(separator: " ").first ?? "") }), let aside = value("aside:") else {
            return .failed(L("Il ripristino non è riuscito."), servicesStopped: stopped)
        }
        return .restored(files: count, aside: aside, keyInstalled: value("key:") == "installed")
    case 3:
        return .needsKey(reason.isEmpty ? L("Scegli il file backup.key del Mac che ha fatto la copia.") : reason)
    default:
        return .failed(reason.isEmpty ? L("Il ripristino non è riuscito.") : reason, servicesStopped: stopped)
    }
}

/// The chat page's session (`localStorage.token`, what Open WebUI keeps after its own sign-in) for
/// the native calls, when the app has none: a sign-in refused at launch (the password changed in the
/// chat, the chat in Docker) leaves the sidebar, Settings and the panels without a token until the
/// person signs in on the page. Nil when the app has a token or the page holds none.
func recoveredToken(page: Any?, chat: String) -> String? {
    guard chat.isEmpty, let token = (page as? String)?.trimmingCharacters(in: .whitespacesAndNewlines), !token.isEmpty else { return nil }
    return token
}

/// The state in setup's `EARENDEL_DOCKER_CHATS {"state": …}` line (mac-setup.sh import_docker_chats):
/// the conversations of the chat in Docker wait for Docker; nil for any other line.
func dockerChatsState(_ line: String) -> String? {
    guard line.hasPrefix("EARENDEL_DOCKER_CHATS "), let data = line.dropFirst("EARENDEL_DOCKER_CHATS ".count).data(using: .utf8),
          let event = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return nil }
    return event["state"] as? String
}

/// What `earendel-setup docker-chats` answered (host/crates/setup/src/docker_chats.rs).
enum DockerChatsAnswer: Equatable {
    case nothing, dockerMissing, dockerStopped
    case imported(Int)
    case failed(String)
}

func dockerChatsAnswer(status: Int32, output: String) -> DockerChatsAnswer {
    let last = output.split(whereSeparator: \.isNewline).last.map { $0.trimmingCharacters(in: .whitespaces) } ?? ""
    guard status == 0 else { return .failed(last) }
    switch last {
    case "docker-chats: nothing": return .nothing
    case "docker-chats: docker-missing": return .dockerMissing
    case "docker-chats: docker-stopped": return .dockerStopped
    default:
        if last.hasPrefix("docker-chats: imported "), let count = Int(last.dropFirst("docker-chats: imported ".count)) { return .imported(count) }
        return .failed("")
    }
}
