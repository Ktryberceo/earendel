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
        let panel = ListedPanel(contentRect: rect, styleMask: style, backing: .buffered, defer: false)
        apply(panel)
        if let content = panel.contentView { addDragArea(to: content) }
        return panel
    }

    /// Opens `window` on the screen the person is on (placeWindow), instead of `center()`, which
    /// follows a saved frame or AppKit's main screen to another display.
    static func place(_ window: NSWindow) {
        let using = [NSApp.keyWindow, NSApp.mainWindow].compactMap { $0 }.first { $0 !== window && $0.isVisible }?.frame
        let screens = NSScreen.screens.map { (frame: $0.frame, visible: $0.visibleFrame) }
        window.setFrame(placeWindow(size: window.frame.size, minimum: window.minSize, screens: screens, using: using, pointer: NSEvent.mouseLocation),
                        display: false)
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

/// AppKit lists only windows that can become main in the Window menu, never a panel: Agenti, Aiuto,
/// Progetti and Verifica were missing from Finestra (G-008). A shown panel lists itself by its title
/// and leaves when hidden or closed.
final class ListedPanel: NSPanel {
    override func orderFront(_ sender: Any?) {
        super.orderFront(sender)
        list()
    }

    override func makeKeyAndOrderFront(_ sender: Any?) {
        super.makeKeyAndOrderFront(sender)
        list()
    }

    override func orderOut(_ sender: Any?) {
        NSApp.removeWindowsItem(self)
        super.orderOut(sender)
    }

    override func close() {
        NSApp.removeWindowsItem(self)
        super.close()
    }

    private func list() {
        guard !isExcludedFromWindowsMenu, !title.isEmpty else { return }
        NSApp.addWindowsItem(self, title: title, filename: false)
    }
}

final class TitlebarDragArea: NSView {
    override var mouseDownCanMoveWindow: Bool { true }

    /// A control placed under the strip (Impostazioni's ✕ at the top right) gets its own click: the
    /// strip lay above it and moved the window instead (prova guidata 2026-11-27).
    /// Only the siblings below the strip: those above it (the session tabs, the toggles) are reached
    /// before it. Returning one of them made AppKit's cursor-update forwarding loop, since a view's
    /// cursorUpdate goes to what the sibling below it hit-tests: tabs bar → strip → the bar's ✕ →
    /// the bar → strip… until the stack ran out (crash 2026-11-29 20:54).
    override func hitTest(_ point: NSPoint) -> NSView? {
        guard let parent = superview, frame.contains(point), let index = parent.subviews.firstIndex(where: { $0 === self }) else { return nil }
        for sibling in parent.subviews[..<index].reversed() where !sibling.isHidden {
            guard let view = sibling.hitTest(point), view is NSControl else { continue }
            // A plain label still moves the window.
            if let label = view as? NSTextField, !label.isEditable, !label.isSelectable { continue }
            return view
        }
        return self
    }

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

// MARK: - Where windows open

/// The work window's frame brought back inside the screen's visible area: a frame saved larger
/// than the screen (or on a screen no longer there) shrinks and moves in, never below `minimum`.
/// Live on final22: a 1646 pt frame saved during the column-drag defect reopened past the screen.
func fitWindowFrame(_ frame: CGRect, visible: CGRect?, minimum: CGSize) -> CGRect {
    guard let visible, visible.width > 0, visible.height > 0 else { return frame }
    var fitted = frame
    fitted.size.width = max(min(frame.width, visible.width), min(minimum.width, visible.width))
    fitted.size.height = max(min(frame.height, visible.height), min(minimum.height, visible.height))
    fitted.origin.x = min(max(frame.minX, visible.minX), visible.maxX - fitted.width)
    fitted.origin.y = min(max(frame.minY, visible.minY), visible.maxY - fitted.height)
    return fitted
}

/// Where a window opens: centred on the screen the person is on, the one holding the window in use
/// (`using`), else the pointer's, else the first (the menu bar's); fitted into it. final26: after a
/// clean reset the windows opened on the other display, where the person was not looking.
func placeWindow(size: CGSize, minimum: CGSize, screens: [(frame: CGRect, visible: CGRect)], using: CGRect?, pointer: CGPoint) -> CGRect {
    func screen(holding rect: CGRect) -> (frame: CGRect, visible: CGRect)? {
        screens.max { $0.frame.intersection(rect).width * $0.frame.intersection(rect).height < $1.frame.intersection(rect).width * $1.frame.intersection(rect).height }
            .flatMap { $0.frame.intersects(rect) ? $0 : nil }
    }
    let chosen = using.flatMap(screen(holding:)) ?? screens.first { $0.frame.contains(pointer) } ?? screens.first
    guard let visible = chosen?.visible else { return CGRect(origin: .zero, size: size) }
    let centred = CGRect(x: visible.midX - size.width / 2, y: visible.midY - size.height / 2, width: size.width, height: size.height)
    return fitWindowFrame(centred, visible: visible, minimum: minimum)
}
