import Carbon.HIToolbox
import Cocoa

/// Impostazioni › Scorciatoie: every keyboard shortcut of the app's menus, plus the dictation key of
/// Quick Entry, each remappable. A choice is saved in `EarendelShortcuts` ([id: "command+45"], ""
/// for none); a missing id means the default, so nothing changes until the person picks. The menus
/// are built with each item's id (installMenus) and take their keys from `AppShortcuts.apply`.
/// The global Quick Entry shortcut keeps its own store (QuickEntryHotKeyCenter) and its row.
struct AppShortcut: Equatable {
    var id: String
    var title: String
    var group: String
    var standard: QuickEntryShortcut?

    init(_ id: String, _ title: String, _ group: String, _ key: Int?, _ modifiers: NSEvent.ModifierFlags = [.command]) {
        self.id = id
        self.title = title
        self.group = group
        standard = key.map { QuickEntryShortcut(keyCode: UInt32($0), modifiers: modifiers) }
    }
}

/// View › Ingrandisci, Rimpicciolisci, Dimensione reale: the step comes from the menu item (its id,
/// or the represented object of ⌘+, Ingrandisci's second key), never from the key assigned to it.
/// Live on final26: after a shortcut was changed, Rimpicciolisci zoomed in.
enum ZoomStep: String {
    case zoomIn, zoomOut, zoomReset

    static func of(_ item: NSMenuItem) -> ZoomStep? {
        ZoomStep(rawValue: item.identifier?.rawValue ?? "") ?? (item.representedObject as? String).flatMap(ZoomStep.init(rawValue:))
    }
}

enum AppShortcuts {
    static let key = "EarendelShortcuts"

    /// In the order of the menus; the defaults are the keys the app had before this page.
    static let all: [AppShortcut] = [
        AppShortcut("settings", L("Impostazioni"), "Earendel", kVK_ANSI_Comma),
        AppShortcut("hide", L("Nascondi Earendel"), "Earendel", kVK_ANSI_H),
        AppShortcut("quit", L("Esci da Earendel"), "Earendel", kVK_ANSI_Q),
        AppShortcut("undo", L("Annulla", context: "undo"), L("Modifica"), kVK_ANSI_Z),
        AppShortcut("redo", L("Ripristina", context: "redo"), L("Modifica"), kVK_ANSI_Z, [.command, .shift]),
        AppShortcut("cut", L("Taglia"), L("Modifica"), kVK_ANSI_X),
        AppShortcut("copy", L("Copia"), L("Modifica"), kVK_ANSI_C),
        AppShortcut("paste", L("Incolla"), L("Modifica"), kVK_ANSI_V),
        AppShortcut("selectAll", L("Seleziona tutto"), L("Modifica"), kVK_ANSI_A),
        // The Files editor's (CodeEditor.swift EditorCommands): off while the editor has no focus.
        AppShortcut("find", L("Trova…"), L("Modifica"), kVK_ANSI_F),
        AppShortcut("findNext", L("Trova successivo"), L("Modifica"), kVK_ANSI_G),
        AppShortcut("findPrevious", L("Trova precedente"), L("Modifica"), kVK_ANSI_G, [.command, .shift]),
        AppShortcut("goToLine", L("Vai alla riga…"), L("Modifica"), kVK_ANSI_L),
        AppShortcut("newSession", L("Nuova sessione"), L("Vista"), kVK_ANSI_N),
        AppShortcut("closeTab", L("Chiudi tab"), L("Vista"), kVK_ANSI_W),
        AppShortcut("nextTab", L("Tab successiva"), L("Vista"), kVK_Tab, [.control]),
        AppShortcut("previousTab", L("Tab precedente"), L("Vista"), kVK_Tab, [.control, .shift]),
        AppShortcut("simpleView", L("Vista semplice"), L("Vista"), kVK_ANSI_1),
        AppShortcut("advancedView", L("Vista avanzata"), L("Vista"), kVK_ANSI_2),
        AppShortcut("toggleSessions", L("Mostra o nascondi le sessioni"), L("Vista"), kVK_ANSI_S, [.command, .control]),
        AppShortcut("toggleRightColumn", L("Mostra o nascondi il pannello"), L("Vista"), kVK_ANSI_B, [.command, .option]),
        // ⌃⌘T beside ⌃⌘S: a letter, pressed on every layout. ⌃` (final26) needs ⌥ on Italian - Pro (final27c).
        AppShortcut("toggleTerminal", L("Mostra o nascondi il terminale"), L("Vista"), kVK_ANSI_T, [.command, .control]),
        // The side panel's sections, in its «+» menu's order (ChatSidePanel.defaultKey).
        AppShortcut("panelChanges", L("Pannello: Modifiche"), L("Vista"), kVK_ANSI_1, [.command, .option]),
        AppShortcut("panelBrowser", L("Pannello: Browser"), L("Vista"), kVK_ANSI_2, [.command, .option]),
        AppShortcut("panelFiles", L("Pannello: File"), L("Vista"), kVK_ANSI_3, [.command, .option]),
        AppShortcut("panelTerminal", L("Pannello: Terminale"), L("Vista"), kVK_ANSI_4, [.command, .option]),
        AppShortcut("panelActivity", L("Pannello: Attività in background"), L("Vista"), kVK_ANSI_5, [.command, .option]),
        // Aspetto's interface scale; ⌘+ stays beside the chosen key for Ingrandisci.
        AppShortcut("zoomIn", L("Ingrandisci"), L("Vista"), kVK_ANSI_Equal),
        AppShortcut("zoomOut", L("Rimpicciolisci"), L("Vista"), kVK_ANSI_Minus),
        AppShortcut("zoomReset", L("Dimensione reale"), L("Vista"), kVK_ANSI_0),
        // ⌥ alone types a character on macOS (⌥Z is «Ω»): the Files editor's wrap takes ⌥⌘Z.
        AppShortcut("toggleWrap", L("A capo automatico"), L("Vista"), kVK_ANSI_Z, [.command, .option]),
        AppShortcut("minimize", L("Riduci a icona"), L("Finestra"), kVK_ANSI_M),
        AppShortcut("help", L("Aiuto di Earendel"), L("Aiuto"), kVK_ANSI_Slash, [.command, .shift]),
        AppShortcut("dictation", L("Detta in Quick Entry"), "Quick Entry", kVK_ANSI_D),
    ]

    static func item(_ id: String) -> AppShortcut? { all.first { $0.id == id } }

    /// The keys of `id`'s shortcut in use, one per keycap: ["⌘", "N"], ["⌃", "⌥", "T"]; none when off.
    static func keycaps(_ id: String, _ defaults: UserDefaults = .standard) -> [String] {
        guard let shortcut = current(id, defaults) else { return [] }
        let symbols: [(NSEvent.ModifierFlags, String)] = [(.control, "⌃"), (.option, "⌥"), (.shift, "⇧"), (.command, "⌘")]
        return symbols.filter { shortcut.modifiers.contains($0.0) }.map(\.1) + [QuickEntryShortcut.keyName(shortcut.keyCode)]
    }

    /// The saved choices: an entry per changed shortcut, "" for none.
    static func saved(_ defaults: UserDefaults) -> [String: String] {
        (defaults.dictionary(forKey: key) as? [String: String]) ?? [:]
    }

    /// The shortcut in use for `id`: the saved one, nil when turned off, else the default.
    static func current(_ id: String, _ defaults: UserDefaults = .standard) -> QuickEntryShortcut? {
        guard let stored = saved(defaults)[id] else { return item(id)?.standard }
        return QuickEntryShortcut(stored: stored)
    }

    /// Saves a choice (nil: no shortcut); the default removes the entry.
    static func set(_ id: String, _ shortcut: QuickEntryShortcut?, _ defaults: UserDefaults = .standard) {
        var choices = saved(defaults)
        choices[id] = shortcut == item(id)?.standard ? nil : (shortcut?.stored ?? "")
        if choices.isEmpty { defaults.removeObject(forKey: key) } else { defaults.set(choices, forKey: key) }
    }

    static func resetAll(_ defaults: UserDefaults = .standard) { defaults.removeObject(forKey: key) }

    /// Why `shortcut` cannot go to `id`, or nil: another of the app's shortcuts, the global Quick
    /// Entry shortcut, or one of macOS. Without ⌘, ⌃ or ⌥ a key would be typed, not obeyed.
    static func conflict(_ id: String, _ shortcut: QuickEntryShortcut, defaults: UserDefaults = .standard,
                         quickEntry: QuickEntryShortcut?, system: [QuickEntryShortcut]) -> String? {
        if shortcut.modifiers.intersection([.command, .control, .option]).isEmpty {
            return L("Usa almeno ⌘, ⌃ o ⌥: senza, il tasto si scriverebbe nel testo.")
        }
        if character(shortcut.keyCode) == nil { return L("\(QuickEntryShortcut.keyName(shortcut.keyCode)) non può essere una scorciatoia di un menu.") }
        if let other = all.first(where: { $0.id != id && current($0.id, defaults) == shortcut }) {
            return L("\(shortcut.title) è già «\(other.title)». Cambia prima quella.")
        }
        if shortcut == quickEntry { return L("\(shortcut.title) apre già Quick Entry da qualunque app.") }
        if system.contains(shortcut) { return L("\(shortcut.title) è già una scorciatoia di macOS (Impostazioni di Sistema › Tastiera › Abbreviazioni).") }
        return nil
    }

    /// The shortcuts in use more than once (an import, an older choice): their ids.
    static func duplicates(_ defaults: UserDefaults = .standard) -> Set<String> {
        var seen: [String: [String]] = [:]
        for shortcut in all { if let key = current(shortcut.id, defaults) { seen[key.stored, default: []].append(shortcut.id) } }
        return Set(seen.values.filter { $0.count > 1 }.flatMap { $0 })
    }

    /// The rows the page shows for `query`: title or group, without accents or case.
    static func search(_ query: String, _ defaults: UserDefaults = .standard) -> [AppShortcut] {
        func fold(_ text: String) -> String { text.folding(options: [.caseInsensitive, .diacriticInsensitive], locale: Locale(identifier: "it_IT")) }
        let words = fold(query).split(separator: " ").map(String.init)
        return all.filter { shortcut in
            let text = fold(shortcut.title + " " + shortcut.group + " " + (current(shortcut.id, defaults)?.title ?? ""))
            return words.allSatisfy(text.contains)
        }
    }

    /// The character a menu item takes for a key code (menus speak characters, not codes).
    static func character(_ code: UInt32) -> String? {
        switch Int(code) {
        case kVK_Space: return " "
        case kVK_Tab: return "\t"
        case kVK_Return: return "\r"
        case kVK_LeftArrow: return String(Character(UnicodeScalar(NSLeftArrowFunctionKey)!))
        case kVK_RightArrow: return String(Character(UnicodeScalar(NSRightArrowFunctionKey)!))
        case kVK_UpArrow: return String(Character(UnicodeScalar(NSUpArrowFunctionKey)!))
        case kVK_DownArrow: return String(Character(UnicodeScalar(NSDownArrowFunctionKey)!))
        default:
            let name = QuickEntryShortcut.keyName(code)
            return name.count == 1 ? name.lowercased() : nil
        }
    }

    /// The shortcuts whose default character is chosen for what it shows (⌘= ⌘- ⌘0 zoom), not for
    /// where its key sits. AppKit's automatic key-equivalent localization (macOS 12+, on by default,
    /// applied in finishLaunching) remaps them on other layouts: live on final26 with «Italian - Pro»
    /// ⌘= became ⌘*. Off for these while they keep their default; a key the person chose is a key
    /// position (a key code), so the localization stays on for it. Each must be typed without ⌥ on
    /// Italian - Pro (ShortcutKeysCheck): ⌃` could not (final27c).
    static let literalDefaults: Set<String> = ["zoomIn", "zoomOut", "zoomReset"]
    /// Defaults matched by the character they type, the way macOS does it: Aiuto is ⌘?, typed as ⇧⌘/ on a
    /// US keyboard and ⇧⌘' on an Italian one (G-009).
    static let characterDefaults: [String: String] = ["help": "?"]

    /// Ingrandisci's second key, ⌘+: hidden, so the View menu shows one Ingrandisci (final26 #13), and
    /// answering while hidden. ⌘+ is ⌘⇧= on a US keyboard and a key of its own on an Italian one.
    static func zoomInPlusItem(target: AnyObject?, action: Selector) -> NSMenuItem {
        let item = NSMenuItem(title: L("Ingrandisci"), action: action, keyEquivalent: "+")
        item.keyEquivalentModifierMask = [.command]
        item.target = target
        item.representedObject = ZoomStep.zoomIn.rawValue
        item.isHidden = true
        item.allowsKeyEquivalentWhenHidden = true
        item.allowsAutomaticKeyEquivalentLocalization = false
        return item
    }

    /// Gives every menu item with a shortcut id its key: the person's choice or the default.
    static func apply(to menu: NSMenu?, _ defaults: UserDefaults = .standard) {
        for item in menu?.items ?? [] {
            apply(to: item.submenu, defaults)
            guard let id = item.identifier?.rawValue, self.item(id) != nil else { continue }
            guard let shortcut = current(id, defaults), var character = character(shortcut.keyCode) else {
                item.keyEquivalent = ""
                item.keyEquivalentModifierMask = []
                continue
            }
            // ⇧Tab arrives as backtab.
            if character == "\t" && shortcut.modifiers.contains(.shift) { character = "\u{19}" }
            let standard = shortcut == self.item(id)?.standard
            if standard, let shown = characterDefaults[id] {
                // ⌘? on every layout (the character); ⇧⌘ on the «/» key position answers too (byPosition).
                item.allowsAutomaticKeyEquivalentLocalization = false
                item.keyEquivalent = shown
                item.keyEquivalentModifierMask = shortcut.modifiers.subtracting(.shift)
                continue
            }
            item.allowsAutomaticKeyEquivalentLocalization = !(literalDefaults.contains(id) && standard)
            item.keyEquivalent = character
            item.keyEquivalentModifierMask = shortcut.modifiers
        }
    }

    /// The menus whose keys answer before the chat web view: all but Modifica, whose undo, copy and
    /// paste stay with the page (its editor keeps its own history).
    static func routedMenus(_ main: NSMenu?) -> [NSMenu] {
        let editing: Set<String> = ["undo", "redo", "cut", "copy", "paste", "selectAll"]
        return (main?.items ?? []).compactMap(\.submenu).filter { menu in
            !menu.items.contains { editing.contains($0.identifier?.rawValue ?? "") }
        }
    }

    /// One key press tried on `menus` first: true when one of their items took it. Only keys with ⌘
    /// or ⌃, so typing never reaches here.
    static func menuFirst(_ event: NSEvent, menus: [NSMenu]) -> Bool {
        guard event.type == .keyDown else { return false }
        guard !event.modifierFlags.intersection([.command, .control]).isEmpty else { return false }
        return menus.contains { $0.performKeyEquivalent(with: event) } || byPosition(event, menus: menus)
    }

    /// A shortcut is a key position: when no item took the event's characters, the item whose shortcut
    /// is this key code with these modifiers answers (G-009: ⇧⌘ on the «/» key types «_» on the Italian
    /// layout, so Aiuto's «?» never matched).
    static func byPosition(_ event: NSEvent, menus: [NSMenu], _ defaults: UserDefaults = .standard) -> Bool {
        let pressed = QuickEntryShortcut(event: event)
        guard let id = all.first(where: { current($0.id, defaults) == pressed })?.id else { return false }
        func find(_ menu: NSMenu) -> NSMenuItem? {
            for item in menu.items {
                if item.identifier?.rawValue == id { return item }
                if let sub = item.submenu, let found = find(sub) { return found }
            }
            return nil
        }
        guard let item = menus.lazy.compactMap(find).first, item.isEnabled, let action = item.action else { return false }
        return NSApp.sendAction(action, to: item.target, from: item)
    }

    /// Live on final26 (Italian - Pro, focus in the chat): the web view takes keys before the menu, so
    /// ⇧⌘? opened Open WebUI's «Chat temporanea», ⌃Tab switched tab one press in two, ⌃⇧Tab never, and
    /// ⌥⌘B sometimes waited for a click. While `focusIsWeb` says the focus is in a web view of `window`,
    /// the app's menus answer first (a local key-down monitor, ahead of every view); elsewhere nothing
    /// changes. Keep the returned monitor; NSEvent.removeMonitor stops it.
    static func routeMenuFirst(in window: NSWindow, menus: @escaping () -> [NSMenu],
                               focusIsWeb: @escaping (NSResponder?) -> Bool) -> Any? {
        NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak window] event in
            guard let window, event.window === window, window.attachedSheet == nil, focusIsWeb(window.firstResponder) else { return event }
            return menuFirst(event, menus: menus()) ? nil : event
        }
    }

    /// The dictation key pressed in Quick Entry's field.
    static func isDictation(_ event: NSEvent, _ defaults: UserDefaults = .standard) -> Bool {
        guard let shortcut = current("dictation", defaults) else { return false }
        return QuickEntryShortcut(event: event) == shortcut
    }
}
