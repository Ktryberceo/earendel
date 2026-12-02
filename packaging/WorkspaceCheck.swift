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
        expect(clockText(milliseconds: 1e100) == "—", "unavailable duration is marked")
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
        // B-133/B-140: a panel opened again and again signed in each time, hit Open WebUI's
        // sign-in limit (429) and was left without a token; it takes the chat's own.
        expect(panelToken(chat: "chat-token") == "chat-token", "the chat's token, no new sign-in")
        expect(panelToken(chat: "") == nil, "no chat token yet: sign in")
        // A sign-in refused at launch (the password changed in the chat): once the person signs in on
        // the chat's page, its token reaches the native calls; never "" over a token, never a value
        // that is not a session.
        expect(recoveredToken(page: "eyJ.a.b", chat: "") == "eyJ.a.b", "the page's session, when the app has none")
        expect(recoveredToken(page: "eyJ.a.b", chat: "eyJ.c.d") == nil, "the app's own session stays")
        expect(recoveredToken(page: nil, chat: "") == nil && recoveredToken(page: "", chat: "") == nil, "nothing on the page yet")
        expect(recoveredToken(page: NSNull(), chat: "") == nil && recoveredToken(page: 3, chat: "") == nil, "not a string")
        expect(recoveredToken(page: "  ", chat: "") == nil, "blank")
        expect(SessionRow(["title": "x"]) == nil, "a row needs a chat id")
        expect(rows[5].title == "Sessione senza titolo", "an empty title reads as untitled")
        let sections = sessionSections(rows, now: now, calendar: calendar)
        expect(sections.map(\.title) == ["FISSATE", "OGGI", "IERI", "ULTIMI 7 GIORNI", "PRECEDENTI"], "sections: \(sections.map(\.title))")
        expect(sections[0].rows.map(\.chatID) == ["e"], "pinned first, and only there")
        expect(sections[1].rows.map(\.chatID) == ["a", "f"], "today, newest first")
        expect(sessionSections(rows, now: now, calendar: calendar, filter: "progetto-1").flatMap(\.rows).map(\.chatID) == ["b"],
               "search finds the project name too")
        expect(sessionSections([], now: now, calendar: calendar).map(\.title) == ["FISSATE"], "the pinned section always shows its hint")
        // The host's content matches add the chats that said the words, beside the title matches.
        let found = sessionContentMatches(["results": [["chat_id": "d", "snippet": "il [lievito] madre"], ["chat_id": "d", "snippet": "altro"],
                                                       ["chat_id": "", "snippet": "x"], ["snippet": "y"]]])
        expect(found == ["d": "il [lievito] madre"], "one snippet per chat, the best: \(found)")
        expect(sessionSections(rows, now: now, calendar: calendar, filter: "lievito", content: found).flatMap(\.rows).map(\.chatID) == ["d"],
               "a chat whose content matched is listed though its title does not")
        expect(sessionSections(rows, now: now, calendar: calendar, filter: "spe", content: found).flatMap(\.rows).map(\.chatID) == ["a", "d"],
               "title and content matches together")
        expect(sessionContentMatches(nil).isEmpty, "no answer, no matches")
        expect(sessionSearchPath(" l ") == nil && sessionSearchPath("") == nil, "one letter is not searched")
        expect(sessionSearchPath(" pane & vino+ ") == "/earendel/sessions/search?q=pane%20%26%20vino%2B", "the query is encoded: \(sessionSearchPath(" pane & vino+ ") ?? "nil")")
        expect(sessionSearchPath("perché?") == "/earendel/sessions/search?q=perch%C3%A9%3F", "accents and question marks")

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

        var turn = WindowTurn()
        turn.receive(id: "m1", chat: nil, line: "Reading…", title: "Current question")
        expect(turn.line(in: nil) == "Reading…" && turn.title(in: nil) == "Current question", "first send, before a saved chat exists")
        turn.receive(id: "m1", chat: "saved", line: "Searching…", title: "")
        expect(turn.line(in: "saved") == "Searching…" && turn.title(in: "saved") == "Current question", "same turn after admission")
        expect(turn.line(in: "other") == nil && turn.title(in: "other") == nil, "switch to another chat")
        turn.finish(id: "old")
        expect(turn.line(in: "saved") != nil, "old completion cannot clear a new turn")
        turn.finish(id: "m1")
        expect(turn.line(in: "saved") == nil, "completion restores service status")
        let defaults = UserDefaults(suiteName: "earendel-workspace-check-\(UUID().uuidString)")!
        let prefs = WorkspacePrefs(defaults: defaults)
        expect(prefs.mode == .simple && prefs.appearance == .dark && !prefs.rightColumnOpen && !prefs.webSidebar, "defaults")
        prefs.mode = .advanced
        expect(WorkspacePrefs(defaults: defaults).mode == .advanced, "mode is saved")
        expect(webSidebarCSS(nativeSidebar: true) == "#sidebar{display:none!important}" && webSidebarCSS(nativeSidebar: false).isEmpty, "sidebar css")
        filterChecks(rows: rows, now: now, calendar: calendar)
        tabChecks()
        widthChecks()
        frameChecks()
        // 42: Rinomina and Elimina.
        expect(renamedTitle("  Spese\ndi casa  ", current: "Spese") == "Spese di casa" && renamedTitle(" ", current: "x") == nil
               && renamedTitle("Spese", current: "Spese") == nil, "a new title: one line, not empty, not the same")
        var deleted = SessionTabs()
        deleted.follow("a"); deleted.follow("b")
        expect(deleted.forget("b") && deleted.activeChat == "a" && !deleted.forget("z") && deleted.chats == ["a"], "a deleted chat leaves its tab")
        terminalChecks()
        let monitor = SessionRow(["chat_id": "m", "title": "Monitor routine\n\nControlla ogni ora\tlo stato\r\n" + String(repeating: "del server ", count: 400)])!
        expect(!monitor.title.contains("\n") && !monitor.title.contains("\t") && !monitor.title.contains("  ") && monitor.title.count <= 301
               && monitor.title.hasPrefix("Monitor routine Controlla ogni ora lo stato del server") && monitor.title.hasSuffix("…"),
               "a long title with line breaks becomes one line: \(monitor.title.prefix(80))")
        expect(oneLine("  a\u{2028}b  ") == "a b" && SessionRow(["chat_id": "e", "title": "\n\n"])!.title == "Sessione senza titolo", "separators and empty")
        expect(statusProject(files: "progetto-a", row: "progetto-b") == "progetto-a" && statusProject(files: nil, row: "progetto-b") == "progetto-b"
               && statusProject(files: " ", row: nil) == nil, "the bar's project: the host's for the chat, else the receipt's")
        backupChecks()
        print("PASS: workspace logic")
    }

    /// The copy and the restore as the window says them (earendel-setup backup native / restore).
    static func backupChecks() {
        let done = backupSummary(status: 0, output: "backup: /x/backups/earendel-20261129-120000.earendel-backup\nskipped: 0\n")
        expect(done.title == "Copia fatta: earendel-20261129-120000.earendel-backup" && done.detail.isEmpty, "a full copy: \(done)")
        expect(backupSummary(status: 0, output: "skipped: 1").detail.hasPrefix("1 file non copiato:"), "one skipped file")
        let partial = backupSummary(status: 0, output: "backup: /x/b/earendel-1.earendel-backup\nskipped: 3\n")
        expect(partial.detail == "3 file non copiati: collegamenti, file speciali o file spariti durante la copia.", "skipped files are said: \(partial)")
        let failed = backupSummary(status: 1, output: "Una copia è già in corso.\n")
        expect(failed.title == "Una copia è già in corso." && failed.detail.isEmpty, "a failure says its reason: \(failed)")
        expect(backupSummary(status: 1, output: "").title == "La copia non è riuscita.", "no reason given")

        expect(restoreOutcome(status: 0, output: "restored: 7 files\naside: /x/backups/before-restore-1\nkey: kept\n")
               == .restored(files: 7, aside: "/x/backups/before-restore-1", keyInstalled: false), "restored")
        expect(restoreOutcome(status: 0, output: "restored: 2 files\naside: /a\nkey: installed\n")
               == .restored(files: 2, aside: "/a", keyInstalled: true), "restored with the chosen key kept")
        expect(restoreOutcome(status: 3, output: "Questa copia non si apre con la chiave di questo Mac.\n")
               == .needsKey("Questa copia non si apre con la chiave di questo Mac."), "the key of the Mac that made it")
        expect(restoreOutcome(status: 1, output: "La porta 47321 è usata da un altro programma.\n")
               == .failed("La porta 47321 è usata da un altro programma.", servicesStopped: false), "failed before anything stopped")
        expect(restoreOutcome(status: 1, output: "services: stopped\n/x/open-webui: disk said no\n")
               == .failed("/x/open-webui: disk said no", servicesStopped: true), "failed after the services stopped: the app starts them")
        expect(restoreOutcome(status: 1, output: "") == .failed("Il ripristino non è riuscito.", servicesStopped: false), "failed without a reason")
        expect(restoreOutcome(status: 0, output: "something else\n") == .failed("Il ripristino non è riuscito.", servicesStopped: false), "an answer it cannot read is not a success")

        // The conversations of the chat in Docker (earendel-setup docker-chats, mac-setup.sh).
        expect(dockerChatsState("EARENDEL_DOCKER_CHATS {\"state\":\"docker-stopped\"}") == "docker-stopped", "setup's line")
        expect(dockerChatsState("EARENDEL_SETUP {\"stage\":\"chat\"}") == nil && dockerChatsState("EARENDEL_DOCKER_CHATS {bad") == nil, "other lines")
        expect(dockerChatsAnswer(status: 0, output: "docker-chats: imported 12\n") == .imported(12), "imported")
        expect(dockerChatsAnswer(status: 0, output: "docker-chats: docker-stopped\n") == .dockerStopped, "Docker not up yet")
        expect(dockerChatsAnswer(status: 0, output: "docker-chats: docker-missing\n") == .dockerMissing, "no Docker")
        expect(dockerChatsAnswer(status: 0, output: "docker-chats: nothing\n") == .nothing, "nothing")
        expect(dockerChatsAnswer(status: 1, output: "la chat non ha preso le conversazioni (busy)\n") == .failed("la chat non ha preso le conversazioni (busy)"), "failed")
        expect(dockerChatsAnswer(status: 0, output: "?\n") == .failed(""), "an answer it cannot read")
    }

    /// The filter menu: grouping, order, state, archived, collapse, read.
    static func filterChecks(rows base: [SessionRow], now: Date, calendar: Calendar) {
        let t = now.timeIntervalSince1970
        func row(_ id: String, _ title: String, _ age: Double, project: String? = nil, state: String = "idle", pinned: Bool = false) -> SessionRow {
            SessionRow(["chat_id": id, "title": title, "updated_at": t - age, "pinned": pinned, "project": project as Any, "state": state])!
        }
        let rows = [row("a", "Zeta", 60, project: "orto", state: "working"), row("b", "Alfa", 120, project: "spese", state: "unread"),
                    row("c", "Beta", 3 * 86_400, project: "orto", state: "failed"), row("d", "Gamma", 30, state: "done"),
                    row("p", "Fissa", 10, project: "orto", state: "needs_input", pinned: true)]
        var options = SessionFilter()
        expect(!options.isCustom, "the defaults are not a custom filter")
        options.grouping = .project
        var sections = sessionSections(rows, now: now, calendar: calendar, options: options)
        // Projects by their latest activity: d (30 s, no project) is newest but loose sessions go last.
        expect(sections.map(\.title) == ["FISSATE", "ORTO", "SPESE", "SENZA PROGETTO"], "by project: \(sections.map(\.title))")
        expect(sections[1].rows.map(\.chatID) == ["a", "c"] && sections[0].rows.map(\.chatID) == ["p"], "pinned stay apart, newest first")
        // A project's section carries the name the app gives it elsewhere (Nuova routine), not its
        // folder (final27: «PROGETTO-2B3E8820E107»); the search finds it by that name too.
        let names = ["orto": "Arc · 2026-11-02 11:21 · main.py"]
        sections = sessionSections(rows, now: now, calendar: calendar, options: options, projectNames: names)
        expect(sections.map(\.title) == ["FISSATE", "ARC · 2026-11-02 11:21 · MAIN.PY", "SPESE", "SENZA PROGETTO"], "named: \(sections.map(\.title))")
        expect(sessionSections(rows, now: now, calendar: calendar, filter: "main.py", options: options, projectNames: names).flatMap(\.rows).map(\.chatID) == ["p", "a", "c"],
               "found by the project's name")
        options.order = .title
        sections = sessionSections(rows, now: now, calendar: calendar, options: options)
        expect(sections[1].rows.map(\.title) == ["Beta", "Zeta"], "by title inside a project: \(sections[1].rows.map(\.title))")
        options.grouping = .date
        sections = sessionSections(rows, now: now, calendar: calendar, options: options)
        expect(sections.map(\.title) == ["FISSATE", "OGGI", "ULTIMI 7 GIORNI"] && sections[1].rows.map(\.title) == ["Alfa", "Gamma", "Zeta"],
               "by date, titles A–Z inside a day: \(sections.map(\.title)) \(sections[1].rows.map(\.title))")
        for (state, expected) in [(SessionStateFilter.working, ["a"]), (.unread, ["b"]), (.attention, ["p", "c"]), (.quiet, ["d"]), (.all, ["p", "d", "a", "b", "c"])] {
            var only = SessionFilter()
            only.state = state
            let ids = sessionSections(rows, now: now, calendar: calendar, options: only).flatMap(\.rows).map(\.chatID)
            expect(ids == expected, "state \(state): \(ids)")
        }
        options = SessionFilter()
        options.showArchived = true
        let archived = [row("x", "Vecchio orto", 9 * 86_400), row("y", "Altro", 8 * 86_400)]
        sections = sessionSections(rows, now: now, calendar: calendar, filter: "orto", options: options, archived: archived)
        expect(sections.last?.title == "ARCHIVIATE" && sections.last?.rows.map(\.chatID) == ["x"], "archived last, searched too")
        expect(!sessionSections(rows, now: now, calendar: calendar, archived: archived).contains { $0.title == "ARCHIVIATE" }, "archived hidden by default")
        expect(unreadSessions(rows) == ["b"], "mark all read touches the unread ones")
        let defaults = UserDefaults(suiteName: "earendel-filter-check-\(UUID().uuidString)")!
        var saved = SessionFilter()
        saved.grouping = .project
        saved.state = .attention
        saved.showArchived = true
        saved.collapsed = ["OGGI"]
        saved.save(defaults)
        let loaded = SessionFilter.load(defaults)
        expect(loaded.grouping == .project && loaded.state == .attention && loaded.showArchived && loaded.order == .recent && loaded.collapsed.isEmpty && loaded.isCustom,
               "the filter is saved, collapsing is not")
        _ = base
    }

    /// The tabs above the chat.
    static func tabChecks() {
        var tabs = SessionTabs()
        expect(tabs.chats == [nil] && tabs.activeChat == nil, "one new-session tab at start")
        tabs.follow("a")
        expect(tabs.chats == ["a"] && tabs.active == 0, "the first message's chat fills the new tab")
        tabs.follow("b")
        expect(tabs.chats == ["a", "b"] && tabs.activeChat == "b", "another chat opens a tab after the shown one")
        tabs.select(0)
        tabs.follow("c")
        expect(tabs.chats == ["a", "c", "b"] && tabs.activeChat == "c", "inserted after the shown tab")
        tabs.follow("b")
        expect(tabs.chats.count == 3 && tabs.activeChat == "b", "an open chat comes forward, no duplicate")
        tabs.openNew()
        expect(tabs.chats == ["a", "c", "b", nil] && tabs.active == 3, "+ opens a new session")
        tabs.select(0)
        tabs.openNew()
        expect(tabs.chats.count == 4 && tabs.active == 3, "+ reuses the new session's tab")
        tabs.follow(nil)
        expect(tabs.chats.count == 4 && tabs.active == 3, "the page at / stays on that tab")
        tabs.cycle(1)
        expect(tabs.active == 0, "next wraps")
        tabs.cycle(-1)
        expect(tabs.active == 3, "previous wraps")
        expect(!tabs.close(1) && tabs.chats == ["a", "b", nil] && tabs.active == 2, "closing a tab on the left keeps the shown one")
        expect(tabs.close(2) && tabs.activeChat == "b", "closing the shown last tab shows its left neighbour")
        tabs.select(0)
        expect(tabs.close(0) && tabs.activeChat == "b", "closing the shown first tab shows the next")
        expect(tabs.close(0) && tabs.chats == [nil] && tabs.active == 0, "closing the last tab leaves a new session")
        expect(!tabs.close(5), "an index out of range does nothing")
        for index in 0..<(SessionTabs.limit + 3) { tabs.follow("c\(index)") }
        expect(tabs.chats.count == SessionTabs.limit && tabs.activeChat == "c\(SessionTabs.limit + 2)" && !tabs.chats.contains("c0"),
               "beyond the limit the oldest tab closes: \(tabs.chats)")
        var fresh = SessionTabs()
        fresh.beginDraft("local")
        fresh.openNew()
        expect(!fresh.bindDraft("local", to: "previous") && fresh.activeChat == nil,
               "an explicit new session must not be claimed by an earlier draft")
        fresh.beginDraft("cloud")
        expect(!fresh.bindDraft("local", to: "previous") && fresh.bindDraft("cloud", to: "new"),
               "an earlier reply cannot displace the new session's first message")
        var sending = SessionTabs()
        sending.beginDraft("reply")
        sending.follow("other")
        expect(sending.chats == [nil, "other"], "leaving a sent draft keeps its tab")
        expect(sending.bindDraft("reply", to: "saved"), "the matching first send gets the permanent ID")
        expect(sending.chats == ["saved", "other"] && sending.activeChat == "other", "a background save keeps the selection")
        sending.select(0)
        expect(sending.activeChat == "saved", "returning opens the saved chat")
        sending.openNew()
        sending.beginDraft("closed")
        _ = sending.close(sending.active)
        sending.openNew()
        expect(!sending.bindDraft("closed", to: "late"), "a closed draft cannot claim a later blank tab")
        // Live 2026-11-30 (dist-alpha-ac85df72): quit and reopen brought back only «New session». The
        // open tabs, a new session's among them, and the shown one are remembered across launches.
        let suite = "earendel-session-tabs-\(getpid())"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        expect(SessionTabs(defaults) == SessionTabs(), "nothing saved: one new-session tab")
        var saved = SessionTabs()
        for chat in ["a", "b", "c"] { saved.follow(chat) }
        saved.openNew()
        saved.select(1)
        saved.save(defaults)
        let back = SessionTabs(defaults)
        expect(back == saved && back.chats == ["a", "b", "c", nil] && back.activeChat == "b", "read back as saved: \(back.chats) \(back.active)")
        defaults.set(["a", "", "a", "b"], forKey: SessionTabs.openKey)
        defaults.set(9, forKey: SessionTabs.selectedKey)
        let odd = SessionTabs(defaults)
        expect(odd.chats == ["a", nil, "b"] && odd.active == 0, "duplicates once, a selection out of range shows the first: \(odd.chats) \(odd.active)")
        defaults.set(42, forKey: SessionTabs.openKey)
        expect(SessionTabs(defaults) == SessionTabs(), "a malformed value: one new-session tab, no crash")
    }

    /// The draggable column widths.
    static func widthChecks() {
        let defaults = UserDefaults(suiteName: "earendel-widths-check-\(UUID().uuidString)")!
        let widths = PaneWidths(defaults: defaults)
        expect(widths.sidebar == 260 && widths.panel == 320, "defaults: the panel at its minimum, the narrowest usable (final26, 2026-12-01)")
        widths.sidebar = 333
        widths.panel = 1_000
        expect(PaneWidths(defaults: defaults).sidebar == 333 && PaneWidths(defaults: defaults).panel == 760, "saved, within range")
        widths.sidebar = 10
        expect(widths.sidebar == 200, "the sidebar keeps its minimum")
        widths.sidebar = .nan
        expect(widths.sidebar == 200, "a broken value reads as the minimum")
        var fit = PaneWidths.fit(sidebar: 300, panel: 400, window: 1400)
        expect(fit == (300, 400), "room for all: \(fit)")
        fit = PaneWidths.fit(sidebar: 300, panel: 400, window: 1000)
        expect(fit == (300, 320), "the panel gives way first: \(fit)")
        fit = PaneWidths.fit(sidebar: 300, panel: 400, window: 900)
        expect(fit == (200, 320), "then the sidebar, neither below its minimum: \(fit)")
        expect(PaneWidths.covered(sidebar: 300, panel: 400, window: 900) == 0, "all fits: nothing covered")
        fit = PaneWidths.fit(sidebar: 300, panel: 400, window: 800)
        expect(fit == (200, 320), "when even the minimums do not fit, the panel keeps its minimum: \(fit)")
        expect(PaneWidths.covered(sidebar: 300, panel: 400, window: 800) == 100, "and covers the chat's 100 pt short")
        expect(PaneWidths.covered(sidebar: 300, panel: nil, window: 500) == 0, "a closed panel covers nothing")
        expect(PaneWidths.fit(sidebar: nil, panel: 400, window: 700) == (0, 320), "without the sidebar the panel still fits")
        fit = PaneWidths.fit(sidebar: nil, panel: 400, window: 700)
        expect(fit == (0, 320), "a closed sidebar takes nothing: \(fit)")
        fit = PaneWidths.fit(sidebar: 260, panel: nil, window: 600)
        expect(fit == (220, 0), "a closed panel takes nothing: \(fit)")
        expect(PaneWidths.dragSidebar(to: 900, panel: 340, window: 1200) == 420, "drag stops at the maximum")
        expect(PaneWidths.dragSidebar(to: 400, panel: 500, window: 1200) == 320, "drag stops where the chat would get too narrow")
        expect(PaneWidths.dragPanel(to: 120, sidebar: 260, window: 1200) == 320, "the panel keeps its minimum")
        expect(PaneWidths.dragPanel(to: 700, sidebar: 260, window: 900) == 320, "a window too narrow: the minimum, never less")
        expect(PaneWidths.dragPanel(to: 700, sidebar: 260, window: 1200) == 560, "the panel leaves the chat its minimum")
    }

    /// A saved frame larger than the screen comes back inside it (final22: 1646 pt on 1280).
    static func frameChecks() {
        let screen = CGRect(x: 0, y: 25, width: 1280, height: 775)
        let minimum = CGSize(width: 760, height: 650)
        var fitted = fitWindowFrame(CGRect(x: 120, y: 40, width: 1646, height: 900), visible: screen, minimum: minimum)
        expect(fitted == CGRect(x: 0, y: 25, width: 1280, height: 775), "too large: shrinks into the screen: \(fitted)")
        fitted = fitWindowFrame(CGRect(x: 900, y: 500, width: 1000, height: 700), visible: screen, minimum: minimum)
        expect(fitted == CGRect(x: 280, y: 100, width: 1000, height: 700), "off the edge: moves in, keeps its size: \(fitted)")
        let inside = CGRect(x: 100, y: 60, width: 1100, height: 700)
        expect(fitWindowFrame(inside, visible: screen, minimum: minimum) == inside, "a frame that fits stays as it is")
        fitted = fitWindowFrame(CGRect(x: 3000, y: 2000, width: 1646, height: 900), visible: screen, minimum: minimum)
        expect(screen.contains(fitted) && fitted.width == 1280, "a frame on a screen that is gone comes back: \(fitted)")
        fitted = fitWindowFrame(CGRect(x: 0, y: 0, width: 400, height: 300), visible: screen, minimum: minimum)
        expect(fitted.width == 760 && fitted.height == 650, "never below the minimum: \(fitted)")
        expect(fitWindowFrame(inside, visible: nil, minimum: minimum) == inside, "no screen known: unchanged")
        // final26: after a clean reset the windows opened on the other display, above the laptop's
        // (y beyond its top), where the person was not looking. A window opens centred on the screen
        // the person is on: the one holding the window in use, else the pointer's.
        let laptop = (frame: CGRect(x: 0, y: 0, width: 1512, height: 982), visible: CGRect(x: 0, y: 0, width: 1512, height: 949))
        let studio = (frame: CGRect(x: -200, y: 982, width: 2560, height: 1440), visible: CGRect(x: -200, y: 982, width: 2560, height: 1415))
        let screens = [studio, laptop]
        var placed = placeWindow(size: CGSize(width: 1100, height: 760), minimum: minimum, screens: screens, using: nil, pointer: CGPoint(x: 700, y: 400))
        expect(laptop.visible.contains(placed) && abs(placed.midX - laptop.visible.midX) < 1, "first window: on the pointer's screen, centred: \(placed)")
        placed = placeWindow(size: CGSize(width: 1100, height: 760), minimum: minimum, screens: screens, using: CGRect(x: 300, y: 100, width: 900, height: 700), pointer: CGPoint(x: 900, y: 1500))
        expect(laptop.visible.contains(placed), "a panel: on the screen of the window in use, not the pointer's: \(placed)")
        placed = placeWindow(size: CGSize(width: 1646, height: 1200), minimum: minimum, screens: screens, using: nil, pointer: CGPoint(x: 10, y: 10))
        expect(laptop.visible.contains(placed) && placed.width == 1512, "larger than the screen: fitted into it: \(placed)")
        placed = placeWindow(size: CGSize(width: 600, height: 400), minimum: CGSize(width: 0, height: 0), screens: screens, using: nil, pointer: CGPoint(x: 5000, y: 5000))
        expect(studio.visible.contains(placed), "pointer nowhere known: the first screen (the menu bar's): \(placed)")
    }

    /// The bottom terminal (layout Sviluppo): its height and its switches.
    static func terminalChecks() {
        let defaults = UserDefaults(suiteName: "earendel-terminal-check-\(UUID().uuidString)")!
        let widths = PaneWidths(defaults: defaults)
        expect(widths.terminal == 220, "default height")
        widths.terminal = 2_000
        expect(widths.terminal == 640, "never above its maximum")
        expect(PaneWidths.fitTerminal(220, room: 800) == 220, "room for it")
        expect(PaneWidths.fitTerminal(640, room: 700) == 280, "the columns keep 420: \(PaneWidths.fitTerminal(640, room: 700))")
        expect(PaneWidths.fitTerminal(220, room: 500) == 0, "no room even for its minimum: closed")
        expect(PaneWidths.dragTerminal(to: 50, room: 800) == 120 && PaneWidths.dragTerminal(to: 700, room: 800) == 380, "drag limits")
        let prefs = WorkspacePrefs(defaults: defaults)
        expect(!prefs.terminalBottom && prefs.terminalShown, "the terminal starts in the panel; shown when moved down")
        prefs.terminalBottom = true
        prefs.terminalShown = false
        expect(WorkspacePrefs(defaults: defaults).terminalBottom && !WorkspacePrefs(defaults: defaults).terminalShown, "saved")
    }
}
