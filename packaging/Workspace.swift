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
    /// The right column is closed until the person opens it, and exists only in Advanced.
    var rightColumnOpen: Bool {
        get { defaults.bool(forKey: Self.rightColumnKey) }
        nonmutating set { defaults.set(newValue, forKey: Self.rightColumnKey) }
    }
    /// Fallback: show Open WebUI's own sidebar instead of the native one.
    var webSidebar: Bool {
        get { defaults.bool(forKey: Self.webSidebarKey) }
        nonmutating set { defaults.set(newValue, forKey: Self.webSidebarKey) }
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

    init?(_ value: [String: Any]) {
        guard let id = value["chat_id"] as? String, !id.isEmpty else { return nil }
        chatID = id
        let raw = (value["title"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        title = raw.isEmpty ? "Conversazione senza titolo" : raw
        updatedAt = (value["updated_at"] as? NSNumber)?.doubleValue ?? 0
        pinned = value["pinned"] as? Bool ?? false
        project = value["project"] as? String
        state = value["state"] as? String ?? "idle"
        stateText = value["state_text"] as? String ?? ""
    }
}

/// Sidebar sections, in order: pinned chats, then the others by recency.
func sessionSections(_ rows: [SessionRow], now: Date, calendar: Calendar = .current, filter: String = "") -> [(title: String, rows: [SessionRow])] {
    let needle = filter.trimmingCharacters(in: .whitespaces).lowercased()
    let shown = rows
        .filter { needle.isEmpty || $0.title.lowercased().contains(needle) || ($0.project ?? "").lowercased().contains(needle) }
        .sorted { $0.updatedAt > $1.updatedAt }
    var sections: [(title: String, rows: [SessionRow])] = [("FISSATE", shown.filter { $0.pinned })]
    let today = calendar.startOfDay(for: now)
    let bands: [(String, Date)] = [
        ("OGGI", today),
        ("IERI", calendar.date(byAdding: .day, value: -1, to: today) ?? today),
        ("ULTIMI 7 GIORNI", calendar.date(byAdding: .day, value: -7, to: today) ?? today),
        ("PRECEDENTI", .distantPast),
    ]
    var rest = shown.filter { !$0.pinned }
    for (title, start) in bands {
        let inBand = rest.filter { Date(timeIntervalSince1970: $0.updatedAt) >= start }
        rest.removeAll { Date(timeIntervalSince1970: $0.updatedAt) >= start }
        if !inBand.isEmpty { sections.append((title, inBand)) }
    }
    return sections
}

/// "ora", "5 min", "3 h", "2 g", then the date.
func relativeAge(_ seconds: Double, now: Date) -> String {
    let delta = max(0, now.timeIntervalSince1970 - seconds)
    switch delta {
    case ..<60: return "ora"
    case ..<3600: return "\(Int(delta / 60)) min"
    case ..<86_400: return "\(Int(delta / 3600)) h"
    case ..<(7 * 86_400): return "\(Int(delta / 86_400)) g"
    default:
        let format = DateFormatter()
        format.locale = Locale(identifier: "it_IT")
        format.dateFormat = "d MMM"
        return format.string(from: Date(timeIntervalSince1970: seconds))
    }
}

/// "1:05" or "1:02:03".
func clockText(milliseconds: Double) -> String {
    let total = Int(max(0, milliseconds) / 1000)
    let (h, m, s) = (total / 3600, (total % 3600) / 60, total % 60)
    return h > 0 ? String(format: "%d:%02d:%02d", h, m, s) : String(format: "%d:%02d", m, s)
}

/// The chat a page path shows (`/c/<id>`), or nil.
func chatID(fromPath path: String) -> String? {
    let parts = path.split(separator: "/", omittingEmptySubsequences: true)
    guard parts.count >= 2, parts[0] == "c" else { return nil }
    let id = String(parts[1])
    guard (1...64).contains(id.count), id.allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-") }) else { return nil }
    return id
}

/// The status bar's right side: activity first (load or download), then, in Advanced, how long
/// the shown chat has been working.
func statusRightText(status: [String: Any], mode: ViewMode, chat: String?) -> String {
    var parts: [String] = []
    if let activity = status["activity"] as? String, !activity.isEmpty { parts.append(activity) }
    if mode == .advanced, let chat, let busy = status["busy"] as? [[String: Any]],
       let turn = busy.first(where: { $0["chat_id"] as? String == chat }),
       let elapsed = (turn["elapsed_ms"] as? NSNumber)?.doubleValue {
        parts.append("In corso da \(clockText(milliseconds: elapsed))")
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
