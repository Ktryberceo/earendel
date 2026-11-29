import Cocoa

enum ChatSidePanel: CaseIterable {
    case changes, browser, files, terminal, activity

    func title(running: Int) -> String {
        switch self {
        case .changes: return L("Modifiche")
        case .browser: return L("Browser")
        case .files: return L("File")
        case .terminal: return L("Terminale")
        case .activity: return L("Attività in background") + (running > 0 ? " (\(running))" : "")
        }
    }
}

/// The window owns the individual views so switching tools keeps shell and browser sessions alive.
final class ChatPanelHost: NSView {
    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
    }

    required init?(coder: NSCoder) { nil }

    func place(_ view: NSView) {
        if view.superview === self { return }
        subviews.forEach { $0.removeFromSuperview() }
        view.translatesAutoresizingMaskIntoConstraints = false
        addSubview(view)
        NSLayoutConstraint.activate([
            view.leadingAnchor.constraint(equalTo: leadingAnchor), view.trailingAnchor.constraint(equalTo: trailingAnchor),
            view.topAnchor.constraint(equalTo: safeAreaLayoutGuide.topAnchor), view.bottomAnchor.constraint(equalTo: bottomAnchor)
        ])
    }

    func menu(running: Int, select: @escaping (ChatSidePanel) -> Void) -> NSMenu {
        let menu = NSMenu()
        for panel in ChatSidePanel.allCases {
            let item = FilterMenuItem(title: panel.title(running: running)) { select(panel) }
            if panel == .terminal {
                item.keyEquivalent = "t"
                item.keyEquivalentModifierMask = [.control, .command]
            }
            menu.addItem(item)
        }
        return menu
    }
}
