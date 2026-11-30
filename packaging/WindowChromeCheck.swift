import Cocoa

/// Checks of the window without a visible title bar (WindowChrome.swift) on the setup screen, on
/// the work window's columns and on the Progetti and Verifica panels (tests/test_setup_screen.py compiles and runs it). The windows are
/// laid out but never shown; the sky is not rendered.
@main
enum WindowChromeCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    static func window(_ content: NSView) -> NSWindow {
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1100, height: 760),
                              styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "Earendel"
        WindowChrome.apply(window)
        window.contentView = content
        content.layoutSubtreeIfNeeded()
        return window
    }

    static func inWindow(_ view: NSView) -> NSRect { view.convert(view.bounds, to: nil) }

    static func descendants(_ view: NSView) -> [NSView] { view.subviews + view.subviews.flatMap(descendants) }

    /// The traffic lights in the content's coordinates (window coordinates, origin bottom left).
    static func trafficLights(_ window: NSWindow) -> [NSRect] {
        [NSWindow.ButtonType.closeButton, .miniaturizeButton, .zoomButton].compactMap { type in
            window.standardWindowButton(type).map { $0.convert($0.bounds, to: nil) }
        }
    }

    /// Common to both windows: the bar is transparent and hidden, the content covers the whole
    /// window, the traffic lights are there and usable, the top strip moves the window, and no
    /// text or control sits in the title bar.
    static func chrome(_ window: NSWindow, _ content: NSView, _ name: String) {
        expect(window.styleMask.contains(.fullSizeContentView) && window.titlebarAppearsTransparent
               && window.titleVisibility == .hidden, "\(name): title bar transparent and hidden")
        expect(!window.title.isEmpty, "\(name): the title stays for the Window menu and VoiceOver")
        let full = content.bounds
        expect(full.size == window.frame.size, "\(name): content runs to the top edge: \(full) in \(window.frame)")
        let safeTop = window.contentLayoutRect.maxY
        let bar = full.maxY - safeTop
        expect(bar > 0 && abs(content.safeAreaInsets.top - bar) < 0.5,
               "\(name): safe area starts below the title bar (\(content.safeAreaInsets.top), bar \(bar))")
        // Each traffic light the window's style offers is visible and usable.
        for (type, offered) in [(NSWindow.ButtonType.closeButton, window.styleMask.contains(.closable)),
                                (.miniaturizeButton, window.styleMask.contains(.miniaturizable)),
                                (.zoomButton, window.styleMask.contains(.resizable))] {
            let button = window.standardWindowButton(type)
            expect(button != nil && button?.isHidden == false && button?.superview != nil, "\(name): traffic light \(type.rawValue) visible")
            expect(button?.isEnabled == offered, "\(name): traffic light \(type.rawValue) usable as the style says")
        }
        let drag = content.subviews.compactMap { $0 as? TitlebarDragArea }
        expect(drag.count == 1, "\(name): one drag strip")
        let strip = inWindow(drag[0])
        expect(abs(strip.minY - safeTop) < 0.5 && abs(strip.maxY - full.maxY) < 0.5 && strip.width == full.width,
               "\(name): the strip covers the title bar: \(strip)")
        expect(drag[0].mouseDownCanMoveWindow && !drag[0].isAccessibilityElement(), "\(name): the strip moves the window, silently")
        let middle = NSPoint(x: full.midX, y: full.maxY - bar / 2)
        // Unless a control meant for the bar (a session tab) is there.
        let reached = content.hitTest(content.convert(middle, from: nil))
        expect(reached === drag[0] || sequence(first: reached, next: { $0?.superview }).contains { $0 is TitlebarControl },
               "\(name): a click in the bar reaches the strip")
        let lights = trafficLights(window)
        expect(lights.count == 3 && lights.allSatisfy { $0.minY >= safeTop - 1 }, "\(name): traffic lights in the bar: \(lights)")
        for view in descendants(content) where !view.isHiddenOrHasHiddenAncestor && view.frame.height > 0 && view.frame.width > 0 {
            guard view is NSControl || view is NSSearchField else { continue }
            let frame = inWindow(view)
            // The controls meant for the bar (sidebar and panel toggles, session tabs): inside it,
            // clear of the lights.
            if sequence(first: view, next: { $0.superview }).contains(where: { $0 is TitlebarControl }) {
                let frame = view.superview!.convert(view.alignmentRect(forFrame: view.frame), to: nil)
                expect(frame.minY >= safeTop - 0.5 && frame.maxY <= full.maxY + 0.5, "\(name): \(type(of: view)) sits in the bar: \(frame)")
                expect(!lights.contains { $0.intersects(frame) } && frame.minX >= (lights.map(\.maxX).max() ?? 0) + 4,
                       "\(name): \(type(of: view)) is clear of the traffic lights: \(frame) \(lights)")
                continue
            }
            expect(frame.maxY <= safeTop + 0.5, "\(name): \(type(of: view)) \"\((view as? NSTextField)?.stringValue ?? "")\" sits in the title bar: \(frame)")
            expect(!lights.contains { $0.intersects(frame) }, "\(name): \(type(of: view)) overlaps the traffic lights")
        }
    }

    static func main() {
        _ = NSApplication.shared
        let suite = "earendel-window-chrome-check-\(getpid())"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }

        // G-008: Agenti, Aiuto, Progetti and Verifica are panels; a panel is out of the Finestra menu by
        // default, so the menu listed only Impostazioni.
        let windows = NSMenu(title: "Finestra")
        NSApp.windowsMenu = windows
        let panel = WindowChrome.panel(NSRect(x: 0, y: 0, width: 400, height: 300), style: [.titled, .closable, .resizable])
        panel.title = "Agenti"
        panel.orderFront(nil)
        expect(windows.items.contains { $0.title == "Agenti" }, "a shown panel is listed in the Finestra menu: \(windows.items.map(\.title))")
        panel.close()
        expect(!windows.items.contains { $0.title == "Agenti" }, "and leaves it when closed: \(windows.items.map(\.title))")

        // Setup: the sky runs to the top edge, behind the traffic lights.
        let setup = SetupView(rendering: false, defaults: defaults)
        let setupWindow = window(setup)
        chrome(setupWindow, setup, "setup")
        expect(inWindow(setup.backdrop) == setup.bounds, "setup: the sky fills the window, title bar included: \(inWindow(setup.backdrop))")
        expect(setup.subviews.last === setup.dragArea, "setup: the strip is above the sky")

        // Work window: sidebar and right column run to the top, the chat page starts below the bar.
        let root = NSView()
        let sidebar = SessionsSidebarView(frame: .zero)
        let chat = NSView()
        chat.translatesAutoresizingMaskIntoConstraints = false
        let right = { let panel = NSView(); panel.translatesAutoresizingMaskIntoConstraints = false; return panel }()
        let status = StatusBarView(frame: .zero)
        let layout = layoutWorkspace(root: root, sidebar: sidebar, chat: chat, right: right, status: status, widths: PaneWidths(defaults: defaults))
        layout.showSidebar(true, sidebar, animated: false)
        layout.rightWidth.constant = 300
        let workWindow = window(root)
        layout.alignToggle(in: workWindow)
        root.layoutSubtreeIfNeeded()
        chrome(workWindow, root, "work")
        // The sidebar toggle: sidebar.left beside the traffic lights, reached by a click, ⌃⌘S in its help.
        let toggle = layout.toggle
        expect(toggle.toolTip == "Nascondi barra laterale (⌃⌘S)" && toggle.accessibilityLabel() == "Nascondi barra laterale", "toggle help: \(toggle.toolTip ?? "")")
        let toggleCenter = NSPoint(x: inWindow(toggle).midX, y: inWindow(toggle).midY)
        expect(root.hitTest(root.convert(toggleCenter, from: nil)) === toggle, "a click on the toggle reaches it, not the drag strip")
        var toggled = 0
        let counter = ActionCounter { toggled += 1 }
        toggle.target = counter
        toggle.action = #selector(ActionCounter.fire(_:))
        toggle.performClick(nil)
        expect(toggled == 1, "the toggle sends its action")
        // Collapsed: the chat takes the whole width, the toggle stays, the column is hidden.
        let chatExpanded = inWindow(chat)
        layout.showSidebar(false, sidebar, animated: false)
        root.layoutSubtreeIfNeeded()
        expect(inWindow(chat).minX == 0 && inWindow(chat).width == chatExpanded.width + 260 && sidebar.isHidden,
               "collapsed: the chat uses the full width: \(inWindow(chat)) was \(chatExpanded)")
        expect(!toggle.isHidden && toggle.toolTip == "Mostra barra laterale (⌃⌘S)", "collapsed: the toggle offers to show it")
        chrome(workWindow, root, "work, sidebar collapsed")
        // No band at the top: the chat's colour continues under the title bar, over the chat's width.
        let strips = root.subviews.compactMap { $0 as? ChatTitleStrip }
        expect(strips.count == 1, "one strip above the chat")
        let strip = inWindow(strips[0]), page = inWindow(chat)
        expect(strip.minX == page.minX && strip.width == page.width && abs(strip.minY - page.maxY) < 0.5
               && abs(strip.maxY - root.bounds.maxY) < 0.5, "collapsed: the strip fills the bar above the chat: \(strip) over \(page)")
        expect(!trafficLights(workWindow).contains { $0.intersects(inWindow(chat)) }, "collapsed: the chat page is clear of the traffic lights")
        layout.showSidebar(true, sidebar, animated: false)
        root.layoutSubtreeIfNeeded()
        expect(inWindow(chat) == chatExpanded && !sidebar.isHidden && inWindow(sidebar).width == 260, "expanded again: \(inWindow(sidebar))")
        let stripExpanded = inWindow(strips[0])
        expect(stripExpanded.minX == chatExpanded.minX && stripExpanded.width == chatExpanded.width, "expanded: the strip follows the chat")
        let safeTop = workWindow.contentLayoutRect.maxY
        expect(abs(inWindow(chat).maxY - safeTop) < 0.5, "work: the chat page starts below the bar: \(inWindow(chat))")
        expect(abs(inWindow(sidebar).maxY - root.bounds.maxY) < 0.5 && abs(inWindow(right).maxY - root.bounds.maxY) < 0.5,
               "work: sidebar and right column run to the top edge")
        // Simple view: no sidebar, so the chat is the leftmost column under the traffic lights.
        layout.showSidebar(false, sidebar, animated: false)
        layout.rightWidth.constant = 0
        root.layoutSubtreeIfNeeded()
        chrome(workWindow, root, "work, simple view")
        expect(!trafficLights(workWindow).contains { $0.intersects(inWindow(chat)) }, "work: the chat page is clear of the traffic lights")
        tabsAndEdges(layout, root: root, chat: chat, sidebar: sidebar, right: right, window: workWindow, defaults: defaults)
        sidePanelTabs()
        layout.bottomToggle.shortcut = "⌥T"
        layout.showTerminal(true)
        expect(layout.bottomToggle.toolTip == "Nascondi il terminale (⌥T)", "a remapped terminal toggle")
        layout.bottomToggle.shortcut = ""
        expect(layout.bottomToggle.toolTip == "Nascondi il terminale", "a disabled shortcut has no key hint")
        layout.showTerminal(false)
        let previousLanguage = L10n.language
        for language in ["it", "en"] {
            L10n.language = language
            narrowSectionTitles()
        }
        L10n.language = previousLanguage
        let ready = ["line": "Arc ready", "tone": "ready"]
        status.turn.receive(id: "m", chat: "current", line: "Searching…", title: "Current question")
        status.update(status: ready, mode: .simple, chat: "current", project: nil)
        let labels = status.subviews.compactMap { $0 as? NSTextField }
        expect(labels.contains { $0.stringValue == "Searching…" } && !labels.contains { $0.stringValue == "Arc ready" },
               "a service poll during a turn preserves the shown chat's activity")
        status.update(status: ready, mode: .simple, chat: "other", project: nil)
        expect(labels.contains { $0.stringValue == "Arc ready" } && !labels.contains { $0.stringValue == "Searching…" },
               "switching chats restores the service line immediately")
        // The chat's project in the status bar, and from it Annulla questo lavoro (final22: never shown).
        status.update(status: ["line": "Arc pronto · Light", "tone": "ready"], mode: .simple, chat: "c1", project: "progetto-orto")
        root.layoutSubtreeIfNeeded()
        let projectFrame = inWindow(status.project)
        expect(!status.project.isHidden && status.project.stringValue == "progetto-orto" && projectFrame.width > 40
               && root.bounds.contains(projectFrame), "the project shows in the bar: \(projectFrame)")
        var projectMenus = 0
        status.onProject = { _ in projectMenus += 1 }
        status.projectButton.performClick(nil)
        expect(projectMenus == 1 && status.projectButton.toolTip?.contains("annulla") == true, "a click on it opens the project's menu (Annulla questo lavoro)")
        status.update(status: ["line": "Arc pronto · Light", "tone": "ready"], mode: .simple, chat: nil, project: nil)
        expect(status.project.isHidden && status.projectButton.isHidden, "no project: nothing to click")
        // The status bar's downloads chip (EAR-132), on the host's fixture.
        let fixture = #"{"downloads_on": true, "active": "qwen3.6:35b-coding", "models": [{"name": "qwen3.5:9b", "label": "Arc Light", "role": "light", "state": "loaded", "usable": true, "done_bytes": 6550000000, "total_bytes": 6550000000, "speed_bps": 0, "eta_s": null, "error": null}, {"name": "qwen3.6:35b-coding", "label": "Arc Heavy", "role": "heavy", "state": "downloading", "usable": false, "done_bytes": 10180000000, "total_bytes": 22620000000, "speed_bps": 41000000, "eta_s": 303, "error": null}]}"#
        var hostStatus: [String: Any] = ["line": "Arc pronto · Light", "tone": "ready",
                                         "activity": "Scarico Arc Heavy · 45% · circa 6 min · intanto risponde Arc Light",
                                         "downloads": try! JSONSerialization.jsonObject(with: Data(fixture.utf8))]
        status.update(status: hostStatus, mode: .simple, chat: nil, project: nil)
        root.layoutSubtreeIfNeeded()
        let texts = descendants(status).compactMap { ($0 as? NSTextField)?.stringValue }
        expect(!status.downloadsChip.isHidden && status.downloadsChip.title == "Arc Heavy · 45% · 41,0 MB/s · circa 5 min",
               "chip: \(status.downloadsChip.title)")
        expect(!texts.contains { $0.hasPrefix("Scarico") }, "the activity text does not repeat the chip: \(texts)")
        expect(!status.downloadsPause.isHidden && status.downloadsPause.toolTip == "Metti in pausa i download", "pause offered")
        expect(inWindow(status.downloadsChip).width > 0 && root.bounds.contains(status.convert(status.downloadsChip.frame, to: root)),
               "the chip fits in the bar")
        var paused: Bool?
        status.onPauseDownloads = { paused = $0 }
        status.downloadsPause.performClick(nil)
        expect(paused == true, "the button asks to pause")
        status.pauseAvailable = false
        expect(status.downloadsPause.isHidden, "no engine (404): no pause button")
        hostStatus["downloads"] = nil
        status.update(status: hostStatus, mode: .simple, chat: nil, project: nil)
        expect(status.downloadsChip.isHidden && status.downloads == nil, "no downloads key: no chip")

        // The other windows: Progetti and Verifica, laid out as built (never shown).
        let known = Set(NSApp.windows.map(ObjectIdentifier.init))
        let developer = DeveloperWindow()
        let verification = VerificationWindow()
        let panels = NSApp.windows.filter { !known.contains(ObjectIdentifier($0)) }
        expect(panels.count == 2, "Progetti and Verifica panels: \(panels.map(\.title))")
        for panel in panels {
            let content = panel.contentView!
            content.layoutSubtreeIfNeeded()
            chrome(panel, content, panel.title)
        }
        withExtendedLifetime((developer, verification)) {}
        print("PASS")
    }
}

extension WindowChromeCheck {
    /// The session tabs and the panel toggle in the bar; the two edges that resize the columns.
    static func tabsAndEdges(_ layout: WorkspaceLayout, root: NSView, chat: NSView, sidebar: NSView, right: NSView, window: NSWindow, defaults: UserDefaults) {
        layout.showSidebar(true, sidebar, animated: false)
        layout.showPanel(true)
        let tabs = layout.tabs
        tabs.show([.init(title: "Spese di ottobre", state: "working"), .init(title: "Nuova sessione", state: "idle")], active: 1)
        root.layoutSubtreeIfNeeded()
        chrome(window, root, "work, tabs and panel")
        expect(tabs.tabViews.count == 2 && !tabs.tabViews[0].active && tabs.tabViews[1].active, "two tabs, the second shown")
        let first = inWindow(tabs.tabViews[0]), panelToggle = inWindow(layout.panelToggle)
        expect(first.minX >= inWindow(chat).minX && inWindow(tabs).maxX <= inWindow(chat).maxX && inWindow(tabs).maxX <= panelToggle.minX,
               "the tabs stay over the chat, left of the panel toggle: \(inWindow(tabs)) chat \(inWindow(chat)) toggle \(panelToggle)")
        expect(panelToggle.maxX <= root.bounds.maxX && layout.panelToggle.toolTip == "Nascondi il pannello laterale (⌥⌘B)", "the panel toggle: \(layout.panelToggle.toolTip ?? "")")
        // The three toggles at the bar's right end (removed by c685963c, back 2026-11-30): sessions,
        // bottom section, side panel, right to left the panel at 8 pt from the edge, 28 pt wide, 4 pt apart.
        let trio = [layout.sessionsToggle, layout.bottomToggle, layout.panelToggle]
        let frames = trio.map(inWindow)
        let near = { (a: CGFloat, b: CGFloat) in abs(a - b) <= 1 }
        expect(frames.allSatisfy { near($0.width, 28) && $0.size == frames[2].size && $0.minY == frames[2].minY && $0.midY >= inWindow(chat).maxY && $0.midY <= root.bounds.maxY },
               "the toggles sit in the bar, 28 pt wide: \(frames) chat \(inWindow(chat))")
        expect(near(frames[2].maxX, root.bounds.maxX - 8) && near(frames[1].maxX, frames[2].minX - 4) && near(frames[0].maxX, frames[1].minX - 4),
               "sessions, bottom, panel, 4 pt apart: \(frames)")
        expect(inWindow(tabs).maxX <= frames[0].minX, "the tabs end before the toggles: \(inWindow(tabs)) \(frames[0])")
        expect(trio.allSatisfy { $0.image != nil } && Set(trio.map { PanelToggleButton.symbol($0.kind) }).count == 3, "three distinct symbols")
        for (button, frame) in zip(trio, frames) {
            expect(root.hitTest(root.convert(NSPoint(x: frame.midX, y: frame.midY), from: nil)) === button, "a click reaches \(button.kind), not the drag strip")
        }
        expect(layout.sessionsToggle.shown && layout.sessionsToggle.toolTip == "Nascondi barra laterale (⌃⌘S)"
               && !layout.bottomToggle.shown && layout.bottomToggle.toolTip == "Mostra il terminale (⌃⌘T)"
               && layout.panelToggle.shown && layout.panelToggle.contentTintColor == EarendelPalette.accent,
               "the state they show: \(trio.map { ($0.shown, $0.toolTip ?? "") })")
        layout.showTerminal(true)
        layout.showSidebar(false, sidebar, animated: false)
        expect(layout.bottomToggle.shown && layout.bottomToggle.toolTip == "Nascondi il terminale (⌃⌘T)"
               && !layout.sessionsToggle.shown && layout.sessionsToggle.toolTip == "Mostra barra laterale (⌃⌘S)"
               && layout.sessionsToggle.contentTintColor == SidebarPalette.quiet, "on and off follow the layout")
        layout.showTerminal(false)
        layout.showSidebar(true, sidebar, animated: false)
        root.layoutSubtreeIfNeeded()
        var pressed: [String] = []
        for button in trio {
            let counter = ActionCounter { pressed.append("\(button.kind)") }
            button.target = counter
            button.action = #selector(ActionCounter.fire(_:))
            button.performClick(nil)
            withExtendedLifetime(counter) {}
            button.target = nil
            button.action = nil
        }
        expect(pressed == ["sessions", "bottom", "panel"], "each button sends its action: \(pressed)")
        // The panel's expand button: the panel takes the width beside the sessions, the chat and its
        // tabs step aside; again, and everything is back.
        let narrowPanel = inWindow(right).width
        layout.panelExpanded = true
        root.layoutSubtreeIfNeeded()
        expect(near(inWindow(right).minX, inWindow(sidebar).maxX) && chat.isHidden && tabs.isHidden,
               "expanded: the panel beside the sessions \(inWindow(right)) sidebar \(inWindow(sidebar))")
        layout.panelExpanded = false
        root.layoutSubtreeIfNeeded()
        expect(near(inWindow(right).width, narrowPanel) && !chat.isHidden && !tabs.isHidden, "back: \(inWindow(right).width) vs \(narrowPanel)")
        var selected: Int?, closed: Int?, added = 0
        tabs.onSelect = { selected = $0 }
        tabs.onClose = { closed = $0 }
        tabs.onNew = { added += 1 }
        let middle = NSPoint(x: first.midX - 20, y: first.midY)
        expect(root.hitTest(root.convert(middle, from: nil)) === tabs.tabViews[0], "a click on a tab reaches the tab, not its label or the drag strip")
        _ = tabs.tabViews[0].accessibilityPerformPress()
        expect(selected == 0, "a tab shows its session")
        tabs.tabViews[1].close.performClick(nil)
        expect(closed == 1, "the shown tab's close button closes it")
        expect(tabs.tabViews[0].close.isHidden && !tabs.tabViews[1].close.isHidden, "close shows on the shown tab, the others on hover")
        tabs.newTab.performClick(nil)
        expect(added == 1, "+ opens a new session")
        // 42: a tab's right click asks the window for that session's menu (Rinomina, Elimina, Chiudi).
        var asked: Int?
        tabs.onMenu = { index in asked = index; let menu = NSMenu(); menu.addItem(withTitle: "Rinomina…", action: nil, keyEquivalent: ""); return menu }
        let rightClick = NSEvent.mouseEvent(with: .rightMouseDown, location: .zero, modifierFlags: [], timestamp: 0, windowNumber: 0, context: nil,
                                            eventNumber: 0, clickCount: 1, pressure: 1)!
        expect(tabs.tabViews[0].menu(for: rightClick)?.items.first?.title == "Rinomina…" && asked == 0, "a tab's menu")
        let empty = NSPoint(x: inWindow(tabs).maxX - 4, y: first.midY)
        expect(inWindow(tabs.newTab).maxX < empty.x, "room after +")
        expect(root.hitTest(root.convert(empty, from: nil)) is TitlebarDragArea, "an empty part of the tab bar moves the window")
        // 2026-11-29 20:54 crash: the pointer over a tab's ✕ (or +) recursed until the stack ran out.
        // A view's cursorUpdate goes to what the sibling below it hit-tests: the tabs bar, above the
        // strip, reached the strip, which returned the bar's own button, whose chain reached the bar.
        let closeButton = tabs.tabViews[1].close
        let points: [(String, NSPoint)] = [
            ("a tab's close button", closeButton.convert(NSPoint(x: closeButton.bounds.midX, y: closeButton.bounds.midY), to: nil)),
            ("+", inWindow(tabs.newTab).center), ("a tab", middle), ("the empty strip", empty),
            ("a toggle", frames[0].center),
        ]
        for (name, point) in points {
            for view in [root.hitTest(root.convert(point, from: nil)), tabs, drag(root)].compactMap({ $0 }) {
                expect(cursorUpdateStaysFinite(view, at: point, in: window), "a cursor update at \(name) from \(type(of: view)) ends")
            }
        }
        // A control under the strip (Settings' ✕) still gets the pointer, without a loop either.
        let under = NSButton(title: "✕", target: nil, action: nil)
        under.frame = NSRect(origin: root.convert(empty, from: nil), size: .zero).insetBy(dx: -6, dy: -6)
        root.addSubview(under, positioned: .below, relativeTo: nil)
        expect(root.hitTest(root.convert(empty, from: nil)) === under, "a control under the strip gets its click")
        expect(cursorUpdateStaysFinite(under, at: empty, in: window) && cursorUpdateStaysFinite(tabs, at: empty, in: window)
               && cursorUpdateStaysFinite(drag(root)!, at: empty, in: window), "a cursor update over a control under the strip ends")
        under.removeFromSuperview()
        // Many tabs: they shrink to their minimum and the shown one stays in sight.
        tabs.show((0..<10).map { .init(title: "Sessione \($0)", state: "idle") }, active: 9)
        root.layoutSubtreeIfNeeded()
        let last = inWindow(tabs.tabViews[9])
        expect(last.width >= SessionTabsBar.minTab - 0.5 && last.maxX <= inWindow(tabs).maxX + 0.5, "the shown tab stays visible: \(last) in \(inWindow(tabs))")
        // Collapsed sidebar: the tabs start after the sidebar toggle, clear of the traffic lights.
        layout.showSidebar(false, sidebar, animated: false)
        root.layoutSubtreeIfNeeded()
        expect(inWindow(tabs).minX >= inWindow(layout.toggle).maxX + 7.5, "collapsed: the tabs start after the toggle: \(inWindow(tabs)) \(inWindow(layout.toggle))")
        expect(layout.sidebarEdge.isHidden, "no edge to drag while the sidebar is hidden")
        chrome(window, root, "work, tabs, sidebar collapsed")
        layout.showSidebar(true, sidebar, animated: false)
        root.layoutSubtreeIfNeeded()
        // The edges: dragging resizes and saves, within the limits, the chat keeps its minimum.
        let edge = inWindow(layout.sidebarEdge)
        expect(abs(edge.midX - inWindow(sidebar).maxX) < 0.5 && edge.width == 8 && !layout.sidebarEdge.isHidden, "the sidebar edge sits on its border: \(edge)")
        expect(abs(inWindow(layout.panelEdge).midX - inWindow(right).minX) < 0.5, "the panel edge sits on its border")
        expect(inWindow(right).width == 280 && !right.isHidden, "the panel opens at its default width: \(inWindow(right))")
        layout.sidebarEdge.onDrag?(310)
        root.layoutSubtreeIfNeeded()
        expect(inWindow(sidebar).width == 310 && inWindow(chat).minX == 310, "the sidebar follows the drag: \(inWindow(sidebar))")
        layout.sidebarEdge.onDrag?(20)
        root.layoutSubtreeIfNeeded()
        expect(inWindow(sidebar).width == 200, "not below its minimum")
        layout.panelEdge.onDrag?(root.bounds.width - 420)
        root.layoutSubtreeIfNeeded()
        expect(inWindow(right).width == 420 && inWindow(chat).maxX == inWindow(right).minX, "the panel follows the drag: \(inWindow(right))")
        layout.panelEdge.onDrag?(0)
        root.layoutSubtreeIfNeeded()
        expect(inWindow(chat).width >= CGFloat(PaneWidths.chatMin) - 0.5, "the chat keeps its minimum: \(inWindow(chat))")
        let saved = PaneWidths(defaults: defaults)
        expect(saved.sidebar == 200 && abs(saved.panel - Double(inWindow(right).width)) < 0.5, "both widths saved: \(saved.sidebar) \(saved.panel)")
        layout.panelEdge.onReset?()
        layout.sidebarEdge.onReset?()
        root.layoutSubtreeIfNeeded()
        expect(inWindow(sidebar).width == 260 && inWindow(right).width == 280, "a double click goes back to the defaults")
        // A narrow window: the panel gives way first, then the sidebar; the saved widths stay.
        saved.sidebar = 400
        saved.panel = 600
        var frame = window.frame
        frame.size.width = 900
        window.setFrame(frame, display: false)
        layout.refit()
        root.layoutSubtreeIfNeeded()
        expect(inWindow(right).width == 240 && inWindow(sidebar).width == 280 && inWindow(chat).width == 380,
               "narrow: \(inWindow(sidebar).width) | \(inWindow(chat).width) | \(inWindow(right).width)")
        expect(PaneWidths(defaults: defaults).sidebar == 400, "fitting does not overwrite the person's width")
        frame.size.width = 1100
        window.setFrame(frame, display: false)
        layout.refit()
        layout.showPanel(false)
        root.layoutSubtreeIfNeeded()
        expect(right.isHidden && inWindow(chat).maxX == root.bounds.maxX && layout.panelEdge.isHidden && layout.panelToggle.toolTip == "Mostra il pannello laterale (⌥⌘B)",
               "closed panel: the chat runs to the edge")
        saved.sidebar = 260
        layout.refit()
        tabs.show([], active: -1)
        root.layoutSubtreeIfNeeded()
    }
}

extension NSRect {
    var center: NSPoint { NSPoint(x: midX, y: midY) }
}

func drag(_ root: NSView) -> TitlebarDragArea? { root.subviews.compactMap { $0 as? TitlebarDragArea }.first }

/// How deep cursorUpdate(with:) is nested; past `cursorLimit` the forwarding is a loop and the
/// check stops it (the app ran out of stack at 37,308 levels).
var cursorDepth = 0
var cursorLooped = false
let cursorLimit = 64

extension NSView {
    @objc func countedCursorUpdate(with event: NSEvent) {
        cursorDepth += 1
        defer { cursorDepth -= 1 }
        if cursorDepth > cursorLimit { cursorLooped = true; return }
        countedCursorUpdate(with: event)  // the original, after the exchange
    }
}

/// Delivers a cursor update at `point` (window coordinates) to `view`, as AppKit's tracking-area
/// manager does when the pointer moves or the display cycle refreshes the cursor.
func cursorUpdateStaysFinite(_ view: NSView, at point: NSPoint, in window: NSWindow) -> Bool {
    struct Once { static let exchanged: Void = {
        method_exchangeImplementations(class_getInstanceMethod(NSView.self, #selector(NSView.cursorUpdate(with:)))!,
                                       class_getInstanceMethod(NSView.self, #selector(NSView.countedCursorUpdate(with:)))!)
    }() }
    _ = Once.exchanged
    let event = NSEvent.enterExitEvent(with: .cursorUpdate, location: point, modifierFlags: [], timestamp: 0, windowNumber: window.windowNumber,
                                       context: nil, eventNumber: 0, trackingNumber: 0, userData: nil)!
    cursorLooped = false
    view.cursorUpdate(with: event)
    return !cursorLooped
}

/// A target for checking that a control sends its action.
final class ActionCounter: NSObject {
    let body: () -> Void
    init(_ body: @escaping () -> Void) { self.body = body }
    @objc func fire(_ sender: Any?) { body() }
}

extension WindowChromeCheck {
    static func narrowSectionTitles() {
        let host = ChatPanelHost(frame: .zero)
        let width = CGFloat(PaneWidths.panelRange.lowerBound)
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: width, height: 400),
                              styleMask: [.titled], backing: .buffered, defer: false)
        window.contentView = host
        host.clearable = true
        host.unsaved = [.files]
        var tabs = ChatPanelTabs()
        ChatSidePanel.allCases.forEach { tabs.show($0) }
        for section in ChatSidePanel.allCases {
            tabs.show(section)
            host.show(tabs)
            host.layoutSubtreeIfNeeded()
            let selected = host.strip.tabViews[tabs.open.firstIndex(of: section)!]
            expect(!selected.isHidden && selected.title.frame.width >= selected.title.intrinsicContentSize.width - 1,
                   "\(L10n.language) \(section.title): label needs \(selected.title.intrinsicContentSize.width) pt, has \(selected.title.frame.width)")
        }
        withExtendedLifetime(window) {}
    }

    /// The side panel (founder, 2026-11-30): one panel, each open section a tab with its icon, «+»
    /// lists every section with its keys and live counts, the tabs are remembered, the last one closed
    /// closes nothing by itself (the window decides), a malformed saved value is a safe default.
    static func sidePanelTabs() {
        let host = ChatPanelHost(frame: NSRect(x: 0, y: 0, width: 360, height: 600))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 360, height: 600), styleMask: [.titled, .resizable], backing: .buffered, defer: false)
        WindowChrome.apply(window)
        window.contentView = host
        var tabs = ChatPanelTabs()
        tabs.show(.changes)
        tabs.show(.files)
        tabs.show(.activity)
        tabs.show(.files)
        expect(tabs.open == [.changes, .files, .activity] && tabs.selected == .files, "tabs open side by side, a second open shows the same tab: \(tabs)")
        host.show(tabs)
        host.layoutSubtreeIfNeeded()
        let views = host.strip.tabViews
        expect(views.map(\.title.stringValue) == ["Modifiche", "File", "Attività in background"] && views[1].active && !views[0].active,
               "one tab per open section, the shown one active: \(views.map(\.title.stringValue))")
        expect(views.allSatisfy { $0.markWidth == 14 }, "each tab has its icon")
        var chosen: [ChatSidePanel] = [], closed: [ChatSidePanel] = []
        var menuAsked = 0, hidden = 0, expanded = 0
        host.onSelect = { chosen.append($0) }
        host.onClose = { closed.append($0) }
        host.onMenu = { _ in menuAsked += 1 }
        host.onHide = { hidden += 1 }
        host.onExpand = { expanded += 1 }
        views[2].onSelect?()
        views[0].onClose?()
        host.strip.newTab.performClick(nil)
        host.hide.performClick(nil)
        host.expand.performClick(nil)
        expect(chosen == [.activity] && closed == [.changes] && menuAsked == 1 && hidden == 1 && expanded == 1,
               "a tab, its ×, «+», hide and expand reach the window: \(chosen) \(closed) \(menuAsked) \(hidden) \(expanded)")
        expect(host.clear.isHidden && host.hide.toolTip == "Nascondi il pannello laterale" && host.expand.toolTip == "Allarga il pannello", "clear only where it applies")
        host.clearable = true
        host.expanded = true
        expect(!host.clear.isHidden && host.expand.toolTip == "Riduci il pannello", "clear on, expand says it shrinks back")
        // Placing a section replaces the one before; the same view twice stays.
        let a = NSView(), b = NSView()
        host.place(a); host.place(b); host.place(b)
        expect(host.content.subviews == [b] && host.placed === b && a.superview == nil, "one section shown at a time")
        // The «+» menu: every section, a divider before the background activity, keys ⌥⌘1…5, counts.
        var picked: ChatSidePanel?
        let menu = ChatPanelHost.menu(counts: ChatPanelCounts(added: 12, removed: 3, running: 2, project: true), open: [.files]) { picked = $0 }
        let items = menu.items.filter { !$0.isSeparatorItem }
        expect(items.map { $0.identifier?.rawValue ?? "" } == ["panelChanges", "panelBrowser", "panelFiles", "panelTerminal", "panelActivity"]
               && items.map(\.title).map { $0.components(separatedBy: "   ")[0] } == ["Modifiche", "Browser", "File", "Terminale", "Attività in background"]
               && menu.items[4].isSeparatorItem, "the sections in order, a divider before the activity: \(menu.items.map(\.title))")
        expect(items.map(\.keyEquivalent) == ["1", "2", "3", "4", "5"] && items.allSatisfy { $0.keyEquivalentModifierMask == [.command, .option] && $0.image != nil },
               "keys and icons: \(items.map(\.keyEquivalent))")
        expect(items[0].attributedTitle?.string == "Modifiche   +12 −3" && items[4].attributedTitle?.string == "Attività in background   2 in corso",
               "live counts: \(items.map { $0.attributedTitle?.string ?? "" })")
        expect(items[2].state == .on && items[0].state == .off, "the open section is checked")
        // Live 2026-11-30 (dist-alpha-ac85df72): the menu showed no count on any row. The open chat's
        // project always has its total, +0 −0 included; the jobs running always say how many; the
        // row's plain title (what accessibility reads) carries the same words.
        let quiet = ChatPanelHost.menu(counts: ChatPanelCounts(), open: []) { _ in }
        expect(quiet.items[0].attributedTitle?.string == "Modifiche" && quiet.items[5].attributedTitle?.string == "Attività in background   0 in corso",
               "no project: no lines to count; the jobs running, 0 included: \(quiet.items.map { $0.attributedTitle?.string ?? "" })")
        let still = ChatPanelHost.menu(counts: ChatPanelCounts(project: true), open: []) { _ in }
        expect(still.items[0].attributedTitle?.string == "Modifiche   +0 −0" && still.items[0].title == "Modifiche   +0 −0",
               "a project with no change: +0 −0, in the title too: \(still.items[0].title)")
        _ = (items[3] as? FilterMenuItem).map { menu.performActionForItem(at: menu.index(of: $0)) }
        expect(picked == .terminal, "a row opens its section")
        // Closing: the right neighbour shows, then the left, then none.
        var closing = ChatPanelTabs(open: [.changes, .files, .activity], selected: .files)
        closing.close(.files)
        expect(closing.selected == .activity, "the right neighbour")
        closing.close(.activity)
        expect(closing.selected == .changes, "then the left")
        closing.close(.changes)
        expect(closing.open.isEmpty && closing.selected == nil, "none left")
        // Remembered across launches; a malformed or unknown saved value is a safe default.
        let defaults = UserDefaults(suiteName: "earendel-panel-tabs-\(getpid())")!
        defer { defaults.removePersistentDomain(forName: "earendel-panel-tabs-\(getpid())") }
        tabs.save(defaults)
        expect(ChatPanelTabs(defaults) == tabs, "read back as saved")
        defaults.set(["files", "nonsense", "files", "terminal"], forKey: ChatPanelTabs.openKey)
        defaults.set("gone", forKey: ChatPanelTabs.selectedKey)
        let odd = ChatPanelTabs(defaults)
        expect(odd.open == [.files, .terminal] && odd.selected == .files, "unknown left out, duplicates once: \(odd)")
        defaults.set(42, forKey: ChatPanelTabs.openKey)
        expect(ChatPanelTabs(defaults).open.isEmpty, "a malformed value: no tabs, no crash")
        withExtendedLifetime(window) {}
    }
}
