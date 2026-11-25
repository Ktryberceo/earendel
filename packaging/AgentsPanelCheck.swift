import Cocoa

/// Checks of the Agenti panel (AgentsPanel.swift), run by tests/test_agents_panel.py: the host's
/// reply parsed, the tree laid out with a Ferma per stoppable row, the empty state, AA contrast of
/// every colour on both grounds. Laid out in a window that is never shown; with a directory
/// argument it also writes agents-{idle,working,stopped}-{light,dark}.png there.
@main
enum AgentsPanelCheck {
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

    static func row(_ id: String, _ role: String, _ status: String, _ text: String, goal: String, ms: Int, step: String = "",
                    summary: String = "", stoppable: Bool) -> [String: Any] {
        ["id": id, "role_text": role, "status": status, "status_text": text, "goal": goal, "model": "qwen3.6:35b-coding",
         "model_text": "Heavy", "elapsed_ms": ms, "last_step": step.isEmpty ? NSNull() : ["text": step], "summary": summary,
         "stoppable": stoppable]
    }

    /// The host's replies for the three renders (the shapes `workspace::agents_payload` returns).
    static let working: [String: Any] = {
        var job = row("j1", "Arc", "working", "Al lavoro", goal: "Uno strumento che somma le spese del CSV per categoria.", ms: 312_000,
                      step: "run_check · python_test", summary: "Delego (diagnose): perché il test del totale fallisce?", stoppable: true)
        job["agents"] = [
            row("a1", "Esplorazione", "working", "Al lavoro", goal: "Trova dove si legge il file CSV e come si separano le colonne.",
                ms: 48_000, step: "read_file · spese.py", stoppable: true),
            row("a2", "Controllo", "working", "Al lavoro", goal: "Perché il test del totale fallisce con le virgole decimali?",
                ms: 21_000, step: "run_command · python3 -m unittest", stoppable: true),
        ]
        return ["active": true, "jobs": [job], "empty_text": "Nessun agente al lavoro"]
    }()

    static let stopped: [String: Any] = {
        var job = row("j1", "Arc", "working", "Al lavoro", goal: "Uno strumento che somma le spese del CSV per categoria.", ms: 355_000,
                      step: "apply_edit · spese.py", summary: "Correggo il separatore decimale", stoppable: true)
        job["agents"] = [
            row("a1", "Esplorazione", "done", "Fatto", goal: "Trova dove si legge il file CSV e come si separano le colonne.",
                ms: 61_000, step: "read_file · spese.py", summary: "In spese.py, riga 12: csv.reader con delimiter=';'.", stoppable: false),
            row("a2", "Controllo", "stopped", "Fermato", goal: "Perché il test del totale fallisce con le virgole decimali?",
                ms: 33_000, step: "run_command · python3 -m unittest", summary: "Fermato dalla persona", stoppable: false),
        ]
        return ["active": true, "jobs": [job], "empty_text": "Nessun agente al lavoro"]
    }()

    static func main() {
        _ = NSApplication.shared

        // The host's reply.
        expect(AgentsState.parse(["detail": "Not Found"]) == nil, "rollback host: no state")
        expect(AgentsState.parse(nil) == nil, "no reply")
        let state = AgentsState.parse(working)!
        expect(state.active && state.trees.count == 1 && state.trees[0].agents.count == 2, "one job, two subagents")
        expect(state.trees[0].agents[1].lastStep == "run_command · python3 -m unittest", "last step text")
        expect(state.trees[0].job.modelText == "Heavy", "model name")
        let idle = AgentsState.parse(["active": false, "jobs": [], "empty_text": "Nessun agente al lavoro"])!
        expect(idle.trees.isEmpty && idle.emptyText == "Nessun agente al lavoro", "idle")
        let bad = AgentsState.parse(["jobs": [["status": "working"], ["id": "x"]]])!
        expect(bad.trees.isEmpty, "rows without id or status are dropped")
        expect(agentElapsedText(8_400) == "8 s" && agentElapsedText(72_000) == "1 min 12 s" && agentElapsedText(3_780_000) == "1 h 03 min",
               "elapsed: \(agentElapsedText(3_780_000))")
        expect(Set(["queued", "working", "done", "failed", "stopped"].map(agentStatusSymbol)).count == 5, "a shape per state")

        // Contrast: every text colour AA on the ground and on a card, in both appearances.
        for (name, appearance) in [("light", NSAppearance(named: .aqua)!), ("dark", NSAppearance(named: .darkAqua)!)] {
            for ground in [AgentsPalette.ground, AgentsPalette.card] {
                let g = ground.resolved(for: appearance)
                for (what, color) in [("text", AgentsPalette.text), ("quiet", AgentsPalette.quiet), ("accent", EarendelPalette.accent)] {
                    let ratio = contrast(color.resolved(for: appearance), g)
                    expect(ratio >= 4.5, "\(name) \(what) on \(g): \(ratio)")
                }
            }
        }

        // The tree, laid out.
        let view = AgentsView(frame: .zero)
        var stopped: [String] = []
        view.onStop = { stopped.append($0) }
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 460, height: 560), styleMask: [.titled, .closable, .resizable],
                              backing: .buffered, defer: false)
        WindowChrome.apply(window)
        window.contentView = view
        view.show(state)
        view.layoutSubtreeIfNeeded()
        let ambiguous = descendants(view).filter { $0.hasAmbiguousLayout && !NSStringFromClass(type(of: $0)).hasPrefix("_") }
        expect(ambiguous.isEmpty, "ambiguous layout: \(ambiguous.map { type(of: $0) })")
        expect(view.rowViews.count == 3 && view.rowViews.map(\.child) == [false, true, true], "job then its two subagents")
        expect(view.rowViews.allSatisfy { $0.stopButton != nil }, "Ferma on every running row")
        let second = view.rowViews[2]
        // final28r B-006: builder parts share one role, so «Ferma Costruttore» named three buttons in a row and
        // the next helper's looked like the stopped one's. Each Ferma names its own helper's goal.
        expect(second.stopButton?.accessibilityLabel() == "Ferma Controllo: Perché il test del totale fallisce con le virgole decimali?",
               "Stop named for VoiceOver, with its goal: \(second.stopButton?.accessibilityLabel() ?? "")")
        let twins = AgentsView(frame: .zero)
        var pair = working
        var pairJob = (pair["jobs"] as! [[String: Any]])[0]
        pairJob["agents"] = [row("b1", "Costruttore", "working", "Al lavoro", goal: "Crea testo.py e i suoi test.", ms: 3_000, stoppable: true),
                             row("b2", "Costruttore", "working", "Al lavoro", goal: "Crea numeri.py e i suoi test.", ms: 1_000, stoppable: true)]
        pair["jobs"] = [pairJob]
        twins.show(AgentsState.parse(pair)!)
        let names = twins.rowViews.dropFirst().compactMap { $0.stopButton?.accessibilityLabel() }
        expect(names.count == 2 && Set(names).count == 2, "two helpers of one role: two different Ferma names \(names)")
        expect(second.frame.minX == view.rowViews[0].frame.minX && second.frame.width == view.rowViews[0].frame.width, "rows share the width")
        let column = second.convert(second.bounds, to: view)
        expect(column.maxX <= view.bounds.width, "row inside the window")
        second.stopButton?.performClick(nil)
        expect(stopped == ["a2"], "Ferma stops that subagent: \(stopped)")
        // 45 (final26): the panel's Ferma asks first; Annulla stops nothing.
        let panel = AgentsPanel()
        var sent: [String] = [], asked: [String] = []
        panel.sendStop = { sent.append($0) }
        ConfirmAction.answer = { asked.append($0); return false }
        panel.stop("a2")
        expect(sent.isEmpty && asked == ["Fermare questo lavoro di Arc?"], "Annulla: nothing stops")
        ConfirmAction.answer = { _ in true }
        panel.stop("a2")
        ConfirmAction.answer = nil
        expect(sent == ["a2"], "Ferma: stopped after the yes")
        // final2: a job's own Ferma sends the chat's Stop (the page's request), a subagent's the panel's route.
        var withChat = working
        var chatJob = (withChat["jobs"] as! [[String: Any]])[0]
        chatJob["chat_id"] = "chat-7f3a"
        withChat["jobs"] = [chatJob]
        let chatTrees = AgentsState.parse(withChat)!.trees
        expect(chatTrees[0].job.chatID == "chat-7f3a" && chatTrees[0].agents.allSatisfy { $0.chatID == nil }, "the job's chat is read")
        expect(agentJobStopChat("j1", trees: chatTrees) == "chat-7f3a", "a job's Ferma stops its chat")
        expect(agentJobStopChat("a1", trees: chatTrees) == nil, "a subagent's Ferma is not the chat Stop")
        expect(agentJobStopChat("j1", trees: AgentsState.parse(working)!.trees) == nil, "no chat id: no chat Stop")
        chatJob["chat_id"] = "x/../y"
        withChat["jobs"] = [chatJob]
        expect(agentJobStopChat("j1", trees: AgentsState.parse(withChat)!.trees) == nil, "a malformed chat id is not sent")
        let wired = AgentsPanel()
        wired.trees = chatTrees
        var chats: [String] = []
        wired.stopChat = { chat, done in chats.append(chat); done(200) }
        wired.sendStop("j1")
        expect(chats == ["chat-7f3a"], "job Ferma: the chat Stop is sent \(chats)")
        expect(second.stopButton?.isEnabled == false, "pressed once")
        expect(view.empty(isHidden: true), "no empty state with work")

        view.show(AgentsState.parse(self.stopped)!)
        view.layoutSubtreeIfNeeded()
        expect(view.rowViews.map { $0.stopButton != nil } == [true, false, false], "ended rows have no Ferma")
        expect(view.rowViews[2].accessibilityLabel()?.contains("Fermato dalla persona") == true, "the outcome is read")

        view.show(idle)
        view.layoutSubtreeIfNeeded()
        expect(view.rowViews.isEmpty && view.emptyLabel.stringValue == "Nessun agente al lavoro" && view.empty(isHidden: false), "idle state")
        view.show(nil)
        expect(view.emptyLabel.stringValue == "Stato degli agenti non disponibile", "no answer is not 'idle'")

        // The sidebar entry, right under "Nuova sessione" and above the search.
        let sidebar = SessionsSidebarView(frame: .zero)
        var opened = 0
        sidebar.onAgents = { opened += 1 }
        let side = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 260, height: 560), styleMask: [.titled], backing: .buffered, defer: false)
        WindowChrome.apply(side)
        side.contentView = sidebar
        sidebar.layoutSubtreeIfNeeded()
        let row = sidebar.agentsRow
        expect(row.accessibilityLabel() == "Agenti" && row.frame.height == 36, "Agenti row")
        let inSidebar = { (view: NSView) in view.convert(view.bounds, to: sidebar) }
        expect(inSidebar(row).maxY <= inSidebar(sidebar.newRow).minY + 0.5 && inSidebar(sidebar.search).maxY <= inSidebar(row).minY,
               "under Nuova sessione, above the search")
        expect(row.accessibilityPerformPress() && opened == 1, "press opens the panel")

        if CommandLine.arguments.count > 1 {
            let directory = URL(fileURLWithPath: CommandLine.arguments[1])
            for (scene, value) in [("idle", idle), ("working", state), ("stopped", AgentsState.parse(self.stopped)!)] {
                for (name, appearance) in [("light", NSAppearance.Name.aqua), ("dark", .darkAqua)] {
                    window.appearance = NSAppearance(named: appearance)
                    view.show(value)
                    view.layoutSubtreeIfNeeded()
                    view.layoutSubtreeIfNeeded()  // wrapping labels settle their height on the second pass
                    view.display()
                    let rep = view.bitmapImageRepForCachingDisplay(in: view.bounds)!
                    view.cacheDisplay(in: view.bounds, to: rep)
                    try! rep.representation(using: .png, properties: [:])!.write(to: directory.appendingPathComponent("agents-\(scene)-\(name).png"))
                }
            }
        }
        print("PASS")
    }
}

extension AgentsView {
    /// Whether the empty state is hidden as expected (its stack is private).
    func empty(isHidden: Bool) -> Bool {
        descendants(of: self).contains { $0 is NSStackView && ($0 as! NSStackView).arrangedSubviews.contains(emptyLabel) && $0.isHidden == isHidden }
    }

    private func descendants(of view: NSView) -> [NSView] { view.subviews + view.subviews.flatMap { descendants(of: $0) } }
}
