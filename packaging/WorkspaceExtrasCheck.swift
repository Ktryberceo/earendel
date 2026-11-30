import Cocoa

/// Avatars, Impostazioni, Memoria and Terminale without the app (tests/test_workspace_extras.py
/// compiles and runs it): the account folder and journals in a temporary folder laid out as the host
/// writes them, the avatars drawn and measured, the settings window driven through its controls, and
/// the two pages fed with states. Set EARENDEL_EXTRAS_RENDER to a directory to also get PNGs of the
/// avatars, the settings window and the pages, light and dark. No app launch, no host, no network.
@main
enum WorkspaceExtrasCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    static func luminance(_ color: NSColor) -> CGFloat {
        let c = color.usingColorSpace(.sRGB)!
        func channel(_ v: CGFloat) -> CGFloat { v <= 0.03928 ? v / 12.92 : pow((v + 0.055) / 1.055, 2.4) }
        return 0.2126 * channel(c.redComponent) + 0.7152 * channel(c.greenComponent) + 0.0722 * channel(c.blueComponent)
    }

    static func contrast(_ a: NSColor, _ b: NSColor) -> CGFloat {
        let (x, y) = (luminance(a), luminance(b))
        return (max(x, y) + 0.05) / (min(x, y) + 0.05)
    }

    /// The colour of `image` at (x, y) from the top-left, in a bitmap of `side` pixels.
    static func pixel(_ image: NSImage, _ x: Int, _ y: Int, side: Int = 64) -> NSColor {
        let bitmap = NSBitmapImageRep(data: squarePNG(image, side: side)!)!
        return bitmap.colorAt(x: x, y: y)!.usingColorSpace(.sRGB)!
    }

    static func near(_ a: NSColor, _ b: NSColor) -> Bool {
        let (p, q) = (a.usingColorSpace(.sRGB)!, b.usingColorSpace(.sRGB)!)
        return abs(p.redComponent - q.redComponent) < 0.08 && abs(p.greenComponent - q.greenComponent) < 0.08
            && abs(p.blueComponent - q.blueComponent) < 0.08 && p.alphaComponent > 0.9
    }

    static func write(_ text: String, _ url: URL) {
        try? FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try! text.write(to: url, atomically: true, encoding: .utf8)
    }

    static func render(_ view: NSView, _ name: String, into folder: String?) {
        guard let folder else { return }
        view.layoutSubtreeIfNeeded()
        guard let rep = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return }
        view.cacheDisplay(in: view.bounds, to: rep)
        try? rep.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: folder).appendingPathComponent(name + ".png"))
    }

    static func main() {
        _ = NSApplication.shared
        let renders = ProcessInfo.processInfo.environment["EARENDEL_EXTRAS_RENDER"]
        let temp = FileManager.default.temporaryDirectory.appendingPathComponent("earendel-extras-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: temp) }

        // The account folder is the host's: sha256(user id)[:24] (workspace.rs).
        let account = WorkspaceLocal.accountFolder(userID: "user-1", root: temp)!
        expect(account.lastPathComponent == "c6c289e49e9c05b214586038", "account folder \(account.lastPathComponent)")
        expect(WorkspaceLocal.accountFolder(userID: "", root: temp) == nil, "no user, no folder")

        // The journals live in the account's project folders (the composer's file list comes from
        // the host's /earendel/chat-files instead: test_composer_references.cjs).
        let project = account.appendingPathComponent("progetto-1")

        // The journal: a finished command with its output, then one still running; a torn last line.
        let journal = project.appendingPathComponent(".earendel/journal/20261030T101500123Z-1a2b3c4d.jsonl")
        write("""
        {"v":1,"seq":1,"t":"2026-10-30T10:15:00.123Z","kind":"job_start","job_id":"20261030T101500123Z-1a2b3c4d","crc":"0"}
        {"v":1,"seq":2,"t":"2026-10-30T10:15:00.124Z","kind":"request","text":"Somma le spese del CSV\\nGrazie","crc":"0"}
        {"v":1,"seq":3,"t":"2026-10-30T10:15:05.000Z","kind":"intent","call_id":"1.1","tool":"run_command","args":{"command":"python3 main.py"},"effect":"process","crc":"0"}
        {"v":1,"seq":4,"t":"2026-10-30T10:15:07.000Z","kind":"command","call_id":"1.1","stream":1,"line":"python3 main.py","cwd":".","backend":"sandbox","started":"2026-10-30T10:15:05.000Z","ended":"2026-10-30T10:15:07.500Z","exit_code":0,"ok":true,"timed_out":false,"cancelled":false,"stdout_bytes":2,"stderr_bytes":0,"stream_saved":true,"crc":"0"}
        {"v":1,"seq":5,"t":"2026-10-30T10:15:07.001Z","kind":"result","call_id":"1.1","ok":true,"crc":"0"}
        {"v":1,"seq":6,"t":"2026-10-30T10:15:08.000Z","kind":"intent","call_id":"2.1","tool":"read_file","args":{"path":"main.py"},"effect":"none","crc":"0"}
        {"v":1,"seq":7,"t":"2026-10-30T10:15:09.000Z","kind":"intent","call_id":"2.2","tool":"run_check","args":{"profile":"tests"},"effect":"process","crc":"0"}
        {"v":1,"seq":8,"t":"2026-10-30T10:15:09
        """, journal)
        write("$ python3 main.py\n1\n[exit 0]\n", project.appendingPathComponent(".earendel/journal/20261030T101500123Z-1a2b3c4d/streams/1.log"))
        expect(WorkspaceLocal.journals(account: account).map(\.lastPathComponent) == [journal.lastPathComponent], "the account's journals")
        let job = JournalReader.job(at: journal)!
        expect(JournalReader.parse(#"{"kind":"job_start","t":"2026-10-30T10:15:00.123Z","chat_id":"c9"}"#, jobID: "j", project: "p", streams: nil).chatID == "c9",
               "a job's chat, from job_start")
        expect(job.chatID == nil, "an older journal names no chat")
        for bad in ["x');alert(1);('", "../c/1", "", String(repeating: "a", count: 65), "a b"] {
            let row = #"{"kind":"job_start","chat_id":"# + String(data: try! JSONSerialization.data(withJSONObject: bad, options: [.fragmentsAllowed]), encoding: .utf8)! + "}"
            expect(JournalReader.parse(row, jobID: "j", project: "p", streams: nil).chatID == nil, "a chat id like \(bad) is dropped")
        }
        expect(job.project == "progetto-1" && job.request.hasPrefix("Somma le spese"), "job \(job.project) \(job.request)")
        expect(job.commands.count == 2, "a finished and a running command, reads left out: \(job.commands.map(\.line))")
        let done = job.commands[0], running = job.commands[1]
        expect(done.line == "python3 main.py" && done.exitCode == 0 && !done.running && done.stateText == "Uscita 0", "finished: \(done)")
        expect(done.stream?.lastPathComponent == "1.log" && JournalReader.output(done.stream!).contains("[exit 0]"), "its output")
        expect(running.running && running.line == "verifica tests" && running.stateText == "In corso", "running: \(running)")
        expect(terminalDuration(done, now: Date()) == "2 s", "duration \(terminalDuration(done, now: Date()))")
        let ended = JournalReader.parse(#"{"kind":"intent","call_id":"1.1","tool":"run_command","args":{"command":"make"},"effect":"process"}"# + "\n" +
                                        #"{"kind":"end","outcome":"cancelled"}"#, jobID: "j", project: "p", streams: nil)
        expect(ended.ended && ended.commands.isEmpty, "an ended job has nothing running")
        let timedOut = JournalReader.parse(#"{"kind":"command","call_id":"1.1","argv":["cargo","test"],"exit_code":null,"timed_out":true,"stream_saved":false}"#,
                                           jobID: "j", project: "p", streams: nil)
        expect(timedOut.commands.first?.line == "cargo test" && timedOut.commands.first?.stateText == "Tempo scaduto" && timedOut.commands.first?.stream == nil,
               "argv and timeout: \(String(describing: timedOut.commands.first))")

        // Avatars: Arc in Night with Ice marks, the person in Ice with Night letters, both AA.
        expect(avatarInitials(from: "Ada Rossi") == "AR" && avatarInitials(from: "arc") == "A" && avatarInitials(from: "") == "", "initials")
        expect(contrast(AvatarArt.night, AvatarArt.ice) >= 4.5, "letters on the person's avatar: \(contrast(AvatarArt.night, AvatarArt.ice))")
        for kind in ArcAvatar.allCases {
            let image = AvatarArt.arc(kind, side: 64)
            expect(pixel(image, 0, 0).alphaComponent < 0.05, "\(kind): round, the corner is clear")
            expect(near(pixel(image, 32, 4), AvatarArt.night) || near(pixel(image, 32, 4), AvatarArt.ice), "\(kind): a Night disc")
            var marks = 0
            for y in stride(from: 8, to: 56, by: 2) { for x in stride(from: 8, to: 56, by: 2) where near(pixel(image, x, y), AvatarArt.ice) { marks += 1 } }
            expect(marks > 20, "\(kind): Ice marks inside: \(marks)")
        }
        let circle = AvatarArt.arc(.circle, side: 64)
        expect(near(pixel(circle, 32, 15), AvatarArt.ice) && near(pixel(circle, 32, 50), AvatarArt.ice), "the symbol's two shapes, upper and lower")
        let defaults = UserDefaults(suiteName: "earendel-extras-\(UUID().uuidString)")!
        let prefs = AvatarPrefs(defaults: defaults, folder: temp.appendingPathComponent("support"))
        expect(prefs.arc == .circle && prefs.person == .initials && prefs.initials == "", "defaults: the Earendel circle, initials")
        prefs.name = "  Ada Rossi "
        expect(prefs.name == "Ada Rossi" && prefs.initials == "AR", "initials from the name")
        prefs.initials = "a.r.x"
        expect(prefs.initials == "AR", "typed initials, two letters: \(prefs.initials)")
        let person = AvatarArt.person(prefs, side: 64)
        expect(near(pixel(person, 6, 32), AvatarArt.ice) || near(pixel(person, 10, 32), AvatarArt.ice), "the person's avatar is Ice")
        let picture = NSImage(size: NSSize(width: 300, height: 200), flipped: false) { rect in
            NSColor.systemRed.setFill(); rect.fill(); return true
        }
        let source = temp.appendingPathComponent("foto.png")
        try! squarePNG(picture, side: 300)!.write(to: source)
        expect(prefs.savePersonImage(from: source) && prefs.person == .image, "a picked image becomes the avatar")
        expect(NSImage(contentsOf: prefs.imageURL)?.representations.first?.pixelsWide == 256, "saved as a 256 px square")
        expect(!near(pixel(AvatarArt.person(prefs, side: 64), 32, 32), AvatarArt.ice), "the image is drawn, not the initials")
        prefs.removePersonImage()
        expect(prefs.person == .initials && !FileManager.default.fileExists(atPath: prefs.imageURL.path), "removed: back to initials")
        expect(!prefs.savePersonImage(from: temp.appendingPathComponent("manca.png")) && prefs.person == .initials, "a file that does not open changes nothing")
        expect(avatarDataURL(circle)?.hasPrefix("data:image/png;base64,") == true, "a data URL for the chat page")

        // Impostazioni, driven through its controls; no grey title bar.
        let settings = SettingsWindowController(prefs: prefs, defaults: defaults)
        settings.anchorFrame = { nil }
        settings.screenFrame = { nil }
        let window = settings.window!
        expect(window.titlebarAppearsTransparent && window.styleMask.contains(.fullSizeContentView), "no grey title bar")
        expect(window.title == "Impostazioni", "title")
        var announced = 0
        let observer = NotificationCenter.default.addObserver(forName: AvatarPrefs.changed, object: nil, queue: nil) { _ in announced += 1 }
        settings.arcKind.selectedSegment = 1
        settings.arcKindChanged(nil)
        expect(prefs.arc == .particles && announced > 0, "Arc's avatar chosen and announced")
        settings.nameField.stringValue = "Ada Lovelace"
        settings.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: settings.nameField))
        settings.initialsField.stringValue = ""
        settings.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: settings.initialsField))
        expect(prefs.name == "Ada Lovelace" && prefs.initials == "AL", "name and initials: \(prefs.name) \(prefs.initials)")
        settings.pickImage = { done in done(source) }
        settings.personKind.selectedSegment = 1
        settings.personKindChanged(nil)
        expect(prefs.person == .image && settings.removeImage.isEnabled, "Immagine asks for a file and uses it")
        // Rimuovi asks first (SettingsKit): answered yes here.
        SettingsConfirm.answer = { _ in true }
        settings.remove(nil)
        SettingsConfirm.answer = nil
        expect(prefs.person == .initials && !settings.removeImage.isEnabled, "Rimuovi l’immagine")
        NotificationCenter.default.removeObserver(observer)
        for title in [settings.chooseImage.title, settings.removeImage.title] + PersonAvatar.allCases.map(\.title) + ArcAvatar.allCases.map(\.title) {
            expect(title.range(of: #"[A-Za-z]+ (image|avatar|name|choose|remove)"#, options: [.regularExpression, .caseInsensitive]) == nil, "Italian: \(title)")
        }
        for pair in CapabilitiesPalette.pairs {
            for name in [NSAppearance.Name.aqua, .darkAqua] {
                let look = NSAppearance(named: name)!
                let ratio = contrast(pair.1.resolved(for: look), pair.2.resolved(for: look))
                expect(ratio >= 4.5, "AA \(pair.0) \(name.rawValue): \(ratio)")
            }
        }

        // Memoria: the host's entries and proposals (personal_memory.rs), each change sent as the
        // host's contract says and the new view drawn; errors in Italian.
        let view: [String: Any] = [
            "entries": [["id": "m1", "text": "Vive a Roma.", "source": "page", "added_at": 1_793_350_000] as [String: Any],
                        ["id": "m2", "text": "Lavora in Rust.", "source": "chat", "added_at": 1_793_350_000] as [String: Any]],
            "pending": [["id": "p1", "text": "Preferisce risposte brevi.", "source": "proposal"] as [String: Any]],
            "used": 27, "limit": 1500, "entry_limit": 300, "cloud": false,
        ]
        let state = MemoryState(view)!
        expect(state.entries.map(\.id) == ["m1", "m2"] && state.pending.map(\.id) == ["p1"], "entries and proposals")
        expect(state.usageText == "27 di 1500 caratteri usati", state.usageText)
        expect(state.entries[1].originText.hasPrefix("Dalla chat") && state.pending[0].originText == "Proposta da Arc", "origins")
        expect(MemoryState(["text": "x"]) == nil, "a reply without entries is not a view")
        let memory = MemoryPageView()
        var sent: [(String, String, [String: Any]?)] = []
        memory.onSend = { sent.append(($0, $1, $2)) }
        expect(!memory.addButton.isEnabled && !memory.newEntry.isEnabled && !memory.cloud.isEnabled, "nothing to change while loading")
        expect(memory.cloud is SettingsSwitch && memory.addButton is SettingsButton && memory.newEntry is SettingsField, "Memoria: Impostazioni's own controls")
        memory.show(state)
        expect(memory.rows.map(\.entry.id) == ["p1", "m1", "m2"] && memory.rows[0].proposal, "proposals first, under Da confermare")
        expect(memory.rows[0].primary.title == "Conferma" && memory.rows[1].primary.title == "Modifica", "row actions")
        memory.newEntry.stringValue = "  Ha un gatto.  "
        memory.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: memory.newEntry))
        memory.addButton.performClick(nil)
        memory.rows[0].primary.performClick(nil)
        // Elimina asks first (final26 point 45): a no sends nothing, a yes deletes.
        var askedDelete: [String] = []
        memory.confirm = { title, _, _ in askedDelete.append(title); return false }
        memory.rows[2].secondary.performClick(nil)
        expect(askedDelete == ["Eliminare questo ricordo?"] && !sent.contains { $0.0 == "DELETE" }, "a no keeps the memory")
        memory.confirm = { _, _, _ in true }
        memory.rows[2].secondary.performClick(nil)
        memory.rows[1].primary.performClick(nil)
        expect(memory.rows[1].editing && memory.rows[1].primary.title == "Salva", "Modifica opens the entry")
        memory.rows[1].field.stringValue = "Vive a Torino."
        memory.rows[1].primary.performClick(nil)
        memory.cloud.state = .on
        memory.cloudChanged(nil)
        func described(_ call: (String, String, [String: Any]?)) -> String {
            let body = call.2 ?? [:]
            return "\(call.0) \(call.1) " + body.keys.sorted().map { "\($0)=\(body[$0]!)" }.joined(separator: ",")
        }
        let calls = sent.map(described)
        expect(calls == [
            "POST /earendel/memory/entries text=Ha un gatto.",
            "POST /earendel/memory/entries/p1/confirm ",
            "DELETE /earendel/memory/entries/m2 ",
            "POST /earendel/memory/entries/m1 text=Vive a Torino.",
            "POST /earendel/memory/cloud on=true",
        ], "the host's contract: \(calls)")
        // Cosa ho imparato (lessons.rs): listed under the memory; Elimina asks, then DELETE to the host.
        let learnedView: [String: Any] = ["items": [
            ["id": "R2", "type": "recipe", "text": "Per python · data: consegna confermata.", "kind": "python · data", "source_job": "j2"] as [String: Any],
            ["id": "L1", "type": "lesson", "text": "Per un gioco HTML con suoni: usare WebAudio.", "kind": "html · game, audio", "source_job": "j1"] as [String: Any],
        ]]
        let learnedItems = LearnedItem.list(learnedView)!
        expect(learnedItems.map(\.id) == ["R2", "L1"] && learnedItems[1].originText.hasPrefix("Lezione da una correzione · html · game, audio"), learnedItems[1].originText)
        memory.showLearned(learnedItems)
        expect(memory.learnedRows.map(\.item.id) == ["R2", "L1"] && memory.rows.count == 3, "the learned items show after the memory")
        var askedLearned: [String] = []
        memory.confirm = { title, _, _ in askedLearned.append(title); return false }
        memory.learnedRows[1].remove.performClick(nil)
        expect(askedLearned == ["Eliminare questa nota?"] && !sent.contains { $0.1.hasPrefix(LearnedItem.base) }, "a no keeps the note")
        memory.confirm = { _, _, _ in true }
        memory.learnedRows[1].remove.performClick(nil)
        expect(sent.last.map { "\($0.0) \($0.1)" } == "DELETE /earendel/memory/learned/L1", "Elimina removes the note on the host")
        sent.removeLast()
        memory.showLearned(Array(learnedItems.prefix(1)))
        expect(memory.learnedRows.map(\.item.id) == ["R2"], "the host's new list shows")
        memory.refused(memoryErrorText(409, reason: "full"))
        expect(memory.status.stringValue.hasPrefix("La memoria è piena") && memory.cloud.state == .off, "a refusal says why and keeps the view")
        var grown = view
        grown["entries"] = (view["entries"] as! [[String: Any]]) + [["id": "m3", "text": "Ha un gatto.", "source": "page"]]
        memory.newEntry.stringValue = "Ha un gatto."
        memory.saved(MemoryState(grown)!, added: true)
        expect(memory.newEntry.stringValue.isEmpty && memory.rows.count == 4, "saved: the field empties, the new view shows")
        memory.newEntry.stringValue = String(repeating: "x", count: 301)
        memory.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: memory.newEntry))
        expect(!memory.addButton.isEnabled, "over 300 characters an entry cannot be added")
        for (code, reason, start) in [(403, nil, "Accedi"), (404, nil, "Questa versione"), (400, "too_long", "Una voce"),
                                      (409, "too_many_pending", "Ci sono già 10"), (500, "unreadable", "Il file della memoria")] as [(Int, String?, String)] {
            expect(memoryErrorText(code, reason: reason).hasPrefix(start), "error \(code) \(reason ?? "")")
        }
        // Live on final27, a 1021 pt window cut the title («Memoria: cosa Ar…») and the switch's label
        // («… (og…»), a column narrowed by a panel even more: each text shows whole, on more lines when it must.
        for width in [1021.0, 780, 560, 460] as [CGFloat] {
            let page = MemoryPageView()
            page.frame = NSRect(x: 0, y: 0, width: width, height: 600)
            page.show(state)
            page.layoutSubtreeIfNeeded()
            for label in [page.heading, page.summary, page.cloudLabel, page.usage] {
                let font = label.font ?? .systemFont(ofSize: 13)
                let room = max(label.frame.width - 4, 1)
                let needed = (label.stringValue as NSString).boundingRect(with: NSSize(width: room, height: 10_000), options: [.usesLineFragmentOrigin], attributes: [.font: font])
                expect(label.frame.width > 0 && ceil(needed.height) <= ceil(label.frame.height) + 1,
                       "Memoria at \(width) pt: «\(label.stringValue)» is cut (\(label.frame.size), needs \(needed.size))")
            }
        }

        // Terminale: background work with Ferma, commands newest first, output on click.
        let helpers: [[String: Any]] = [["id": "a1-2", "status": "working", "role_text": "Esplora", "stoppable": true],
                                        ["id": "a1-1", "status": "done", "role_text": "Diagnosi", "stoppable": false]]
        let jobRow: [String: Any] = ["id": "20261030T101500123Z-1a2b3c4d", "status": "working", "role_text": "Arc", "goal": "Somma le spese",
                                     "stoppable": true, "elapsed_ms": 9000, "agents": helpers]
        let agents = AgentsState.parse(["active": true, "jobs": [jobRow]])!
        let background = terminalBackground(agents)
        expect(background.map(\.id) == ["20261030T101500123Z-1a2b3c4d", "a1-2"], "running job and helper only: \(background.map(\.id))")
        expect(terminalStopID(for: running, jobs: agents.trees) == "20261030T101500123Z-1a2b3c4d", "a running command stops its job")
        expect(terminalStopID(for: done, jobs: agents.trees) == nil, "a finished command has no Ferma")
        let terminal = TerminalPageView()
        terminal.frame = NSRect(x: 0, y: 0, width: 900, height: 700)
        var stopped: [String] = []
        terminal.onStop = { stopped.append($0) }
        terminal.show(TerminalState(background: background, jobs: [job], agentsKnown: true), trees: agents.trees)
        let doneKey = done.jobID + "/" + done.callID, runningKey = running.jobID + "/" + running.callID
        expect(terminal.stopButtons.keys.sorted() == ["agent:20261030T101500123Z-1a2b3c4d", "agent:a1-2", runningKey].sorted(),
               "Ferma on the job, the helper and the running command: \(terminal.stopButtons.keys.sorted())")
        terminal.stopButtons["agent:a1-2"]!.performClick(nil)
        expect(stopped == ["a1-2"] && !terminal.stopButtons["agent:a1-2"]!.isEnabled, "Ferma asks once")
        terminal.toggle(doneKey)
        expect(terminal.opened == [doneKey], "the output opens")
        terminal.layoutSubtreeIfNeeded()
        render(terminal, "terminale", into: renders)
        activity(job: job, done: done, terminal: terminal, agents: agents, background: background, renders: renders)
        // 45 (final26): Ferma in Attività di Arc asks first.
        let presenter = TerminalPresenter()
        var stopsSent: [String] = []
        presenter.sendStop = { stopsSent.append($0) }
        ConfirmAction.answer = { _ in false }
        presenter.stop("job-1")
        ConfirmAction.answer = { _ in true }
        presenter.stop("job-1")
        ConfirmAction.answer = nil
        expect(stopsSent == ["job-1"], "only after the yes: \(stopsSent)")
        terminal.show(TerminalState(background: [], jobs: [], agentsKnown: false), trees: [])
        expect(terminal.stopButtons.isEmpty, "nothing to stop when the host does not answer")

        if let renders {
            for (look, suffix) in [(NSAppearance(named: .aqua)!, "chiaro"), (NSAppearance(named: .darkAqua)!, "scuro")] {
                window.appearance = look
                window.contentView?.appearance = look
                render(window.contentView!, "impostazioni-\(suffix)", into: renders)
                let page = MemoryPageView()
                page.appearance = look
                page.frame = NSRect(x: 0, y: 0, width: 900, height: 600)
                page.show(state)
                render(page, "memoria-\(suffix)", into: renders)
            }
            for kind in ArcAvatar.allCases {
                try? squarePNG(AvatarArt.arc(kind, side: 128), side: 128)?.write(to: URL(fileURLWithPath: renders).appendingPathComponent("arc-\(kind.rawValue).png"))
            }
            try? squarePNG(AvatarArt.initials("AL", side: 128), side: 128)?.write(to: URL(fileURLWithPath: renders).appendingPathComponent("persona-iniziali.png"))
        }
        print("PASS")
    }
}

extension WorkspaceExtrasCheck {
    static func texts(_ view: NSView) -> [String] {
        ([view] + view.subviews.flatMap { all($0) }).compactMap { ($0 as? NSTextField)?.stringValue ?? ($0 as? NSButton)?.title }
    }

    static func all(_ view: NSView) -> [NSView] { [view] + view.subviews.flatMap(all) }

    /// Attività di Arc: plain-words steps, job states, the history page and the panel's tab.
    static func activity(job: TerminalJob, done: TerminalCommand, terminal: TerminalPageView, agents: AgentsState,
                         background: [AgentRowModel], renders: String?) {
        // Test counts from the runners' own summaries.
        expect(testCounts("Ran 37 tests in 0.05s\n\nOK")! == (37, 0), "unittest ok")
        expect(testCounts("Ran 10 tests in 0.1s\nFAILED (failures=2, errors=1)")! == (7, 3), "unittest failed")
        expect(testCounts("===== 22 passed, 2 failed in 1.2s =====")! == (22, 2), "pytest")
        expect(testCounts("test result: ok. 5 passed; 0 failed; 0 ignored\ntest result: ok. 3 passed; 1 failed;")! == (8, 1), "cargo, two crates")
        expect(testCounts("\(Int.max) passed, 1 passed") == nil, "unrepresentable counts are unavailable")
        expect(testCounts("hello") == nil, "nothing to count")
        // Plain words for each kind of command; the raw command stays behind.
        func command(_ line: String, profile: String? = nil, path: String? = nil, exit: Int? = 0, running: Bool = false, output: String? = nil) -> TerminalCommand {
            TerminalCommand(jobID: "j", callID: line, line: line, started: nil, ended: nil, exitCode: exit, timedOut: false, cancelled: false,
                            running: running, stream: output.map { _ in URL(fileURLWithPath: "/x/" + line) }, profile: profile, path: path)
        }
        let outputs = ["/x/python_test": "Ran 22 tests in 0.1s\n\nOK", "/x/pytest -q": "1 passed, 2 failed"]
        let read = { (url: URL) in outputs[url.path] ?? "" }
        for (cmd, expected, ok) in [
            (command("python_test", profile: "python_test", output: ""), "Ha eseguito i test: 22 passati", true as Bool?),
            (command("pytest -q", exit: 1, output: ""), "Ha eseguito i test: 2 falliti su 3", false),
            (command("verifica diagnose", profile: "diagnose", path: "main.py"), "Ha controllato main.py", true),
            (command("cargo build", exit: 101), "Ha compilato il progetto: non riuscito", false),
            (command("pip install requests"), "Ha installato le dipendenze", true),
            (command("python3 main.py dati.csv"), "Ha avviato il programma", true),
            (command("ls -la"), "Ha eseguito un comando", true),
            (command("cargo test", exit: nil, running: true), "Sta eseguendo i test", nil),
        ] {
            let said = activityText(cmd, output: read)
            expect(said.text == expected && said.ok == ok, "\(cmd.line): \(said)")
        }
        var folded = TerminalJob(jobID: "j", project: "p", request: "r", ended: true,
                                 commands: [command("a", profile: "diagnose", path: "x.py"), command("b", profile: "diagnose", path: "x.py"), command("ls")],
                                 created: 3, modified: 1)
        let steps = activitySteps(folded, output: read)
        expect(steps.map(\.text) == ["Ha controllato x.py", "Ha eseguito un comando", "Ha scritto 3 file, ha modificato 1 file"] && steps[0].times == 2,
               "steps folded, files last: \(steps.map(\.text))")
        // States: the end record decides; without one, running or stopped.
        let now = Date()
        folded.outcome = "delivered"
        expect(activityState(folded, working: [], now: now) == .done, "delivered is done")
        folded.outcome = "cancelled"
        expect(activityState(folded, working: [], now: now) == .stopped, "cancelled is stopped")
        folded.outcome = "failed"
        expect(activityState(folded, working: [], now: now) == .failed, "failed")
        folded.outcome = nil
        folded.ended = false
        folded.lastSeen = now.addingTimeInterval(-600)
        expect(activityState(folded, working: [], now: now) == .stopped && activityState(folded, working: ["j"], now: now) == .running,
               "no end: running only while the host says so or it moved lately")
        expect(activityState(job, working: [], now: now) == .running, "a running command makes the job run")
        // Undone with Annulla questo lavoro: "Annullato", whatever its end said (final20).
        var undone = folded
        undone.outcome = "delivered"
        undone.ended = true
        undone.undone = true
        expect(activityState(undone, working: [], now: now) == .undone && ActivityState.undone.title == "Annullato", "an undone job reads Annullato")
        let journalDir = FileManager.default.temporaryDirectory.appendingPathComponent("earendel-undone-\(ProcessInfo.processInfo.processIdentifier)/progetto-aaaaaaaaaaaa/.earendel/journal")
        try? FileManager.default.createDirectory(at: journalDir, withIntermediateDirectories: true)
        let journalFile = journalDir.appendingPathComponent("job-1.jsonl")
        try! Data("{\"v\":1,\"seq\":1,\"kind\":\"end\",\"outcome\":\"delivered\"}\n".utf8).write(to: journalFile)
        expect(JournalReader.job(at: journalFile)?.undone == false, "not undone without the host's marker")
        try! Data("{}".utf8).write(to: journalDir.appendingPathComponent("job-1.restored.json"))
        expect(JournalReader.job(at: journalFile)?.undone == true, "the host's restored marker makes it undone")
        expect(job.started != nil && job.helpers == 0, "the job's start is read")

        // The page: grouped by project with its session, plain steps, raw command on request.
        let session = SessionRow(["chat_id": "chat-1", "title": "Spese di casa", "updated_at": now.timeIntervalSince1970, "project": "progetto-1"])!
        var opened: [String] = []
        terminal.onOpenChat = { opened.append($0) }
        terminal.sessions = [session]
        terminal.layoutSubtreeIfNeeded()
        var shown = texts(terminal)
        expect(shown.contains("IN CORSO") && shown.contains("PROGETTO-1 · Spese di casa") && shown.contains("Somma le spese del CSV"),
               "history: \(shown)")
        expect(shown.contains("Ha avviato il programma") && shown.contains("Sta eseguendo i test") && shown.contains("$ python3 main.py\n1\n[exit 0]\n"),
               "plain steps; the opened step shows its raw command: \(shown)")
        let open = all(terminal).compactMap { $0 as? NSButton }.first { $0.title == "Apri la chat" }
        open?.performClick(nil)
        expect(opened == ["chat-1"], "a job whose journal names no chat opens its project's newest session")
        // A job that names its chat opens that session, not the project's newest (final26).
        var own = job
        own.chatID = "chat-own"
        terminal.show(TerminalState(background: background, jobs: [own], agentsKnown: true), trees: agents.trees)
        all(terminal).compactMap { $0 as? NSButton }.first { $0.title == "Apri la chat" }?.performClick(nil)
        expect(opened == ["chat-1", "chat-own"], "its own session: \(opened)")
        terminal.show(TerminalState(background: background, jobs: [job], agentsKnown: true), trees: agents.trees)
        terminal.toggle(done.jobID + "/" + done.callID)
        shown = texts(terminal)
        expect(!shown.contains { $0.hasPrefix("$ python3 main.py") }, "the raw command closes again")
        // Filters: by state and by project.
        expect(terminal.statePopup.itemTitles == ["Tutti gli stati", "In corso", "Finiti", "Fermati", "Non riusciti", "Annullati"], "state filter: \(terminal.statePopup.itemTitles)")
        expect(terminal.projectPopup.itemTitles == ["Tutti i progetti", "progetto-1"], "project filter")
        // With the projects' names (the same as Nuova routine), the folder's code is gone (final27).
        terminal.projectNames = ["progetto-1": "Arc · 2026-11-02 11:21 · spese.csv"]
        shown = texts(terminal)
        expect(shown.contains("ARC · 2026-11-02 11:21 · SPESE.CSV · Spese di casa") && !shown.contains { $0.contains("PROGETTO-1") },
               "the project's name: \(shown)")
        expect(terminal.projectPopup.itemTitles == ["Tutti i progetti", "Arc · 2026-11-02 11:21 · spese.csv"], "named project filter")
        terminal.projectPopup.selectItem(at: 1)
        _ = terminal.projectPopup.target?.perform(terminal.projectPopup.action, with: terminal.projectPopup)
        expect(terminal.projectFilter == "progetto-1", "the filter keeps the folder: \(terminal.projectFilter ?? "nil")")
        // B-074/B-075: the page redraws every second while a job runs; that rebuilt both menus and put the
        // filter bar back into the page each time, so a choice made in an open menu was lost. The menus and
        // the bar stay as they are across a refresh, and the choice keeps filtering.
        let menuItems = terminal.statePopup.itemArray + terminal.projectPopup.itemArray
        terminal.statePopup.selectItem(at: 2)
        _ = terminal.statePopup.target?.perform(terminal.statePopup.action, with: terminal.statePopup)
        terminal.show(TerminalState(background: background, jobs: [job], agentsKnown: true), trees: agents.trees)
        terminal.show(TerminalState(background: background, jobs: [job], agentsKnown: true), trees: agents.trees)
        expect(zip(menuItems, terminal.statePopup.itemArray + terminal.projectPopup.itemArray).allSatisfy { $0 === $1 },
               "a refresh keeps the menus' items")
        expect(terminal.stateFilter == .done && terminal.projectFilter == "progetto-1" && terminal.statePopup.indexOfSelectedItem == 2
               && terminal.projectPopup.indexOfSelectedItem == 1, "both choices hold after a refresh")
        expect(!texts(terminal).contains("Somma le spese del CSV"), "and still filter: \(texts(terminal))")
        terminal.stateFilter = nil
        terminal.projectFilter = nil
        terminal.projectNames = [:]
        terminal.stateFilter = .done
        shown = texts(terminal)
        expect(!shown.contains("Somma le spese del CSV") && shown.contains("Nessun lavoro con questi filtri.") && !shown.contains("IN CORSO"),
               "a running job is not finished: \(shown)")
        terminal.stateFilter = nil
        terminal.layoutSubtreeIfNeeded()
        render(terminal, "attivita", into: renders)
        // The panel's tab: one project, no filters, no way back.
        let tab = TerminalPageView()
        tab.frame = NSRect(x: 0, y: 0, width: 340, height: 400)
        tab.embed()
        tab.projectFilter = "altro"
        tab.show(TerminalState(background: background, jobs: [job], agentsKnown: true), trees: agents.trees)
        shown = texts(tab)
        expect(!shown.contains("Somma le spese del CSV") && !shown.contains("Tutti gli stati") && tab.stopButtons.isEmpty,
               "another project's work stays out of the tab, its Ferma too: \(shown)")
        tab.projectFilter = "progetto-1"
        shown = texts(tab)
        expect(shown.contains("LAVORI DI QUESTA SESSIONE") && shown.contains("Somma le spese del CSV") && !shown.contains("Apri la chat")
               && tab.stopButtons.keys.contains("agent:20261030T101500123Z-1a2b3c4d"), "this session's work: \(shown)")
        tab.projectFilter = nil
        expect(texts(tab).contains("Questa sessione non ha ancora un progetto: i lavori di Arc compaiono qui."), "a session without a project")
        // final27j: the bar said «Arc al lavoro» for a chat answer while the tab said «Arc non sta
        // lavorando.». The host lists the chat turns the bar counts; both views show them.
        let answering = AgentsState.parse(["active": false, "jobs": [], "chat": [["id": "chat:m1", "chat_id": "c1", "status": "working", "role_text": "Arc",
                                                                                 "goal": "Risponde in chat", "elapsed_ms": 4000, "last_step": ["text": "Scrive la risposta"]]]])!
        tab.show(TerminalState(background: terminalBackground(answering), jobs: [], agentsKnown: true), trees: answering.trees)
        shown = texts(tab)
        expect(shown.contains("IN CORSO") && shown.contains("Risponde in chat · Scrive la risposta") && !shown.contains("Arc non sta lavorando.")
               && tab.stopButtons.isEmpty, "a live chat answer is work in progress: \(shown)")
        tab.show(TerminalState(background: terminalBackground(AgentsState.parse(["active": false, "jobs": [], "chat": []])!), jobs: [], agentsKnown: true), trees: [])
        expect(texts(tab).contains("Arc non sta lavorando."), "the answer ended: nothing in progress")
    }
}
