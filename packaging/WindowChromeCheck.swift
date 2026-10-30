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
        expect(content.hitTest(content.convert(middle, from: nil)) === drag[0], "\(name): a click in the bar reaches the strip")
        let lights = trafficLights(window)
        expect(lights.count == 3 && lights.allSatisfy { $0.minY >= safeTop - 1 }, "\(name): traffic lights in the bar: \(lights)")
        for view in descendants(content) where !view.isHiddenOrHasHiddenAncestor && view.frame.height > 0 && view.frame.width > 0 {
            guard view is NSControl || view is NSSearchField else { continue }
            let frame = inWindow(view)
            expect(frame.maxY <= safeTop + 0.5, "\(name): \(type(of: view)) \"\((view as? NSTextField)?.stringValue ?? "")\" sits in the title bar: \(frame)")
            expect(!lights.contains { $0.intersects(frame) }, "\(name): \(type(of: view)) overlaps the traffic lights")
        }
    }

    static func main() {
        _ = NSApplication.shared
        let suite = "earendel-window-chrome-check-\(getpid())"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }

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
        let right = RightColumnView(frame: .zero)
        let status = StatusBarView(frame: .zero)
        let layout = layoutWorkspace(root: root, sidebar: sidebar, chat: chat, right: right, status: status)
        layout.sidebarWidth.constant = 240
        layout.rightWidth.constant = 300
        let workWindow = window(root)
        chrome(workWindow, root, "work")
        let safeTop = workWindow.contentLayoutRect.maxY
        expect(abs(inWindow(chat).maxY - safeTop) < 0.5, "work: the chat page starts below the bar: \(inWindow(chat))")
        expect(abs(inWindow(sidebar).maxY - root.bounds.maxY) < 0.5 && abs(inWindow(right).maxY - root.bounds.maxY) < 0.5,
               "work: sidebar and right column run to the top edge")
        // Simple view: no sidebar, so the chat is the leftmost column under the traffic lights.
        layout.sidebarWidth.constant = 0
        layout.rightWidth.constant = 0
        root.layoutSubtreeIfNeeded()
        chrome(workWindow, root, "work, simple view")
        expect(!trafficLights(workWindow).contains { $0.intersects(inWindow(chat)) }, "work: the chat page is clear of the traffic lights")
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
