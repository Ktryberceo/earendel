import Carbon.HIToolbox
import Cocoa

/// The keys the menus answer to on any keyboard layout (tests/test_shortcut_keys.py compiles and
/// runs it). Live on final26 with «Italian - Pro»: AppKit's automatic key-equivalent localization
/// (macOS 12+, on by default) turned Ingrandisci's ⌘= into ⌘* and the terminal's ⌃` into ⌃<, so
/// neither ⌘= nor ⌘+ zoomed in and Impostazioni › Scorciatoie showed keys the menu did not obey.
@main
enum ShortcutKeysCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    final class Target: NSObject {
        var steps: [ZoomStep] = []
        var terminal = 0
        var tabs = 0
        var help = 0
        var copied = 0
        @objc func nextTab(_ sender: NSMenuItem) { tabs += 1 }
        @objc func showHelp(_ sender: NSMenuItem) { help += 1 }
        @objc func copyText(_ sender: NSMenuItem) { copied += 1 }
        @objc func zoomInterface(_ sender: NSMenuItem) { if let step = ZoomStep.of(sender) { steps.append(step) } }
        @objc func toggleTerminal(_ sender: NSMenuItem) { terminal += 1 }
    }

    static func main() {
        let app = NSApplication.shared
        let defaults = UserDefaults(suiteName: "earendel-shortcut-keys-\(UUID().uuidString)")!
        let target = Target()

        // The View menu as installMenus builds it: the items with a shortcut id take their keys
        // from AppShortcuts.apply, and Ingrandisci has its hidden ⌘+ beside it.
        let main = NSMenu()
        let top = NSMenuItem()
        main.addItem(top)
        let view = NSMenu(title: "Vista")
        top.submenu = view
        for id in ["newSession", "toggleTerminal", "zoomIn", "zoomOut", "zoomReset"] {
            let action = id == "toggleTerminal" ? #selector(Target.toggleTerminal(_:)) : id.hasPrefix("zoom") ? #selector(Target.zoomInterface(_:)) : nil
            let item = view.addItem(withTitle: id, action: action, keyEquivalent: "")
            item.identifier = NSUserInterfaceItemIdentifier(id)
            item.target = target
        }
        view.addItem(AppShortcuts.zoomInPlusItem(target: target, action: #selector(Target.zoomInterface(_:))))
        let tab = view.insertItem(withTitle: "Tab successiva", action: #selector(Target.nextTab(_:)), keyEquivalent: "\t", at: view.items.count - 1)
        tab.keyEquivalentModifierMask = [.control]
        tab.target = target
        // Modifica and Aiuto as installMenus builds them: the editing items carry their ids.
        let editTop = NSMenuItem()
        main.insertItem(editTop, at: 0)
        let edit = NSMenu(title: "Modifica")
        editTop.submenu = edit
        let copy = edit.addItem(withTitle: "Copia", action: #selector(Target.copyText(_:)), keyEquivalent: "c")
        copy.identifier = NSUserInterfaceItemIdentifier("copy")
        copy.target = target
        let helpTop = NSMenuItem()
        main.addItem(helpTop)
        let helpMenu = NSMenu(title: "Aiuto")
        helpTop.submenu = helpMenu
        helpMenu.addItem(withTitle: "Aiuto di Earendel", action: #selector(Target.showHelp(_:)), keyEquivalent: "?").target = target
        AppShortcuts.apply(to: main, defaults)
        func item(_ id: String) -> NSMenuItem { view.items.first { $0.identifier?.rawValue == id }! }

        // The characters chosen for what they show stay as they are, whatever the layout.
        for id in ["toggleTerminal", "zoomIn", "zoomOut", "zoomReset"] {
            expect(!item(id).allowsAutomaticKeyEquivalentLocalization, "\(id): AppKit must not remap its key on another layout")
        }
        expect(item("newSession").allowsAutomaticKeyEquivalentLocalization, "a letter keeps AppKit's localization")
        let plus = view.items.last!
        expect(plus.keyEquivalent == "+" && plus.keyEquivalentModifierMask == [.command] && !plus.allowsAutomaticKeyEquivalentLocalization,
               "⌘+ beside ⌘=: \(plus.keyEquivalent.debugDescription)")
        expect(plus.isHidden && plus.allowsKeyEquivalentWhenHidden && ZoomStep.of(plus) == .zoomIn, "⌘+ is no second Ingrandisci in the menu (final26 #13)")

        // AppKit localizes the keys when the application finishes launching (live: ⌘= became ⌘*).
        app.setActivationPolicy(.accessory)
        app.mainMenu = main
        app.finishLaunching()
        RunLoop.current.run(until: Date().addingTimeInterval(0.3))
        let keys = ["toggleTerminal", "zoomIn", "zoomOut", "zoomReset"].map { item($0).keyEquivalent }
        expect(keys == ["`", "=", "-", "0"] && plus.keyEquivalent == "+", "keys after launch on \(layout()): \(keys) + \(plus.keyEquivalent)")
        expect(item("toggleTerminal").keyEquivalentModifierMask == [.control] && item("zoomIn").keyEquivalentModifierMask == [.command], "modifiers")

        // Impostazioni › Scorciatoie shows the keys the menu answers to.
        expect(AppShortcuts.keycaps("zoomIn", defaults) == ["⌘", "="] && AppShortcuts.keycaps("toggleTerminal", defaults) == ["⌃", "`"],
               "page: \(AppShortcuts.keycaps("zoomIn", defaults)) \(AppShortcuts.keycaps("toggleTerminal", defaults))")

        // Key presses reach the zoom action. US: ⌘= and ⌘⇧= (+). Italian: + is a key of its own
        // (right of è), = is ⇧0, * is ⇧+.
        func press(_ characters: String, _ code: Int, _ modifiers: NSEvent.ModifierFlags) -> Bool {
            let event = NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: modifiers, timestamp: 0, windowNumber: 0, context: nil,
                                         characters: characters, charactersIgnoringModifiers: characters, isARepeat: false, keyCode: UInt16(code))!
            return main.performKeyEquivalent(with: event)
        }
        let zoomInPresses: [(String, String, Int, NSEvent.ModifierFlags)] = [
            ("US ⌘=", "=", kVK_ANSI_Equal, [.command]),
            ("US ⌘+ (⌘⇧=)", "+", kVK_ANSI_Equal, [.command, .shift]),
            ("IT ⌘+", "+", kVK_ANSI_RightBracket, [.command]),
            ("IT ⌘= (⌘⇧0)", "=", kVK_ANSI_0, [.command, .shift]),
            ("keypad ⌘+", "+", kVK_ANSI_KeypadPlus, [.command, .numericPad]),
        ]
        for (name, characters, code, modifiers) in zoomInPresses {
            target.steps = []
            let handled = press(characters, code, modifiers)
            expect(handled && target.steps == [.zoomIn], "\(name) zooms in: handled \(handled), steps \(target.steps)")
        }
        target.steps = []
        expect(press("-", kVK_ANSI_Slash, [.command]) && target.steps == [.zoomOut], "IT ⌘- zooms out: \(target.steps)")
        target.steps = []
        expect(press("0", kVK_ANSI_0, [.command]) && target.steps == [.zoomReset], "⌘0 resets: \(target.steps)")
        target.steps = []
        expect(!press("*", kVK_ANSI_RightBracket, [.command, .shift]) && target.steps.isEmpty, "⌘* no longer zooms: \(target.steps)")
        expect(press("`", kVK_ANSI_Grave, [.control]) && target.terminal == 1, "⌃` toggles the terminal")

        // final26 (focus in the chat): the web view took ⇧⌘? («Chat temporanea»), ⌃Tab one press in
        // two and ⌃⇧Tab always. While the focus is in the chat the menus are tried first, all but
        // Modifica, whose copy and undo stay with the page.
        let routed = AppShortcuts.routedMenus(main)
        expect(routed.map(\.title) == ["Vista", "Aiuto"], "menus tried before the chat page: \(routed.map(\.title))")
        func first(_ characters: String, _ code: Int, _ modifiers: NSEvent.ModifierFlags) -> Bool {
            let event = NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: modifiers, timestamp: 0, windowNumber: 0, context: nil,
                                         characters: characters, charactersIgnoringModifiers: characters, isARepeat: false, keyCode: UInt16(code))!
            return AppShortcuts.menuFirst(event, menus: routed)
        }
        expect(first("\t", kVK_Tab, [.control]) && target.tabs == 1, "⌃Tab reaches Tab successiva first")
        expect(first("?", kVK_ANSI_Slash, [.command, .shift]) && target.help == 1, "US ⇧⌘? opens the help first")
        expect(first("?", kVK_ANSI_Minus, [.command, .shift]) && target.help == 2, "IT ⇧⌘? (⇧⌘') opens the help first")
        expect(!first("c", kVK_ANSI_C, [.command]) && target.copied == 0, "⌘C stays with the page")
        expect(!first("a", kVK_ANSI_A, []) && !first("A", kVK_ANSI_A, [.shift]), "typing never reaches the menus first")

        // A key the person chose is a key position (a key code), so AppKit's localization applies again.
        AppShortcuts.set("zoomIn", QuickEntryShortcut(keyCode: UInt32(kVK_ANSI_K), modifiers: [.command]), defaults)
        AppShortcuts.apply(to: main, defaults)
        expect(item("zoomIn").keyEquivalent == "k" && item("zoomIn").allowsAutomaticKeyEquivalentLocalization, "a chosen key is localized")
        target.steps = []
        expect(press("+", kVK_ANSI_RightBracket, [.command]) && target.steps == [.zoomIn], "⌘+ stays beside the chosen key")
        AppShortcuts.resetAll(defaults)
        AppShortcuts.apply(to: main, defaults)
        expect(!item("zoomIn").allowsAutomaticKeyEquivalentLocalization && item("zoomIn").keyEquivalent == "=", "reset: ⌘= again")
        print("PASS")
    }

    static func layout() -> String {
        let source = TISCopyCurrentKeyboardLayoutInputSource().takeRetainedValue()
        guard let raw = TISGetInputSourceProperty(source, kTISPropertyInputSourceID) else { return "?" }
        return Unmanaged<CFString>.fromOpaque(raw).takeUnretainedValue() as String
    }
}
