import Carbon.HIToolbox
import Cocoa

/// Checks of Quick Entry (QuickEntry.swift): the shortcut's text and storage, what is refused and
/// why (macOS, Earendel's menus, another app), the registration kept or restored, the sessions
/// offered, the page's answers, and the panel (Invio sends to the chosen session, Esc closes, a
/// failure keeps the text, also when it arrives after closing). tests/test_quick_entry.py compiles
/// and runs it. The panel is laid out but never shown; no app, no network, no global shortcut.
@main
enum QuickEntryCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    final class FakeRegistrar: QuickEntryRegistrar {
        var taken: Set<String> = []
        var registered: QuickEntryShortcut?
        var action: (() -> Void)?
        func register(_ shortcut: QuickEntryShortcut, action: @escaping () -> Void) -> OSStatus {
            unregister()
            if taken.contains(shortcut.stored) { return OSStatus(eventHotKeyExistsErr) }
            registered = shortcut
            self.action = action
            return noErr
        }
        func unregister() { registered = nil; action = nil }
    }

    static func main() {
        _ = NSApplication.shared
        shortcut()
        conflicts()
        center()
        targets()
        results()
        panel()
        setting()
        print("PASS")
    }

    static func shortcut() {
        let standard = QuickEntryShortcut.standard
        expect(standard.title == "⌃⌥Spazio", "default title: \(standard.title)")
        expect(standard.stored == "control+option+49", "stored: \(standard.stored)")
        expect(QuickEntryShortcut(stored: standard.stored) == standard, "stored round trip")
        let k = QuickEntryShortcut(keyCode: UInt32(kVK_ANSI_K), modifiers: [.command, .shift, .capsLock])
        expect(k.title == "⇧⌘K" && k.modifiers == [.command, .shift], "caps lock ignored, macOS order: \(k.title)")
        expect(QuickEntryShortcut(keyCode: k.keyCode, carbon: k.carbonModifiers) == k, "Carbon modifiers round trip")
        expect(QuickEntryShortcut(stored: "hyper+49") == nil && QuickEntryShortcut(stored: "control+") == nil
               && QuickEntryShortcut(stored: "control+999") == nil, "damaged values are refused")
        expect(standard.problem == nil && k.problem == nil, "valid combinations pass")
        expect(QuickEntryShortcut(keyCode: UInt32(kVK_ANSI_K), modifiers: []).problem != nil, "a plain key is refused")
        expect(QuickEntryShortcut(keyCode: UInt32(kVK_ANSI_K), modifiers: [.shift]).problem?.contains("⌘, ⌃ o ⌥") == true,
               "shift alone is refused, with the reason")
        expect(QuickEntryShortcut(keyCode: UInt32(kVK_F13), modifiers: []).problem == nil, "a function key alone is allowed")
        expect(QuickEntryShortcut(keyCode: UInt32(kVK_Escape), modifiers: [.command]).problem?.contains("Esc") == true, "Esc is kept for closing")
    }

    static func conflicts() {
        let spotlight = QuickEntryShortcut(keyCode: UInt32(kVK_Space), modifiers: [.command])
        let system = [spotlight, QuickEntryShortcut(keyCode: UInt32(kVK_Space), modifiers: [.control])]
        let menu = NSMenu()
        let file = NSMenuItem(title: "Archivio", action: nil, keyEquivalent: "")
        file.submenu = NSMenu()
        file.submenu!.addItem(withTitle: "Nuova sessione", action: nil, keyEquivalent: "n")
        let undo = file.submenu!.addItem(withTitle: "Ripeti", action: nil, keyEquivalent: "Z")
        undo.keyEquivalentModifierMask = [.command]
        menu.addItem(file)
        let items = QuickEntryConflicts.menu(menu)
        expect(items.contains(.init(title: "Nuova sessione", shortcut: .init(keyCode: UInt32(kVK_ANSI_N), modifiers: [.command]))),
               "submenu items are read with their key code: \(items)")
        expect(items.contains { $0.title == "Ripeti" && $0.shortcut.modifiers == [.command, .shift] }, "a capital key means ⇧")
        expect(QuickEntryConflicts.find(spotlight, system: system, menu: items)?.contains("macOS") == true, "macOS owns ⌘Spazio")
        let new = QuickEntryConflicts.find(.init(keyCode: UInt32(kVK_ANSI_N), modifiers: [.command]), system: system, menu: items)
        expect(new?.contains("«Nuova sessione»") == true, "Earendel's menu owns ⌘N: \(new ?? "nil")")
        expect(QuickEntryConflicts.find(.standard, system: system, menu: items) == nil, "⌃⌥Spazio is free here")
        expect(QuickEntryConflicts.registration(noErr, .standard) == nil, "registered")
        expect(QuickEntryConflicts.registration(OSStatus(eventHotKeyExistsErr), .standard)?.hasPrefix("Un’altra app usa già ⌃⌥Spazio") == true,
               "another app's shortcut is named as such")
        expect(QuickEntryConflicts.registration(-50, .standard)?.contains("-50") == true, "other errors carry their code")
        // The real system list reads without failing (its content is this Mac's).
        _ = QuickEntryConflicts.system()
    }

    static func center() {
        let defaults = UserDefaults(suiteName: "QuickEntryCheck-\(UUID().uuidString)")!
        let registrar = FakeRegistrar()
        let center = QuickEntryHotKeyCenter(defaults: defaults, registrar: registrar)
        let spotlight = QuickEntryShortcut(keyCode: UInt32(kVK_Space), modifiers: [.command])
        center.systemShortcuts = { [spotlight] }
        center.menuShortcuts = { [] }
        var fired = 0
        center.action = { fired += 1 }
        // final27c: ⌃⌥Spazio opened nothing and Impostazioni showed no problem; the log says what macOS answered.
        var logged: [String] = []
        center.log = { logged.append($0) }

        expect(center.enabled && center.shortcut == .standard, "on, ⌃⌥Spazio by default")
        expect(center.start() == nil && registrar.registered == .standard && center.active, "registered at launch")
        expect(logged.last == "control+option+49 registered (status 0)", "the registration's status is logged: \(logged)")
        registrar.action?()
        expect(fired == 1, "the shortcut runs the action")
        expect(defaults.string(forKey: QuickEntryHotKeyCenter.shortcutKey) == nil, "starting saves nothing")

        let k = QuickEntryShortcut(keyCode: UInt32(kVK_ANSI_K), modifiers: [.command, .option])
        expect(center.apply(k, enabled: true) == nil && registrar.registered == k, "a free combination replaces the old one")
        expect(center.shortcut == k, "and is saved")

        expect(center.apply(spotlight, enabled: true)?.contains("macOS") == true, "a macOS shortcut is refused")
        expect(logged.last?.hasPrefix("command+49 refused: ") == true, "a refusal is logged with its reason: \(logged)")
        expect(registrar.registered == k && center.shortcut == k && center.problem != nil, "the previous one stays active and saved")

        let taken = QuickEntryShortcut(keyCode: UInt32(kVK_ANSI_J), modifiers: [.control, .option])
        registrar.taken = [taken.stored]
        expect(center.apply(taken, enabled: true)?.contains("Un’altra app") == true, "another app's registration is reported")
        expect(logged.contains("control+option+38 not registered (status \(eventHotKeyExistsErr))"), "with macOS's status: \(logged)")
        expect(registrar.registered == k && center.active && center.shortcut == k, "the previous one is registered again")

        expect(center.apply(k, enabled: false) == nil && registrar.registered == nil && !center.active, "off: nothing registered")
        expect(!center.enabled && center.problem == nil, "off is saved and clears the problem")
        let again = QuickEntryHotKeyCenter(defaults: defaults, registrar: FakeRegistrar())
        expect(again.start() == nil && !again.active && again.shortcut == k, "a new launch keeps it off and remembers the combination")

        defaults.set("rubbish", forKey: QuickEntryHotKeyCenter.shortcutKey)
        expect(again.shortcut == .standard, "a damaged saved value falls back to ⌃⌥Spazio")
    }

    static func targets() {
        let rows: [(id: String, title: String, updatedAt: Double)] = (0..<12).map { ("chat-\($0)", "Sessione \($0)", Double($0)) }
            + [("bad id/../x", "Rotta", 99)]
        let options = QuickEntryTarget.options(rows)
        expect(options.first == .init(target: .new, title: "Nuova sessione"), "a new session comes first")
        expect(options.count == 1 + QuickEntryTarget.recentLimit, "only the recent ones: \(options.count)")
        expect(options[1].target == .chat("chat-11") && options[1].title == "Sessione 11", "most recent first")
        expect(!options.contains { $0.title == "Rotta" }, "an id that is not a chat id is never offered")
        expect(QuickEntryTarget.new.path == "/" && QuickEntryTarget.chat("abc-1").path == "/c/abc-1", "the page each opens")
        expect(QuickEntryTarget.options([]).count == 1, "with no sessions: only a new one")
    }

    static func results() {
        expect(QuickEntrySendResult.from("sent", error: nil) == .sent, "sent")
        for answer in ["draft", "busy", "not-ready", nil] as [String?] {
            guard case .failed(let message) = QuickEntrySendResult.from(answer, error: nil) else { return expect(false, "\(answer ?? "nil") is a failure") }
            expect(message.contains("Il testo è ancora qui"), "every failure says the text is kept: \(message)")
        }
        guard case .failed = QuickEntrySendResult.from("sent", error: NSError(domain: "x", code: 1)) else { return expect(false, "an error is a failure") }
        // The services down (the window's ServiceRecovery has an alarm or restarts): refused before the page.
        expect(QuickEntrySendResult.unavailable(servicesAnswering: true) == nil, "services answering: go on")
        guard case .failed(let down)? = QuickEntrySendResult.unavailable(servicesAnswering: false) else { return expect(false, "services down: refused") }
        expect(down.contains("Il testo è ancora qui") && down.contains("non rispondono"), "says what happened and that the text is kept: \(down)")
        expect(!QuickEntrySend.script.contains("Date.now() + 20000"), "no fixed 20 s from the press")
        let script = QuickEntrySend.script
        for part in ["getElementById('chat-input')", "getElementById('send-message-button')", "button.disabled", "return 'draft'",
                     "execCommand('insertText', false, text)", "'/c/' + chat", "location.pathname === wanted"] {
            expect(script.contains(part), "the script uses the page's own box and button: \(part)")
        }
    }

    static func panel() {
        let panel = QuickEntryPanel()
        panel.displays = false
        var sent: [(String, QuickEntryTarget)] = []
        var pending: ((QuickEntrySendResult) -> Void)?
        panel.recent = { [("chat-a", "Analisi del log", 2), ("chat-b", "Driver I2C", 5)] }
        panel.onSend = { text, target, done in sent.append((text, target)); pending = done }

        expect(panel.window.styleMask.contains(.nonactivatingPanel) && panel.window.level == .floating && panel.window.canBecomeKey,
               "a floating panel that takes the keyboard without activating Earendel")
        expect(panel.microphone.isHidden, "no microphone until dictation is set")

        panel.toggle()
        expect(panel.isOpen && panel.target.itemTitles == ["Nuova sessione", "Driver I2C", "Analisi del log"], "sessions: \(panel.target.itemTitles)")
        expect(panel.chosen == .new, "a new session by default")

        // Invio with nothing (or only spaces) does nothing.
        panel.field.stringValue = "   "
        expect(panel.control(panel.field, textView: NSTextView(), doCommandBy: #selector(NSResponder.insertNewline(_:))), "Invio is handled")
        expect(sent.isEmpty, "nothing to send")

        panel.field.stringValue = "  controlla i test del driver \n"
        panel.target.selectItem(at: 1)
        _ = panel.control(panel.field, textView: NSTextView(), doCommandBy: #selector(NSResponder.insertNewline(_:)))
        expect(sent.count == 1 && sent[0].0 == "controlla i test del driver" && sent[0].1 == .chat("chat-b"), "sent, trimmed, to the chosen session")
        expect(panel.sending && !panel.field.isEnabled && panel.status.stringValue == "Invio…", "waits for the page")
        RunLoop.current.run(until: Date().addingTimeInterval(1.3))
        expect(panel.status.stringValue.contains("chat") && panel.status.stringValue.contains(" s"), "the pending send shows what it awaits and elapsed time")
        panel.submit(nil)
        expect(sent.count == 1, "no second send while the first waits")

        // Esc while it waits; the page then refuses: the panel comes back with the text and the session.
        _ = panel.control(panel.field, textView: NSTextView(), doCommandBy: #selector(NSResponder.cancelOperation(_:)))
        expect(!panel.isOpen, "Esc closes")
        pending?(.failed("La chat non era pronta. Il testo è ancora qui: riprova."))
        expect(panel.isOpen && panel.field.stringValue == "  controlla i test del driver \n" && panel.chosen == .chat("chat-b"),
               "a late failure reopens the panel with the text and its session")
        expect(!panel.status.isHidden && panel.status.stringValue.contains("non era pronta") && panel.field.isEnabled, "and says why")

        // A stale answer from an earlier attempt is ignored.
        let stale = pending
        panel.submit(nil)
        let current = pending
        stale?(.sent)
        expect(panel.sending && panel.field.stringValue != "", "only the latest attempt's answer counts")
        current?(.sent)
        expect(!panel.isOpen && panel.field.stringValue == "" && panel.status.isHidden, "sent: empty and closed")

        panel.toggle()
        expect(panel.chosen == .chat("chat-b"), "the session picked last time is offered again")
        panel.window.cancelOperation(nil)
        expect(!panel.isOpen, "Esc on the panel itself closes it too")

        var recorded = 0
        panel.dictate = { done in recorded += 1; done("e poi il log") }
        expect(!panel.microphone.isHidden, "the microphone shows once dictation is set")
        panel.field.stringValue = "leggi"
        panel.dictatePressed(nil)
        expect(recorded == 1 && panel.field.stringValue == "leggi e poi il log", "dictated text goes after, one space between")
        panel.dictate = nil
        expect(panel.microphone.isHidden, "and hides again without it")
    }

    static func setting() {
        let defaults = UserDefaults(suiteName: "QuickEntryCheck-\(UUID().uuidString)")!
        let registrar = FakeRegistrar()
        let center = QuickEntryHotKeyCenter(defaults: defaults, registrar: registrar)
        center.systemShortcuts = { [] }
        center.menuShortcuts = { [.init(title: "Nuova sessione", shortcut: .init(keyCode: UInt32(kVK_ANSI_N), modifiers: [.command]))] }
        center.start()
        let control = QuickEntryShortcutControl(center: center)
        expect(control.enabled.state == .on && control.record.title == "⌃⌥Spazio" && !control.reset.isEnabled, "shows the default")
        control.startRecording(nil)
        expect(control.recording && control.record.title == "Premi la combinazione…", "recording")
        // D-063: the global key opened Quick Entry while a shortcut was being recorded; it is off meanwhile.
        expect(registrar.registered == nil, "no global key while recording")
        control.pressed(.init(keyCode: UInt32(kVK_ANSI_N), modifiers: [.command]))
        expect(registrar.registered == .standard, "back after a refused combination")
        expect(!control.recording && control.record.title == "⌃⌥Spazio" && control.message.stringValue.contains("«Nuova sessione»"),
               "a refused combination is explained and not kept")
        control.startRecording(nil)
        control.pressed(.init(keyCode: UInt32(kVK_Escape), modifiers: []))
        expect(!control.recording && control.record.title == "⌃⌥Spazio", "Esc stops recording without a change")
        expect(registrar.registered == .standard, "back after Esc")
        // The same while Impostazioni › Scorciatoie records another command's key.
        center.pause()
        center.pause()
        expect(registrar.registered == nil, "paused")
        center.resume()
        expect(registrar.registered == nil, "still paused while another recorder listens")
        center.resume()
        expect(registrar.registered == .standard && center.active, "resumed")
        control.startRecording(nil)
        control.pressed(.init(keyCode: UInt32(kVK_ANSI_E), modifiers: [.control, .command]))
        expect(control.record.title == "⌃⌘E" && control.reset.isEnabled && registrar.registered?.title == "⌃⌘E", "a new combination is active")
        control.enabled.state = .off
        control.toggled(nil)
        expect(registrar.registered == nil && !control.record.isEnabled, "off")
        control.enabled.state = .on
        control.toggled(nil)
        expect(registrar.registered?.title == "⌃⌘E", "on again with the saved combination")
        control.resetPressed(nil)
        expect(control.record.title == "⌃⌥Spazio" && registrar.registered == .standard, "Ripristina brings back ⌃⌥Spazio")
    }
}
