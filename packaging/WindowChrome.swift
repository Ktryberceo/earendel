import Cocoa

/// The Earendel window has no visible title bar: the content runs to the top edge under the
/// traffic lights, as in the approved setup design (EAR-131-UX01), and the work window looks the
/// same. The title stays set for the Window menu, Mission Control and VoiceOver, only hidden.
/// Content that must stay readable is anchored to `safeAreaLayoutGuide`, which starts below the
/// title bar; only backgrounds go above it.
enum WindowChrome {
    /// Every Earendel window is made here (tests/test_setup_screen.py fails on an `NSWindow(` or
    /// `NSPanel(` anywhere else), so none can appear with the grey title bar.
    static func window(_ rect: NSRect, style: NSWindow.StyleMask) -> NSWindow {
        let window = NSWindow(contentRect: rect, styleMask: style, backing: .buffered, defer: false)
        apply(window)
        return window
    }

    /// A panel whose content view stays its own: controls anchored to the content view's
    /// `safeAreaLayoutGuide` (or placed by frame from the bottom) stay below the bar.
    static func panel(_ rect: NSRect, style: NSWindow.StyleMask) -> NSPanel {
        let panel = NSPanel(contentRect: rect, styleMask: style, backing: .buffered, defer: false)
        apply(panel)
        if let content = panel.contentView { addDragArea(to: content) }
        return panel
    }

    static func apply(_ window: NSWindow) {
        window.styleMask.insert(.fullSizeContentView)
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
    }

    /// A strip over the title bar area of `view`, on top of its subviews, that moves the window.
    /// The sky and the sidebar under the title bar are drawn by views that do not move the window
    /// on their own (the Metal view is opaque), so the strip makes dragging explicit.
    @discardableResult
    static func addDragArea(to view: NSView) -> TitlebarDragArea {
        let area = TitlebarDragArea()
        area.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(area, positioned: .above, relativeTo: nil)
        NSLayoutConstraint.activate([
            area.topAnchor.constraint(equalTo: view.topAnchor),
            area.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            area.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            area.bottomAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor),
        ])
        return area
    }
}

/// A control meant for the title bar (the sidebar and panel toggles, the session tabs): it, and
/// everything inside it, may sit in the bar, clear of the traffic lights (WindowChromeCheck).
protocol TitlebarControl: NSView {}

final class TitlebarDragArea: NSView {
    override var mouseDownCanMoveWindow: Bool { true }

    override func mouseDown(with event: NSEvent) {
        guard let window else { return }
        if event.clickCount == 2 {
            // The double-click action chosen in System Settings › Desktop & Dock.
            switch UserDefaults.standard.string(forKey: "AppleActionOnDoubleClick") {
            case "Minimize": window.performMiniaturize(nil)
            case "None": break
            default: window.performZoom(nil)
            }
        } else {
            window.performDrag(with: event)
        }
    }

    override func isAccessibilityElement() -> Bool { false }
}
