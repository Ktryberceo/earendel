import Foundation

/// Checks of Workspace.swift's pure logic (tests/test_workspace_swift.py compiles and runs it).
@main
enum WorkspaceCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    static func main() {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "Europe/Rome")!
        let now = calendar.date(from: DateComponents(year: 2026, month: 10, day: 29, hour: 15))!
        let t = now.timeIntervalSince1970
        func row(_ id: String, _ title: Any, _ age: Double, pinned: Bool = false, project: String? = nil, state: String = "idle") -> SessionRow {
            SessionRow(["chat_id": id, "title": title, "updated_at": t - age, "pinned": pinned, "project": project as Any, "state": state])!
        }
        let rows = [
            row("a", "Spese", 60), row("b", "Media", 26 * 3600, project: "progetto-1"), row("c", "Rifornimenti", 3 * 86_400),
            row("d", "Vecchia", 40 * 86_400), row("e", "Fissata", 90 * 86_400, pinned: true), row("f", "  ", 120),
        ]
        expect(SessionRow(["title": "x"]) == nil, "a row needs a chat id")
        expect(rows[5].title == "Conversazione senza titolo", "an empty title reads as untitled")
        let sections = sessionSections(rows, now: now, calendar: calendar)
        expect(sections.map(\.title) == ["FISSATE", "OGGI", "IERI", "ULTIMI 7 GIORNI", "PRECEDENTI"], "sections: \(sections.map(\.title))")
        expect(sections[0].rows.map(\.chatID) == ["e"], "pinned first, and only there")
        expect(sections[1].rows.map(\.chatID) == ["a", "f"], "today, newest first")
        expect(sessionSections(rows, now: now, calendar: calendar, filter: "progetto-1").flatMap(\.rows).map(\.chatID) == ["b"],
               "search finds the project name too")
        expect(sessionSections([], now: now, calendar: calendar).map(\.title) == ["FISSATE"], "the pinned section always shows its hint")

        expect(relativeAge(t - 20, now: now) == "ora", "seconds")
        expect(relativeAge(t - 300, now: now) == "5 min", "minutes")
        expect(relativeAge(t - 3 * 3600, now: now) == "3 h", "hours")
        expect(relativeAge(t - 2 * 86_400, now: now) == "2 g", "days")
        expect(clockText(milliseconds: 65_000) == "1:05", "clock")
        expect(clockText(milliseconds: 3_723_000) == "1:02:03", "clock with hours")

        expect(chatID(fromPath: "/c/66a59064-19a7-4411-b572-e989310189ed") == "66a59064-19a7-4411-b572-e989310189ed", "chat path")
        expect(chatID(fromPath: "/") == nil && chatID(fromPath: "/c/../x") == nil && chatID(fromPath: "/workspace") == nil, "not a chat")

        let status: [String: Any] = ["activity": "Scarico Heavy · 42%", "busy": [["chat_id": "a", "elapsed_ms": 65_000]]]
        expect(statusRightText(status: status, mode: .simple, chat: "a") == "Scarico Heavy · 42%", "Simple: activity only")
        expect(statusRightText(status: status, mode: .advanced, chat: "a") == "Scarico Heavy · 42%  ·  In corso da 1:05", "Advanced: plus the timer")
        expect(statusRightText(status: ["activity": ""], mode: .advanced, chat: "a") == "", "quiet when nothing happens")

        let defaults = UserDefaults(suiteName: "earendel-workspace-check-\(UUID().uuidString)")!
        let prefs = WorkspacePrefs(defaults: defaults)
        expect(prefs.mode == .simple && prefs.appearance == .dark && !prefs.rightColumnOpen && !prefs.webSidebar, "defaults")
        prefs.mode = .advanced
        expect(WorkspacePrefs(defaults: defaults).mode == .advanced, "mode is saved")
        expect(webSidebarCSS(nativeSidebar: true) == "#sidebar{display:none!important}" && webSidebarCSS(nativeSidebar: false).isEmpty, "sidebar css")
        print("PASS: workspace logic")
    }
}
