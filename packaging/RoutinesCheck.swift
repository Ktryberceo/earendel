import Cocoa

/// Checks of the Routine page (RoutinesView.swift): reading the host's routines, the Italian
/// wording, AA contrast in light and dark, and the layout of the list, the empty state and the
/// editor (tests/test_routines_swift.py compiles and runs it). With a directory argument it also
/// writes routines-{list,editor,empty}-{light,dark}.png there. No app, no network.
@main
enum RoutinesCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    static func descendants(_ view: NSView) -> [NSView] { view.subviews + view.subviews.flatMap(descendants) }

    static func luminance(_ color: NSColor) -> Double {
        let c = color.usingColorSpace(.sRGB)!
        func channel(_ v: CGFloat) -> Double { let v = Double(v); return v <= 0.03928 ? v / 12.92 : pow((v + 0.055) / 1.055, 2.4) }
        return 0.2126 * channel(c.redComponent) + 0.7152 * channel(c.greenComponent) + 0.0722 * channel(c.blueComponent)
    }

    static func contrast(_ a: NSColor, _ b: NSColor) -> Double {
        let (x, y) = (luminance(a), luminance(b))
        return (max(x, y) + 0.05) / (min(x, y) + 0.05)
    }

    static func over(_ top: NSColor, _ base: NSColor) -> NSColor {
        let t = top.usingColorSpace(.sRGB)!, b = base.usingColorSpace(.sRGB)!
        let a = t.alphaComponent
        return NSColor(srgbRed: t.redComponent * a + b.redComponent * (1 - a), green: t.greenComponent * a + b.greenComponent * (1 - a),
                       blue: t.blueComponent * a + b.blueComponent * (1 - a), alpha: 1)
    }

    static var rome: Calendar = {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "Europe/Rome")!
        return calendar
    }()

    static func at(_ y: Int, _ mo: Int, _ d: Int, _ h: Int, _ mi: Int) -> Double {
        rome.date(from: DateComponents(year: y, month: mo, day: d, hour: h, minute: mi))!.timeIntervalSince1970
    }

    static func sample(_ id: String, _ name: String, schedule: [String: Any], text: String, enabled: Bool = true, next: Double?,
                       last: [String: Any]?, history: Int = 0, pending: Bool = false) -> [String: Any] {
        var row: [String: Any] = ["id": id, "name": name, "request": "Esegui i test del progetto e correggi quello che fallisce.",
                                  "project_id": "progetto-aaaaaaaaaaaa", "schedule": schedule, "schedule_text": text, "enabled": enabled,
                                  "created": at(2026, 10, 1, 8, 0), "next_run": next ?? NSNull(), "last_run": last ?? NSNull(),
                                  "history": Array(repeating: last ?? [:], count: last == nil ? 0 : history)]
        if pending { row["pending"] = ["due": at(2026, 10, 30, 9, 0), "manual": true] }
        return row
    }

    static func main() {
        _ = NSApplication.shared
        let now = Date(timeIntervalSince1970: at(2026, 10, 30, 10, 15))

        // Reading the host's JSON.
        let verified: [String: Any] = ["due": at(2026, 10, 30, 8, 0), "started": at(2026, 10, 30, 8, 0), "manual": false, "late": false,
                                       "session_id": "chat-1", "outcome": "verified", "finished": at(2026, 10, 30, 8, 20)]
        let late: [String: Any] = ["due": at(2026, 10, 29, 18, 0), "started": at(2026, 10, 29, 21, 5), "manual": false, "late": true,
                                   "session_id": "chat-2", "outcome": "reserved"]
        let rows = [
            sample("routine-a", "Test di ogni mattina", schedule: ["kind": "weekdays", "time": "08:00"], text: "Dal lunedì al venerdì alle 08:00",
                   next: at(2026, 11, 2, 8, 0), last: verified, history: 4),
            sample("routine-b", "Controllo del venerdì", schedule: ["kind": "weekly", "weekday": 4, "time": "18:00"], text: "Ogni venerdì alle 18:00",
                   enabled: false, next: nil, last: late, history: 1),
            sample("routine-c", "Dipendenze", schedule: ["kind": "hours", "hours": 6], text: "Ogni 6 ore", next: at(2026, 10, 30, 14, 0), last: nil),
        ]
        let items = rows.compactMap(RoutineItem.init)
        expect(items.count == 3, "three routines read: \(items.count)")
        expect(items[0].frequency == .weekdays(minute: 480), "weekdays read")
        expect(items[1].frequency == .weekly(weekday: 4, minute: 1080) && !items[1].enabled, "weekly, paused")
        expect(items[0].lastRun?.outcome == "verified" && items[0].history.count == 4, "last run and history")
        for value in [RoutineFrequency.daily(minute: 545), .weekdays(minute: 0), .weekly(weekday: 6, minute: 1439), .hours(168)] {
            expect(RoutineFrequency(value.json) == value, "frequency round trip \(value)")
        }
        expect(RoutineFrequency(["kind": "weekly", "weekday": 7, "time": "10:00"]) == nil, "weekday 7 refused")
        expect(RoutineItem(["id": "x"]) == nil, "incomplete routine refused")

        // Wording.
        expect(RoutineText.when(at(2026, 10, 30, 18, 0), now: now, calendar: rome) == "oggi alle 18:00", "today")
        expect(RoutineText.when(at(2026, 10, 31, 9, 5), now: now, calendar: rome) == "domani alle 09:05", "tomorrow")
        expect(RoutineText.when(at(2026, 10, 29, 21, 5), now: now, calendar: rome) == "ieri alle 21:05", "yesterday")
        let monday = RoutineText.when(at(2026, 11, 2, 8, 0), now: now, calendar: rome)
        expect(monday == "lunedì 2 novembre alle 08:00", "a later day: \(monday)")
        expect(RoutineText.when(at(2027, 1, 4, 8, 0), now: now, calendar: rome) == "lunedì 4 gennaio 2027 alle 08:00", "another year")
        let lateLine = RoutineText.run(items[1].lastRun!, now: now, calendar: rome)
        expect(lateLine == "Consegnato con riserve · ieri alle 21:05 · in ritardo", "late run: \(lateLine)")
        for code in ["running", "verified", "reserved", "delivered", "answered", "failed", "stopped", "not_started", "unchanged"] {
            expect(RoutineText.outcome(code) != "Sconosciuto", "outcome \(code) has words")
        }
        expect(RoutineText.failure("invalid_routine_name").hasPrefix("Scrivi un nome"), "failure wording")

        // The unseen run page stays on the local chat.
        for allowed in ["http://127.0.0.1:47321/", "http://127.0.0.1:47321/c/abc-1?x=1", "about:blank"] {
            expect(routineNavigationAllowed(URL(string: allowed)), "allowed \(allowed)")
        }
        for refused in ["https://127.0.0.1:47321/", "http://127.0.0.1:47322/", "http://localhost:47321/", "http://example.com/",
                        "http://u:p@127.0.0.1:47321/", "file:///etc/passwd", "data:text/html,x"] {
            expect(!routineNavigationAllowed(URL(string: refused)), "refused \(refused)")
        }
        expect(!routineNavigationAllowed(nil), "no URL refused")

        // work-swift-app-2: the run page's address becomes /c/<id> only after the answer (live final27,
        // routines/http.rs), so the old 90 s before it marked a slow model's run as not started. The
        // chat is now read from the page's completion request, and before it the run follows the host.
        let wait = { (failed: Bool, starting: String??, age: Double, nudged: Bool) in
            routineStartStep(pageFailed: failed, starting: starting, routine: "routine-a", age: age, nudged: nudged)
        }
        expect(wait(false, .some("routine-a"), 10, false) == .wait, "the host still waits for this run: wait")
        expect(wait(false, .some("routine-a"), 600, true) == .wait, "however long the page takes, no clock fails it")
        expect(wait(false, .some("routine-a"), 26, false) == .nudge, "one nudge after 25 s, if the page has not sent")
        expect(wait(false, nil, 900, true) == .wait, "the host did not answer: nothing is decided")
        expect(wait(false, .some(nil), 30, true) == .close, "the host no longer waits for it (it recorded why): the page closes")
        expect(wait(false, .some("routine-b"), 30, true) == .close, "another run is starting: this one is over")
        expect(wait(true, .some("routine-a"), 3, false) == .fail, "the page could not load: failed at once, with the host told")
        expect(routineStartStep(pageFailed: false, starting: .some("routine-a"), routine: "", age: 30, nudged: true) == .wait,
               "a claim without its routine id is never closed for another id")
        expect(routineStartStep(pageFailed: false, starting: .some(nil), routine: "", age: 30, nudged: true) == .close, "but closed when nothing starts")
        expect(routineLoadFailed(NSError(domain: NSURLErrorDomain, code: NSURLErrorCannotConnectToHost)), "the host refused the page: failed")
        expect(!routineLoadFailed(NSError(domain: NSURLErrorDomain, code: NSURLErrorCancelled)), "a cancelled load is not a failure")
        expect(!routineLoadFailed(NSError(domain: "WebKitErrorDomain", code: 102)), "a navigation the page's policy refused is not the run failing")
        expect(routineChatID(in: #"{"chat_id": "0f0e0d0c-0b0a-4908-8706-050403020100", "messages": []}"#) == "0f0e0d0c-0b0a-4908-8706-050403020100",
               "the chat id of the completion request")
        expect(routineChatID(in: #"{"chat_id": "local:abc"}"#) == nil && routineChatID(in: #"{"messages": []}"#) == nil
               && routineChatID(in: "not json") == nil, "a temporary or missing chat is not a run's chat")
        for part in ["/chat/completions", "messageHandlers.\(RoutineRunner.chatMessage)", "postMessage", "init.body"] {
            expect(RoutineRunner.chatScript.contains(part), "the page reports its completion request: \(part)")
        }

        // AA in both appearances: text on the page and on a card, and on filled buttons.
        for name in [NSAppearance.Name.aqua, .darkAqua] {
            let appearance = NSAppearance(named: name)!
            let page = RoutinePalette.page.resolved(for: appearance)
            let card = over(RoutinePalette.card.resolved(for: appearance), page)
            for (label, color) in [("text", RoutinePalette.text), ("quiet", RoutinePalette.quiet), ("accent", RoutinePalette.accent)] {
                for (surface, base) in [("page", page), ("card", card)] {
                    let ink = over(color.resolved(for: appearance), base)
                    let ratio = contrast(ink, base)
                    expect(ratio >= 4.5, "\(label) on \(surface) in \(name.rawValue): \(String(format: "%.2f", ratio))")
                }
            }
            let field = RoutinePalette.field.resolved(for: appearance)
            expect(contrast(RoutinePalette.text.resolved(for: appearance), field) >= 4.5, "text in fields in \(name.rawValue)")
            let fill = EarendelPalette.fill.resolved(for: appearance)
            expect(contrast(RoutinePalette.onFill.resolved(for: appearance), fill) >= 4.5, "filled button text in \(name.rawValue)")
        }
        // Only the logo's colours as surfaces: Paper in light, Night in dark.
        expect(RoutinePalette.page.resolved(for: NSAppearance(named: .aqua)!) == EarendelPalette.paper.usingColorSpace(.sRGB)!, "light page is Paper")
        expect(RoutinePalette.page.resolved(for: NSAppearance(named: .darkAqua)!) == EarendelPalette.night.usingColorSpace(.sRGB)!, "dark page is Night")

        // Layout.
        let page = RoutinesView(frame: .zero)
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 900, height: 720), styleMask: [.titled, .fullSizeContentView],
                              backing: .buffered, defer: false)
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        let root = NSView()
        window.contentView = root
        root.addSubview(page)
        NSLayoutConstraint.activate([
            page.topAnchor.constraint(equalTo: root.topAnchor), page.bottomAnchor.constraint(equalTo: root.bottomAnchor),
            page.leadingAnchor.constraint(equalTo: root.leadingAnchor), page.trailingAnchor.constraint(equalTo: root.trailingAnchor),
        ])
        let projects = [(id: "progetto-aaaaaaaaaaaa", name: "itoa (Rust)"), (id: "progetto-bbbbbbbbbbbb", name: "Spese di casa")]

        func visible(_ id: String) -> Bool {
            descendants(page).first { $0.accessibilityIdentifier() == id }.map { !$0.isHiddenOrHasHiddenAncestor } ?? false
        }
        func cards() -> [RoutineCardView] { descendants(page).compactMap { $0 as? RoutineCardView } }

        // Final22: the first visit said "Nessuna routine" before the host had answered.
        root.layoutSubtreeIfNeeded()
        expect(!visible("routines-empty") && !page.loaded, "no empty state before the host's first answer")
        expect(descendants(page).compactMap { $0 as? NSTextField }.contains { $0.stringValue == RoutinesView.loadingText && !$0.isHiddenOrHasHiddenAncestor },
               "the page says it is loading")
        page.show(routines: [], projects: projects, running: nil, now: now)
        root.layoutSubtreeIfNeeded()
        expect(visible("routines-empty") && cards().isEmpty, "empty state shown with no routines")

        page.show(routines: items, projects: projects, running: "routine-c", now: now)
        root.layoutSubtreeIfNeeded()
        expect(!visible("routines-empty"), "empty state hidden with routines")
        let shown = cards()
        expect(shown.count == 3, "three cards: \(shown.count)")
        let frames = shown.map { $0.convert($0.bounds, to: root) }
        for i in 0..<frames.count { for j in (i + 1)..<frames.count { expect(!frames[i].intersects(frames[j]), "cards \(i) and \(j) overlap") } }
        expect(frames.allSatisfy { $0.width > 600 && $0.height > 100 }, "cards are wide and tall: \(frames)")
        for card in shown {
            for button in [card.runNow, card.pause, card.edit, card.remove] {
                let f = button.convert(button.bounds, to: card)
                expect(card.bounds.contains(f) && f.width > 40, "\(button.title) inside its card: \(f)")
            }
        }
        expect(shown[1].pause.title == "Riprendi", "a paused routine offers Riprendi")
        expect(!shown[2].runNow.isEnabled, "a running routine cannot be run again")
        let next = descendants(shown[0]).compactMap { $0 as? NSTextField }.first { $0.accessibilityIdentifier() == "routine-next" }
        expect(next?.stringValue == "Prossima: lunedì 2 novembre alle 08:00", "next run shown: \(next?.stringValue ?? "-")")
        let lastText = descendants(shown[1]).compactMap { $0 as? NSTextField }.first { $0.accessibilityIdentifier() == "routine-last" }
        expect(lastText?.stringValue.contains("in ritardo") == true, "late shown: \(lastText?.stringValue ?? "-")")
        let projectShown = descendants(shown[0]).compactMap { $0 as? NSTextField }.contains { $0.stringValue.contains("itoa (Rust)") }
        expect(projectShown, "the project's name, not its id")

        func render(_ name: String) {
            guard CommandLine.arguments.count > 1 else { return }
            let directory = URL(fileURLWithPath: CommandLine.arguments[1])
            for (mode, appearance) in [("light", NSAppearance.Name.aqua), ("dark", .darkAqua)] {
                window.appearance = NSAppearance(named: appearance)
                root.layoutSubtreeIfNeeded()
                descendants(root).forEach { $0.needsDisplay = true; $0.needsLayout = true }
                page.needsDisplay = true
                root.layoutSubtreeIfNeeded()
                root.displayIfNeeded()
                let rep = root.bitmapImageRepForCachingDisplay(in: root.bounds)!
                root.cacheDisplay(in: root.bounds, to: rep)
                try! rep.representation(using: .png, properties: [:])!.write(to: directory.appendingPathComponent("routines-\(name)-\(mode).png"))
            }
        }
        render("list")

        // The editor: weekly shows the day, every-N-hours hides the time.
        page.openEditor(items[1])
        root.layoutSubtreeIfNeeded()
        expect(!page.editor.isHidden && cards().allSatisfy { $0.isHiddenOrHasHiddenAncestor }, "editor replaces the list")
        // Every menu of the form has a name for VoiceOver (final27: Progetto and Frequenza had none).
        for (menu, name) in [(page.editor.project, "Progetto"), (page.editor.frequency, "Frequenza"), (page.editor.weekday, "Giorno")] {
            expect(menu.accessibilityLabel() == name, "\(name) menu named: \(menu.accessibilityLabel() ?? "nil")")
        }
        expect(page.editor.heading.stringValue == "Modifica routine" && page.editor.name.stringValue == "Controllo del venerdì", "editor filled")
        expect(page.editor.value == .weekly(weekday: 4, minute: 1080), "editor reads back the schedule: \(page.editor.value)")
        expect(!page.editor.project.isEnabled, "a routine stays on its project")
        page.editor.set(.hours(6))
        expect(page.editor.time.isHiddenOrHasHiddenAncestor && !page.editor.hours.isHiddenOrHasHiddenAncestor, "hours mode")
        // B-043: 200 and Invio scheduled «Ogni 168 ore» while the field still read 200.
        for (typed, kept) in [("200", 168), ("0", 1), ("12", 12)] {
            page.editor.hours.stringValue = typed
            _ = page.editor.hours.sendAction(page.editor.hours.action, to: page.editor.hours.target)
            expect(page.editor.hours.integerValue == kept && page.editor.value == .hours(kept) && page.editor.hoursStepper.integerValue == kept,
                   "typed \(typed): field \(page.editor.hours.stringValue), schedule \(page.editor.value)")
        }
        page.editor.set(.daily(minute: 9 * 60))
        expect(page.editor.time.stringValue == "09:00", "24-hour time: \(page.editor.time.stringValue)")
        for (typed, minute) in [("8:30", 510), ("18.05", 1085), ("7", 420), ("23:59", 1439)] {
            expect(routineMinute(typed) == minute, "time \(typed)")
        }
        for typed in ["24:00", "9:60", "nove", "", "9:5:1", "123"] { expect(routineMinute(typed) == nil, "refused time \(typed)") }
        page.editor.time.stringValue = "25:00"
        expect(!page.editor.timeValid, "an impossible time is not saved")
        page.editor.set(.weekly(weekday: 4, minute: 1080))
        page.editor.preview.stringValue = "Ogni venerdì alle 18:00. Prossima esecuzione: oggi alle 18:00."
        page.editor.showError(nil)
        page.closeEditorNow()
        page.openEditor(nil)
        expect(page.editor.heading.stringValue == "Nuova routine" && page.editor.project.isEnabled, "new routine: project to choose")
        page.editor.name.stringValue = "Test di ogni mattina"
        page.editor.request.string = "Esegui i test del progetto e correggi quello che fallisce."
        page.editor.set(.weekdays(minute: 480))
        page.editor.preview.stringValue = "Dal lunedì al venerdì alle 08:00. Prossima esecuzione: lunedì 2 novembre alle 08:00."
        root.layoutSubtreeIfNeeded()
        let form = page.editor.convert(page.editor.bounds, to: root)
        expect(root.bounds.contains(form), "editor fits the window: \(form)")
        render("editor")
        page.closeEditorNow()
        page.show(routines: [], projects: projects, running: nil, now: now)
        render("empty")
        // After Salva the saved routine is on the page at once (final17: "Nessuna routine" until the
        // page changed), replacing the one with its id or added.
        let added = sample("routine-d", "Nuova", schedule: ["kind": "hours", "hours": 2], text: "Ogni 2 ore", next: at(2026, 10, 30, 14, 0), last: nil)
        let afterCreate = routinesAfterSave([], saved: RoutineItem(added))
        expect(afterCreate.map(\.id) == ["routine-d"], "the new routine shows: \(afterCreate.map(\.id))")
        var renamed = rows[2]
        renamed["name"] = "Dipendenze ogni 6 ore"
        let afterEdit = routinesAfterSave(items, saved: RoutineItem(renamed))
        expect(afterEdit.count == 3 && afterEdit[2].name == "Dipendenze ogni 6 ore", "an edit replaces its routine")
        expect(routinesAfterSave(items, saved: nil) == items, "no routine in the answer: the list stays")
        let saving = RoutinesView(frame: NSRect(x: 0, y: 0, width: 900, height: 700))
        saving.show(routines: afterCreate, projects: [], running: nil)
        expect(saving.items.count == 1, "the page holds the saved routine")
        // Typing a time updates the preview (final17: it stayed "alle 09:00").
        let typing = RoutineEditorView(frame: .zero)
        var previewed: RoutineFrequency?
        typing.onPreview = { previewed = $0 }
        typing.time.stringValue = "07:30"
        typing.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: typing.time))
        expect(previewed == .daily(minute: 450), "the preview follows the typed time: \(String(describing: previewed))")
        // The list is never an earlier, cached answer (final17: not updated after Metti in pausa).
        expect(!RoutinesClient().cachesAnswers, "the routines client keeps no cache")
        // Live pass 4: after an action the cards changed only once /earendel/projects had answered. The
        // routines are asked for at once; the project names follow when they come.
        let controller = RoutinesController()
        var waiting: (([(id: String, name: String)]) -> Void)?
        controller.loadProjects = { done in waiting = done }
        controller.reload()
        RunLoop.main.run(until: Date().addingTimeInterval(0.3))
        expect(controller.view.statusText == "Accedi alla chat per vedere le routine.", "the list is asked for before the projects answer: «\(controller.view.statusText)»")
        expect(waiting != nil, "the projects are still asked for")
        // The request is sent as typed: no smart substitutions (final20: "--" became "—").
        let field = RoutineEditorView(frame: .zero).request
        expect(!field.isAutomaticQuoteSubstitutionEnabled && !field.isAutomaticDashSubstitutionEnabled
               && !field.isAutomaticTextReplacementEnabled && !field.isAutomaticSpellingCorrectionEnabled, "no smart substitutions in the request")
        // Hermes study, point 7. Ready-made routines for work: each one fills the editor.
        expect((5...6).contains(RoutineTemplate.all.count), "5-6 templates: \(RoutineTemplate.all.count)")
        expect(Set(RoutineTemplate.all.map(\.name)).count == RoutineTemplate.all.count, "template names are unique")
        expect(RoutineTemplate.all.contains { $0.monitor != nil }, "one template watches a command")
        let templated = RoutineEditorView(frame: .zero)
        templated.load(nil, projects: projects)
        expect(templated.templates.numberOfItems == RoutineTemplate.all.count + 1, "the menu lists the templates")
        let watching = RoutineTemplate.all.first { $0.monitor != nil }!
        templated.apply(watching)
        expect(templated.name.stringValue == watching.name && templated.request.string == watching.request
               && templated.value == watching.frequency && templated.monitor.stringValue == watching.monitor, "a template fills the editor")
        templated.notes.string = "Ignora i test lenti."
        let body = templated.body()
        expect(body["notes"] as? String == "Ignora i test lenti." && body["monitor_command"] as? String == watching.monitor, "notes and monitor saved: \(body)")
        templated.monitor.stringValue = "  "
        expect(templated.body()["monitor_command"] as? String == "", "an empty monitor clears it")
        // The routine's notepad, its monitor and the invitation to pause, read and shown.
        var failing = rows[0]
        failing["notes"] = "Ignora i test lenti."
        failing["monitor"] = ["command": "python3 -m unittest", "hash": "x", "output": "OK"]
        failing["failures_in_row"] = 3
        failing["suggest_pause"] = true
        failing["last_run"] = ["due": at(2026, 10, 30, 8, 0), "started": at(2026, 10, 30, 8, 0), "manual": false, "late": false, "outcome": "failed"]
        let failingItem = RoutineItem(failing)!
        expect(failingItem.notes == "Ignora i test lenti." && failingItem.monitorCommand == "python3 -m unittest" && failingItem.suggestPause, "new fields read")
        let failingCard = RoutineCardView(failingItem, project: "itoa (Rust)", running: false, now: now)
        let invite = descendants(failingCard).compactMap { $0 as? NSTextField }.first { $0.accessibilityIdentifier() == "routine-suggest-pause" }
        expect(invite?.stringValue == "Non è riuscita 3 volte di fila: vuoi metterla in pausa?", "pause invitation: \(invite?.stringValue ?? "-")")
        let watched = descendants(failingCard).compactMap { $0 as? NSTextField }.contains { $0.stringValue == "Controlla: python3 -m unittest" }
        expect(watched, "the monitor's command on the card")
        expect(RoutineText.outcome("unchanged") == "Nessun cambiamento", "unchanged outcome")
        expect(RoutineText.detail("baseline") == "prima lettura salvata", "baseline detail")
        expect(RoutineText.detail("monitor_failed: timeout") == "il comando di controllo non ha risposto (timeout)", "monitor failure detail")
        expect(RoutineText.detail("expired") == "la richiesta è scaduta senza una risposta", "an expired chat turn is said (final26 read «Risposto in chat»)")
        expect(RoutineText.failure("invalid_monitor_command").hasPrefix("Il comando di controllo"), "monitor failure wording")
        // The editor with every field still fits the window.
        page.openEditor(nil)
        page.editor.apply(watching)
        root.layoutSubtreeIfNeeded()
        let full = page.editor.convert(page.editor.bounds, to: root)
        expect(root.bounds.contains(full), "editor with templates, notes and monitor fits: \(full)")
        page.closeEditorNow()
        // The cards follow a run until it ends (final20: "In coda" after the end).
        expect(routinesNeedWatch(items, running: "routine-a", starting: nil), "a running routine is watched")
        expect(routinesNeedWatch([], running: nil, starting: "routine-b"), "a starting one too")
        var runningRow = rows[2]
        runningRow["last_run"] = ["due": at(2026, 10, 30, 8, 0), "started": at(2026, 10, 30, 8, 0), "manual": false, "late": false, "outcome": "running"]
        expect(routinesNeedWatch([RoutineItem(runningRow)!], running: nil, starting: nil), "a last run still running is watched")
        expect(!routinesNeedWatch(items, running: nil, starting: nil), "nothing under way: no more looks")
        print("PASS")
    }
}
