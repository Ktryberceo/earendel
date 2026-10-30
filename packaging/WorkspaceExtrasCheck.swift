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

        // A chat's project: its newest receipt names it; other chats and bad slugs give nothing.
        let project = account.appendingPathComponent("progetto-1")
        write(#"{"chat_id": "c1", "state": "delivered", "workspace_slug": "progetto-1"}"#, account.appendingPathComponent(".earendel-jobs/1.json"))
        write(#"{"chat_id": "c2", "state": "delivered", "workspace_slug": "../fuori"}"#, account.appendingPathComponent(".earendel-jobs/2.json"))
        write("print(1)\n", project.appendingPathComponent("main.py"))
        write("# Note\n", project.appendingPathComponent("docs/LEGGIMI.md"))
        write("x", project.appendingPathComponent(".earendel/journal/blobs/abc"))
        write("x", project.appendingPathComponent("node_modules/pkg/index.js"))
        write("x", project.appendingPathComponent(".env"))
        try? FileManager.default.createSymbolicLink(at: project.appendingPathComponent("link.txt"), withDestinationURL: URL(fileURLWithPath: "/etc/hosts"))
        expect(WorkspaceLocal.project(ofChat: "c1", account: account)?.lastPathComponent == "progetto-1", "chat c1's project")
        expect(WorkspaceLocal.project(ofChat: "c2", account: account) == nil, "a slug leaving the folder is refused")
        expect(WorkspaceLocal.project(ofChat: "c9", account: account) == nil, "a chat without a job has no project")
        let files = WorkspaceLocal.files(in: project)
        expect(files == ["docs/LEGGIMI.md", "main.py"], "project files without records, dependencies, hidden files and links: \(files)")
        expect(WorkspaceLocal.files(in: project, limit: 1).count == 1, "the file list is bounded")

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
        expect(avatarInitials(from: "Giuseppe Albrizio") == "GA" && avatarInitials(from: "arc") == "A" && avatarInitials(from: "") == "", "initials")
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
        prefs.name = "  Giuseppe Albrizio "
        expect(prefs.name == "Giuseppe Albrizio" && prefs.initials == "GA", "initials from the name")
        prefs.initials = "g.a.x"
        expect(prefs.initials == "GA", "typed initials, two letters: \(prefs.initials)")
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
        let settings = SettingsWindowController(prefs: prefs)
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
        settings.remove(nil)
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
        memory.show(state)
        expect(memory.rows.map(\.entry.id) == ["p1", "m1", "m2"] && memory.rows[0].proposal, "proposals first, under Da confermare")
        expect(memory.rows[0].primary.title == "Conferma" && memory.rows[1].primary.title == "Modifica", "row actions")
        memory.newEntry.stringValue = "  Ha un gatto.  "
        memory.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: memory.newEntry))
        memory.addButton.performClick(nil)
        memory.rows[0].primary.performClick(nil)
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
