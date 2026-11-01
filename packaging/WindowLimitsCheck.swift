import Cocoa
import WebKit

/// The work window's size limits (tests/test_window_limits.py compiles it with every app source but
/// EarendelWindow.swift): the window's content as ChatWindow builds it — sidebar, chat, project panel
/// with three terminals, ten tabs, every page that takes the chat's place — never needs more width
/// than the window's minimum, and a frame saved larger than the screen comes back inside it.
/// Live on final22: the window reopened at 1646 pt on a 1280 pt screen and would not go below 1459.
/// An offscreen window does not enforce its content's minimum, so the content is squeezed at 501
/// (just above windowSizeStayPut) and measured: that is the width a window on screen must keep.
@main
enum WindowLimitsCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    static func squeezed(_ view: NSView) -> CGFloat {
        let zero = view.widthAnchor.constraint(equalToConstant: 0)
        zero.priority = NSLayoutConstraint.Priority(501)
        zero.isActive = true
        view.layoutSubtreeIfNeeded()
        let width = view.frame.width
        zero.isActive = false
        view.layoutSubtreeIfNeeded()
        return width
    }

    static func main() {
        _ = NSApplication.shared
        let suite = "earendel-window-limits-\(getpid())"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let widths = PaneWidths(defaults: defaults)
        // The widths the defect left behind: the largest the person can save.
        widths.sidebar = 420
        widths.panel = 760
        let root = NSView()
        let sidebar = SessionsSidebarView(frame: .zero)
        let chat = WKWebView(frame: .zero, configuration: WKWebViewConfiguration())
        chat.translatesAutoresizingMaskIntoConstraints = false
        let panel = ProjectPanelView(frame: .zero)
        let layout = layoutWorkspace(root: root, sidebar: sidebar, chat: chat, right: panel, status: StatusBarView(frame: .zero), widths: widths)
        // Every page that takes the chat's place, attached as the window attaches them.
        _ = attachArtifactsPage(root: root, over: chat, client: WorkspaceClient())
        let capabilities = CapabilitiesPresenter(), memory = MemoryPresenter(), terminal = TerminalPresenter(), connectors = ConnectorsPresenter()
        capabilities.show(over: chat)
        memory.show(over: chat)
        terminal.show(over: chat, token: "")
        connectors.show(over: chat)
        let routines = RoutinesController()
        attachRoutinesPage(routines.view, root: root, over: chat)
        panel.terminals.start = { _, _, _ in nil }
        for _ in 0..<3 { panel.terminals.openShell() }
        panel.terminals.arcView = { let page = TerminalPageView(); page.embed(); return page }()
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1646, height: 900), styleMask: [.titled, .resizable, .closable], backing: .buffered, defer: false)
        WindowChrome.apply(window)
        window.minSize = NSSize(width: 760, height: 650)
        window.contentView = root
        layout.alignToggle(in: window)
        layout.showSidebar(true, sidebar, animated: false)
        layout.showPanel(true)
        layout.tabs.show((0..<10).map { .init(title: "Sessione dal titolo piuttosto lungo \($0)", state: "idle") }, active: 9)
        root.layoutSubtreeIfNeeded()

        // With every page shown, then hidden, the content never needs more than the window's minimum.
        let min = window.minSize.width
        for shown in [true, false] {
            for page in root.subviews where ["ArtifactsPageView", "CapabilitiesView", "MemoryPageView", "TerminalPageView", "ConnectorsView", "RoutinesView"]
                .contains(String(describing: type(of: page))) { page.isHidden = !shown }
            let need = squeezed(root)
            expect(need <= min, "the window can go down to \(min) with pages \(shown ? "shown" : "hidden"): its content needs \(need)")
        }
        // Closing and reopening the sidebar in a 1280 pt window shares the width inside it (final22:
        // reopening widened the window).
        window.setFrame(NSRect(x: 0, y: 0, width: 1280, height: 800), display: false)
        layout.refit()
        root.layoutSubtreeIfNeeded()
        for shown in [false, true, false, true] {
            layout.showSidebar(shown, sidebar, animated: false)
            root.layoutSubtreeIfNeeded()
            let side = shown ? sidebar.frame.width : 0, chatWidth = chat.frame.width, right = panel.frame.width
            expect(window.frame.width == 1280 && abs(side + chatWidth + right - root.bounds.width) < 1,
                   "sidebar \(shown ? "open" : "closed"): \(side) + \(chatWidth) + \(right) inside \(root.bounds.width)")
            expect(chatWidth >= CGFloat(PaneWidths.chatMin) - 0.5 && squeezed(root) <= min, "the chat keeps its minimum: \(chatWidth)")
        }
        expect(widths.sidebar == 420 && widths.panel == 760, "the person's widths stay saved")
        // Each column's own content fits its narrowest width.
        let box = NSView(frame: NSRect(x: 0, y: 0, width: 3_000, height: 900))
        for (name, view, limit) in [("pannello", panel as NSView, PaneWidths.panelRange.lowerBound), ("barra laterale", sidebar, PaneWidths.sidebarRange.lowerBound)] {
            let parent = view.superview!
            view.removeFromSuperview()
            box.addSubview(view)
            let zero = view.widthAnchor.constraint(equalToConstant: 0)
            zero.priority = NSLayoutConstraint.Priority(501)
            NSLayoutConstraint.activate([view.leadingAnchor.constraint(equalTo: box.leadingAnchor), view.topAnchor.constraint(equalTo: box.topAnchor),
                                         view.bottomAnchor.constraint(equalTo: box.bottomAnchor), zero])
            box.layoutSubtreeIfNeeded()
            expect(view.frame.width <= CGFloat(limit) + 0.5, "\(name) fits \(limit): \(view.frame.width)")
            view.removeFromSuperview()
            parent.addSubview(view)
        }

        // The saved 1646 pt frame on a 1280 pt screen comes back inside it.
        let screen = CGRect(x: 0, y: 25, width: 1280, height: 775)
        let fitted = fitWindowFrame(window.frame, visible: screen, minimum: window.minSize)
        expect(screen.contains(fitted) && fitted.width == 1280, "the saved frame fits the screen: \(fitted)")
        print("PASS")
    }
}
