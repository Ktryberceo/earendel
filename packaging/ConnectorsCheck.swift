import Cocoa

/// Checks of the Connettori page (ConnectorsPage.swift) and its sidebar row
/// (tests/test_connectors_page.py compiles and runs it). Laid out in a window that is never shown.
/// Argument: a directory for connectors-light.png and connectors-dark.png.
@main
enum ConnectorsCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    static func descendants(_ view: NSView) -> [NSView] { view.subviews + view.subviews.flatMap(descendants) }

    /// Hidden itself or inside a hidden view.
    static func shown(_ view: NSView) -> Bool {
        var current: NSView? = view
        while let v = current {
            if v.isHidden { return false }
            current = v.superview
        }
        return true
    }

    /// The shape `GET /earendel/connectors` answers (host/crates/host/src/connectors.rs, `row`).
    static let sample = """
    {"connectors": [
      {"id": "github", "title": "GitHub", "description": "Issue, pull request e codice dei tuoi repository.", "auth": "token",
       "token_help": "https://github.com/settings/personal-access-tokens", "enabled": true, "state": "needs_auth", "reason": null,
       "writes_confirmed": false, "tools_read": 0, "tools_write": 0, "installable": true, "install_version": "2.0.3"},
      {"id": "linear", "title": "Linear", "description": "Issue, progetti e cicli del tuo spazio Linear.", "auth": "oauth",
       "token_help": null, "enabled": true, "state": "connected", "reason": null, "writes_confirmed": false, "tools_read": 12, "tools_write": 9,
       "tools": [{"name": "get_issue", "description": "Read one issue.", "write": false, "on": true},
                 {"name": "create_issue", "description": "Create an issue.", "write": true, "on": false},
                 {"name": "list_issues", "description": "", "write": false, "on": false}]},
      {"id": "atlassian", "title": "Jira e Confluence", "description": "Ticket Jira e pagine Confluence del tuo sito Atlassian.", "auth": "oauth",
       "token_help": null, "enabled": true, "state": "needs_auth", "reason": null, "writes_confirmed": false, "tools_read": 0, "tools_write": 0},
      {"id": "sentry", "title": "Sentry", "description": "Errori e problemi registrati dai tuoi programmi.", "auth": "oauth",
       "token_help": null, "enabled": true, "state": "unavailable", "reason": "Sentry non accetta più l'accesso: collegalo di nuovo.",
       "writes_confirmed": false, "tools_read": 0, "tools_write": 0},
      {"id": "notion", "title": "Notion", "description": "Pagine e database del tuo spazio Notion.", "auth": "oauth",
       "token_help": null, "enabled": false, "state": "off", "reason": null, "writes_confirmed": false, "tools_read": 0, "tools_write": 0},
      {"id": "blender", "title": "Blender", "description": "La scena aperta in Blender.", "auth": "none", "token_help": null, "enabled": false,
       "state": "off", "reason": null, "writes_confirmed": false, "tools_read": 0, "tools_write": 0, "installable": true, "install_version": "1.0.3",
       "kind": "desktop", "app": {"path": "/Applications/Blender.app", "version": "5.2.1"},
       "install_plan": {"steps": ["Scarica il server.", "Scrive in ~/Library/Application Support/Earendel/connectors/blender."],
                        "then": ["In Blender: Preferenze › Add-on › MCP › Start."], "token": "0123456789abcdef"}}
      ,{"id": "unity", "title": "Unity", "description": "Il progetto aperto in Unity.", "auth": "none", "token_help": null, "enabled": false,
       "state": "off", "reason": null, "writes_confirmed": false, "tools_read": 0, "tools_write": 0, "installable": true, "install_version": "10.3.0",
       "kind": "desktop", "app": {"path": "/Applications/Unity/Hub/Editor/6000.2.1f1/Unity.app", "version": "6000.2.1f1"}, "install_plan": null,
       "needs_project": true, "projects": [{"path": "/Users/x/Giochi/Gioco", "name": "Gioco", "editor": "6000.2.1f1"}], "installed_projects": []}
    ], "apps": [{"id": "blender", "title": "Blender", "installed": true, "version": "5.2.1", "ready": true, "later": null},
                {"id": "unity", "title": "Unity", "installed": true, "version": "6000.2.1f1", "ready": true, "later": null},
                {"id": "unreal", "title": "Unreal Engine", "installed": true, "version": "5.6.1", "ready": false, "later": "Il connettore per Unreal Engine arriverà."}],
    "pending": [{"id": "p1", "connector": "linear", "connector_title": "Linear", "tool": "create_issue", "arguments": "{\\"title\\":\\"Bug\\"}", "at": 1.0}]}
    """

    static func main() {
        _ = NSApplication.shared
        let value = try! JSONSerialization.jsonObject(with: Data(sample.utf8)) as! [String: Any]
        let listing = ConnectorsListing(value)!
        expect(listing.connectors.count == 7 && listing.pending.count == 1 && listing.apps.count == 3, "payload parsed")
        expect(listing.services.count == 5 && listing.desktop.map(\.id) == ["blender", "unity"] && listing.waiting.map(\.id) == ["unreal"], "apps apart")
        expect(listing.desktop[1].needsProject && listing.desktop[1].projects.map(\.title) == ["Gioco · Unity 6000.2.1f1"], "Unity's projects")
        expect(ConnectorsListing(["connectors": []])?.pending == [], "no pending without the key")
        expect(listing.connectors[1].toolsText == "12 strumenti di lettura, 9 di modifica", listing.connectors[1].toolsText ?? "nil")
        expect(listing.connectors[0].toolsText == nil, "no tool line before connecting")

        let page = ConnectorsView()
        var actions: [(String, ConnectorAction)] = []
        page.onAction = { row, action in actions.append((row.id, action)) }
        var answers: [(String, Bool)] = []
        page.onAnswer = { pending, allow in answers.append((pending.id, allow)) }
        var closed = 0
        page.onClose = { closed += 1 }
        let root = NSView()
        root.addSubview(page)
        NSLayoutConstraint.activate([
            page.topAnchor.constraint(equalTo: root.topAnchor), page.bottomAnchor.constraint(equalTo: root.bottomAnchor),
            page.leadingAnchor.constraint(equalTo: root.leadingAnchor), page.trailingAnchor.constraint(equalTo: root.trailingAnchor),
        ])
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 900, height: 1300),
                              styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
        WindowChrome.apply(window)
        window.contentView = root
        page.show(listing)
        root.layoutSubtreeIfNeeded()

        let ambiguous = descendants(page).filter { $0.hasAmbiguousLayout && !NSStringFromClass(type(of: $0)).hasPrefix("_") }
        expect(ambiguous.isEmpty, "ambiguous layout: \(ambiguous.map { type(of: $0) })")
        expect(page.rows.count == 7 && page.pendingViews.count == 1, "one row per service and app, one per waiting write")
        expect(!page.rows.contains(where: \.marked), "opened from the menu, no service is marked")
        // final26 (E-038): a tile of la presentazione opened the generic page; it opens on its service.
        page.focusID = "linear"
        page.show(listing)
        expect(page.rows.filter(\.marked).map(\.row.id) == ["linear"], "opened for Linear, its card is the marked one: \(page.rows.filter(\.marked).map(\.row.id))")
        page.focusID = nil
        page.show(listing)
        root.layoutSubtreeIfNeeded()
        let texts = descendants(page).compactMap { ($0 as? NSTextField)?.stringValue }
        expect(texts.contains("IN ATTESA DELLA TUA CONFERMA") && texts.contains("SERVIZI") && texts.contains("APP SUL MAC"), "sections: \(texts)")
        expect(texts.contains("Unreal Engine 5.6.1 è installato. Il connettore per Unreal Engine arriverà."), "an app without a connector yet is named: \(texts)")
        expect(page.rows.suffix(2).map(\.row.id) == ["blender", "unity"], "App sul Mac comes after the services")
        expect(texts.contains("Arc vuole usare «create_issue» su Linear. Modifica dati sul servizio.\nDati: {\"title\":\"Bug\"}"), "the write and its data are named: \(texts)")
        let row = { (id: String) in page.rows.first { $0.row.id == id }! }

        let github = row("github")
        expect(shown(github.tokenField) && shown(github.saveToken) && shown(github.help), "a token service waiting for its token shows the field")
        expect(!shown(github.connect) && !shown(github.disconnect) && !shown(github.writes), "no browser button for a token service")
        expect(shown(github.install) && github.install.title == "Installa il server ufficiale (v2.0.3)", "the pinned server can be installed")
        expect(!shown(row("linear").install), "nothing to install for a hosted service")
        github.install.performClick(nil)
        expect(actions.count == 1 && actions[0].1 == .install && !github.install.isEnabled, "Installa asks once")
        actions.removeAll()
        github.tokenField.stringValue = "  ghp_example  "
        github.saveToken.performClick(nil)
        expect(actions.count == 1 && actions[0].0 == "github" && actions[0].1 == .token("ghp_example"), "the token goes to the host once: \(actions)")
        expect(github.tokenField.stringValue.isEmpty, "the field forgets the token")

        let linear = row("linear")
        expect(linear.state.stringValue == "Collegato" && shown(linear.tools) && shown(linear.writes) && shown(linear.disconnect), "a connected service")
        expect(!shown(linear.tokenField) && !shown(linear.connect), "nothing to connect")
        expect(linear.writes.state == .off, "writes ask by default")
        // One tick per tool, closed until the person opens the list; the host's choice as sent.
        expect(shown(linear.choose) && linear.choose.title == "▸ Strumenti che Arc può usare: 1 di 3" && !shown(linear.toolList), linear.choose.title)
        linear.choose.performClick(nil)
        root.layoutSubtreeIfNeeded()
        expect(shown(linear.toolList) && linear.toolBoxes.count == 3 && linear.choose.title.hasPrefix("▾"), "the ticks open")
        expect(linear.toolBoxes.map(\.title) == ["get_issue", "create_issue · modifica dati", "list_issues"], "\(linear.toolBoxes.map(\.title))")
        // Impostazioni's own controls, as on its other pages (final26 #7): no macOS switch, checkbox or bezel.
        expect(linear.toggle is SettingsSwitch && linear.writes is SettingsSwitch && linear.writes.accessibilityLabel() == "Modifiche permesse senza chiedere" && linear.toolBoxes.allSatisfy { $0 is SettingsLabeledSwitch }
               && [linear.connect, linear.disconnect, linear.saveToken, linear.install, linear.uninstall].allSatisfy { $0 is SettingsButton }
               && linear.help.role == .link && linear.choose.role == .link && linear.tokenField is SettingsSecureField, "own controls")
        for state in [NSControl.StateValue.on, .off] {
            linear.writes.state = state
            linear.writes.sendAction(linear.writes.action, to: linear.writes.target)
            expect(actions.last.map { $0.0 == "linear" && $0.1 == .writes(state == .on) } == true,
                   "the separate permission switch sends its new value")
        }
        expect(linear.toolBoxes.map { $0.state == .on } == [true, false, false], "as the host sent them")
        expect(linear.toolBoxes[0].toolTip == "Read one issue." && linear.toolBoxes[2].toolTip == nil, "the service's description as a tip")
        expect(linear.toolBoxes[1].accessibilityLabel() == "create_issue, modifica dati", "VoiceOver hears a write")
        linear.toolBoxes[1].performClick(nil)
        expect(actions.last.map { $0.0 == "linear" && $0.1 == .tool("create_issue", true) } == true && !linear.toolBoxes[1].isEnabled, "a tick posts once")
        var ticked = linear.row
        ticked.tools[1].on = true
        page.update(ticked)
        expect(shown(linear.toolList) && linear.toolBoxes[1].state == .on && linear.toolBoxes[1].isEnabled, "the answer keeps the list open")
        expect(linear.choose.title == "▾ Strumenti che Arc può usare: 2 di 3", linear.choose.title)
        expect(!shown(row("github").choose) && !shown(row("notion").choose), "no ticks before a service is connected")

        let jira = row("atlassian")
        expect(shown(jira.connect) && jira.connect.title == "Collega" && !shown(jira.tokenField), "an OAuth service opens the browser")
        jira.connect.performClick(nil)
        expect(actions.last.map { $0.0 == "atlassian" && $0.1 == .authorize } == true && !jira.connect.isEnabled, "Collega asks once")

        let sentry = row("sentry")
        expect(sentry.state.stringValue == "Non disponibile" && shown(sentry.reason) && sentry.connect.title == "Collega di nuovo", "a revoked service")

        let notion = row("notion")
        expect(notion.toggle.state == .off && !shown(notion.connect) && !shown(notion.tokenField) && notion.state.stringValue == "Spento", "off")
        notion.toggle.state = .on
        notion.toggle.sendAction(notion.toggle.action, to: notion.toggle.target)
        expect(actions.last.map { $0.0 == "notion" && $0.1 == .enable(true) } == true && !notion.toggle.isEnabled, "switching posts once")
        var on = notion.row
        on.enabled = true
        on.state = "needs_auth"
        page.update(on)
        expect(shown(notion.connect) && notion.toggle.isEnabled && notion.state.stringValue == "Da collegare", "the host's answer is shown")

        let blender = row("blender")
        expect(shown(blender.install) && blender.install.title == "Installa il connettore (v1.0.3)", "an app's connector installs from its row, off or on")
        expect(!shown(blender.writes) && !shown(blender.disconnect) && !shown(blender.uninstall) && !shown(blender.tokenField) && !shown(blender.connect),
               "no token, no browser, no writes without asking for an app")
        blender.install.performClick(nil)
        expect(actions.last.map { $0.0 == "blender" && $0.1 == .install } == true && !blender.install.isEnabled, "Installa asks once")
        var installed = blender.row
        installed.installable = false
        installed.enabled = true
        installed.state = "connected"
        page.update(installed)
        expect(shown(blender.uninstall) && !shown(blender.install) && shown(blender.after) && blender.after.stringValue == "In Blender: Preferenze › Add-on › MCP › Start.",
               "installed: what to do in Blender, and Disinstalla")
        expect(!shown(blender.writes), "every change in an app is still asked for")

        // The install's body: the plan's token after the person's yes, nothing after a no.
        let presenter = ConnectorsPresenter()
        var asked: [String] = []
        presenter.confirm = { title, text, _ in asked.append(title + "|" + text); return false }
        expect(presenter.installBody(listing.desktop[0]) == nil, "no yes, no install")
        expect(asked.count == 1 && asked[0].contains("Installare il connettore di Blender?") && asked[0].contains("• Scrive in ~/Library/Application Support/Earendel/connectors/blender.")
               && asked[0].contains("Dopo:\n• In Blender"), "the plan is shown whole: \(asked)")
        presenter.confirm = { _, _, _ in true }
        expect(presenter.installBody(listing.desktop[0])?["confirm"] as? String == "0123456789abcdef", "the yes carries the plan's token")
        expect(presenter.installBody(listing.connectors[0]).map { $0.isEmpty } == true, "a service's server needs no plan")

        let unityRow = row("unity")
        expect(shown(unityRow.install) && unityRow.install.title == "Installa in un progetto Unity (v10.3.0)…" && !shown(unityRow.uninstall), unityRow.install.title)
        var inProject = unityRow.row
        inProject.installable = false
        inProject.enabled = true
        inProject.state = "connected"
        inProject.installedProjects = ["/Users/x/Giochi/Gioco"]
        page.update(inProject)
        expect(shown(unityRow.install) && unityRow.install.title == "Aggiungi a un altro progetto…" && shown(unityRow.uninstall), "another project, or remove")
        expect(unityRow.after.stringValue.hasPrefix("Nei progetti: Gioco.") && unityRow.after.stringValue.contains("Stdio"), unityRow.after.stringValue)
        expect(!shown(unityRow.writes), "every change in Unity is asked for")

        // Scollega asks first (final26 point 45): a no sends nothing, a yes disconnects.
        let linearPresenter = ConnectorsPresenter()
        var linearRequests: [String] = []
        var disconnectAsked: [String] = []
        linearPresenter.sent = { _, path, _ in linearRequests.append(path) }
        linearPresenter.confirm = { title, _, _ in disconnectAsked.append(title); return false }
        linearPresenter.view.onAction?(listing.connectors[0], .disconnect)
        expect(disconnectAsked.count == 1 && disconnectAsked[0].hasPrefix("Scollegare") && linearRequests.isEmpty, "a no keeps the service: \(linearRequests)")
        linearPresenter.confirm = { _, _, _ in true }
        linearPresenter.view.onAction?(listing.connectors[0], .disconnect)
        expect(linearRequests.last?.hasSuffix("/disconnect") == true, "a yes disconnects: \(linearRequests)")

        // Unity: no project chosen, nothing asked of the host.
        let unityPresenter = ConnectorsPresenter()
        var requests: [(String, String)] = []
        unityPresenter.sent = { method, path, _ in requests.append((method, path)) }
        unityPresenter.pickProject = { _ in nil }
        unityPresenter.view.onAction?(listing.desktop[1], .install)
        expect(requests.isEmpty, "cancelled before any request: \(requests)")
        unityPresenter.pickProject = { $0.projects.first?.path }
        unityPresenter.view.onAction?(listing.desktop[1], .install)
        expect(requests.count == 1 && requests[0] == ("POST", "/earendel/connectors/unity/plan"), "the plan for the chosen project first: \(requests)")

        page.pendingViews[0].allow.performClick(nil)
        expect(answers.count == 1 && answers[0] == ("p1", true) && !page.pendingViews[0].refuse.isEnabled, "Consenti answers once")

        for view in page.rows {
            expect(view.accessibilityLabel()?.contains(view.row.stateText) == true, "VoiceOver hears the state of \(view.row.id)")
            expect(view.frame.height >= 60 && view.detail.frame.width > 200, "row fits: \(view.row.id) \(view.frame)")
        }
        page.close.performClick(nil)
        expect(closed == 1, "Torna alla conversazione")

        // The sidebar row: a button that opens the page, the last of the places.
        let sidebar = SessionsSidebarView(frame: .zero)
        var opened = 0
        sidebar.onConnectors = { opened += 1 }
        let side = NSView()
        side.addSubview(sidebar)
        NSLayoutConstraint.activate([
            sidebar.topAnchor.constraint(equalTo: side.topAnchor), sidebar.bottomAnchor.constraint(equalTo: side.bottomAnchor),
            sidebar.leadingAnchor.constraint(equalTo: side.leadingAnchor), sidebar.widthAnchor.constraint(equalToConstant: 260),
        ])
        let sideWindow = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 260, height: 480), styleMask: [.titled], backing: .buffered, defer: false)
        sideWindow.contentView = side
        side.layoutSubtreeIfNeeded()
        let place = sidebar.connectorsRow
        let frames = [sidebar.routinesRow, place, sidebar.search].map { $0.convert($0.bounds, to: sidebar) }
        expect(frames[0].minY >= frames[1].maxY && frames[1].minY >= frames[2].maxY, "under Routine, above the search: \(frames)")
        expect(place.frame.height == 36 && place.frame.width == sidebar.newRow.frame.width, "same row size")
        expect(place.accessibilityRole() == .button && place.accessibilityLabel() == "Connettori" && place.keycaps.isEmpty, "a button without shortcut")
        expect(place.accessibilityPerformPress() && opened == 1, "press opens the page")

        if CommandLine.arguments.count > 1 {
            let directory = URL(fileURLWithPath: CommandLine.arguments[1])
            page.show(listing)
            for (name, appearance) in [("light", NSAppearance.Name.aqua), ("dark", .darkAqua)] {
                window.appearance = NSAppearance(named: appearance)
                root.layoutSubtreeIfNeeded()
                root.displayIfNeeded()
                let rep = root.bitmapImageRepForCachingDisplay(in: root.bounds)!
                root.cacheDisplay(in: root.bounds, to: rep)
                try! rep.representation(using: .png, properties: [:])!.write(to: directory.appendingPathComponent("connectors-\(name).png"))
            }
        }
        print("PASS")
    }
}
