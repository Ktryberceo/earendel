import Carbon.HIToolbox
import Cocoa

/// Quick Entry: a small panel over any app, opened by a global shortcut (default ⌃⌥Spazio), with a
/// field and the session to write to (a new one or a recent one). It has no connection of its own:
/// the chat window sends the text the way a person would, in the chat's own box and with its own
/// send button (ChatWindow.quickEntrySend, QuickEntrySend.script). The shortcut is set in
/// Impostazioni › Generale (QuickEntryShortcutControl); QuickEntryCheck.swift tests all of it
/// without the app.

// MARK: - Shortcut

struct QuickEntryShortcut: Equatable {
    var keyCode: UInt32
    var modifiers: NSEvent.ModifierFlags

    static let standard = QuickEntryShortcut(keyCode: UInt32(kVK_Space), modifiers: [.control, .option])
    static let relevant: NSEvent.ModifierFlags = [.control, .option, .shift, .command]

    init(keyCode: UInt32, modifiers: NSEvent.ModifierFlags) {
        self.keyCode = keyCode
        self.modifiers = modifiers.intersection(Self.relevant)
    }

    init(event: NSEvent) {
        self.init(keyCode: UInt32(event.keyCode), modifiers: event.modifierFlags)
    }

    init(keyCode: UInt32, carbon: UInt32) {
        var flags: NSEvent.ModifierFlags = []
        if carbon & UInt32(cmdKey) != 0 { flags.insert(.command) }
        if carbon & UInt32(optionKey) != 0 { flags.insert(.option) }
        if carbon & UInt32(controlKey) != 0 { flags.insert(.control) }
        if carbon & UInt32(shiftKey) != 0 { flags.insert(.shift) }
        self.init(keyCode: keyCode, modifiers: flags)
    }

    /// "control+option+49": the modifiers by name, then the virtual key code.
    var stored: String {
        let names: [(NSEvent.ModifierFlags, String)] = [(.control, "control"), (.option, "option"), (.shift, "shift"), (.command, "command")]
        return (names.filter { modifiers.contains($0.0) }.map(\.1) + [String(keyCode)]).joined(separator: "+")
    }

    init?(stored: String) {
        var parts = stored.split(separator: "+").map(String.init)
        guard let last = parts.popLast(), let code = UInt32(last), code < 128 else { return nil }
        var flags: NSEvent.ModifierFlags = []
        for part in parts {
            switch part {
            case "control": flags.insert(.control)
            case "option": flags.insert(.option)
            case "shift": flags.insert(.shift)
            case "command": flags.insert(.command)
            default: return nil
            }
        }
        self.init(keyCode: code, modifiers: flags)
    }

    var carbonModifiers: UInt32 {
        var value: UInt32 = 0
        if modifiers.contains(.command) { value |= UInt32(cmdKey) }
        if modifiers.contains(.option) { value |= UInt32(optionKey) }
        if modifiers.contains(.control) { value |= UInt32(controlKey) }
        if modifiers.contains(.shift) { value |= UInt32(shiftKey) }
        return value
    }

    /// The symbols in the order macOS writes them, then the key: "⌃⌥Spazio".
    var title: String {
        let symbols: [(NSEvent.ModifierFlags, String)] = [(.control, "⌃"), (.option, "⌥"), (.shift, "⇧"), (.command, "⌘")]
        return symbols.filter { modifiers.contains($0.0) }.map(\.1).joined() + Self.keyName(keyCode)
    }

    static func keyName(_ code: UInt32) -> String { named[Int(code)] ?? L("Tasto \(code)") }

    private static let functionKeys = [kVK_F1, kVK_F2, kVK_F3, kVK_F4, kVK_F5, kVK_F6, kVK_F7, kVK_F8, kVK_F9, kVK_F10,
                                       kVK_F11, kVK_F12, kVK_F13, kVK_F14, kVK_F15, kVK_F16, kVK_F17, kVK_F18, kVK_F19, kVK_F20]

    private static let named: [Int: String] = {
        var names: [Int: String] = [
            kVK_Space: L("Spazio"), kVK_Return: L("Invio"), kVK_Tab: "Tab", kVK_Delete: "⌫", kVK_ForwardDelete: "⌦",
            kVK_Escape: "Esc", kVK_LeftArrow: "←", kVK_RightArrow: "→", kVK_UpArrow: "↑", kVK_DownArrow: "↓",
            kVK_Home: L("Inizio"), kVK_End: L("Fine"), kVK_PageUp: L("Pagina su"), kVK_PageDown: L("Pagina giù"),
            kVK_ANSI_Minus: "-", kVK_ANSI_Equal: "=", kVK_ANSI_LeftBracket: "[", kVK_ANSI_RightBracket: "]",
            kVK_ANSI_Semicolon: ";", kVK_ANSI_Quote: "'", kVK_ANSI_Comma: ",", kVK_ANSI_Period: ".",
            kVK_ANSI_Slash: "/", kVK_ANSI_Backslash: "\\", kVK_ANSI_Grave: "`",
        ]
        let keys: [(Int, String)] = [
            (kVK_ANSI_A, "A"), (kVK_ANSI_B, "B"), (kVK_ANSI_C, "C"), (kVK_ANSI_D, "D"), (kVK_ANSI_E, "E"),
            (kVK_ANSI_F, "F"), (kVK_ANSI_G, "G"), (kVK_ANSI_H, "H"), (kVK_ANSI_I, "I"), (kVK_ANSI_J, "J"),
            (kVK_ANSI_K, "K"), (kVK_ANSI_L, "L"), (kVK_ANSI_M, "M"), (kVK_ANSI_N, "N"), (kVK_ANSI_O, "O"),
            (kVK_ANSI_P, "P"), (kVK_ANSI_Q, "Q"), (kVK_ANSI_R, "R"), (kVK_ANSI_S, "S"), (kVK_ANSI_T, "T"),
            (kVK_ANSI_U, "U"), (kVK_ANSI_V, "V"), (kVK_ANSI_W, "W"), (kVK_ANSI_X, "X"), (kVK_ANSI_Y, "Y"),
            (kVK_ANSI_Z, "Z"), (kVK_ANSI_0, "0"), (kVK_ANSI_1, "1"), (kVK_ANSI_2, "2"), (kVK_ANSI_3, "3"),
            (kVK_ANSI_4, "4"), (kVK_ANSI_5, "5"), (kVK_ANSI_6, "6"), (kVK_ANSI_7, "7"), (kVK_ANSI_8, "8"),
            (kVK_ANSI_9, "9"),
        ]
        for (code, name) in keys { names[code] = name }
        for (index, code) in functionKeys.enumerated() { names[code] = "F\(index + 1)" }
        return names
    }()

    /// Why this combination cannot be a global shortcut, or nil. Without ⌘, ⌃ or ⌥ it would take a
    /// key people type in every app (function keys alone are allowed); Esc closes the panel.
    var problem: String? {
        if keyCode == UInt32(kVK_Escape) { return L("Esc chiude Quick Entry: scegli un altro tasto.") }
        let typing = modifiers.intersection([.command, .control, .option]).isEmpty
        if typing && !Self.functionKeys.contains(Int(keyCode)) {
            return L("Usa almeno ⌘, ⌃ o ⌥: senza, la combinazione si scriverebbe in ogni campo di testo.")
        }
        return nil
    }
}

// MARK: - Conflicts

/// A shortcut someone else already owns: macOS (Impostazioni di Sistema › Tastiera › Abbreviazioni)
/// or a command of Earendel's own menus, which a global shortcut would take over.
enum QuickEntryConflicts {
    struct MenuShortcut: Equatable {
        var title: String
        var shortcut: QuickEntryShortcut
    }

    /// The enabled shortcuts of macOS, read from the system (Spotlight, input sources, Mission Control…).
    static func system() -> [QuickEntryShortcut] {
        var array: Unmanaged<CFArray>?
        guard CopySymbolicHotKeys(&array) == noErr, let list = array?.takeRetainedValue() as? [[String: Any]] else { return [] }
        return list.compactMap { entry in
            guard (entry[kHISymbolicHotKeyEnabled as String] as? Bool) ?? true,
                  let code = (entry[kHISymbolicHotKeyCode as String] as? NSNumber)?.uint32Value,
                  let mods = (entry[kHISymbolicHotKeyModifiers as String] as? NSNumber)?.uint32Value,
                  code < 128 else { return nil }
            return QuickEntryShortcut(keyCode: code, carbon: mods)
        }
    }

    /// The key equivalents of a menu and its submenus, as key codes (menus give characters).
    static func menu(_ menu: NSMenu?) -> [MenuShortcut] {
        guard let menu else { return [] }
        return menu.items.flatMap { item -> [MenuShortcut] in
            var found = Self.menu(item.submenu)
            if let code = keyCode(for: item.keyEquivalent) {
                var flags = item.keyEquivalentModifierMask
                if item.keyEquivalent != item.keyEquivalent.lowercased() { flags.insert(.shift) }
                found.append(MenuShortcut(title: item.title, shortcut: QuickEntryShortcut(keyCode: code, modifiers: flags)))
            }
            return found
        }
    }

    static func keyCode(for character: String) -> UInt32? {
        let lower = character.lowercased()
        switch lower {
        case "": return nil
        case " ": return UInt32(kVK_Space)
        case "\t": return UInt32(kVK_Tab)
        case "\r": return UInt32(kVK_Return)
        default:
            return (0..<128).map(UInt32.init).first { QuickEntryShortcut.keyName($0).lowercased() == lower }
        }
    }

    /// The sentence for the first owner found, or nil when the combination is free as far as this
    /// Mac says. Another app's registration shows only when registering (`registration`).
    static func find(_ shortcut: QuickEntryShortcut, system: [QuickEntryShortcut], menu: [MenuShortcut]) -> String? {
        if system.contains(shortcut) {
            return L("\(shortcut.title) è già una scorciatoia di macOS (Impostazioni di Sistema › Tastiera › Abbreviazioni). Scegline un’altra.")
        }
        if let item = menu.first(where: { $0.shortcut == shortcut }) {
            return L("\(shortcut.title) è già il comando «\(item.title)» di Earendel. Scegline un’altra.")
        }
        return nil
    }

    /// RegisterEventHotKey's answer as a sentence: nil when the shortcut is now active.
    static func registration(_ status: OSStatus, _ shortcut: QuickEntryShortcut) -> String? {
        switch status {
        case noErr: return nil
        case OSStatus(eventHotKeyExistsErr): return L("Un’altra app usa già \(shortcut.title). Scegline un’altra.")
        default: return L("macOS non ha accettato \(shortcut.title) (errore \(status)). Scegline un’altra.")
        }
    }
}

// MARK: - Registration

/// Where the global shortcut is registered: Carbon's RegisterEventHotKey in the app, a fake in the check.
protocol QuickEntryRegistrar: AnyObject {
    func register(_ shortcut: QuickEntryShortcut, action: @escaping () -> Void) -> OSStatus
    func unregister()
}

final class CarbonHotKeyRegistrar: QuickEntryRegistrar {
    private var hotKey: EventHotKeyRef?
    private var handler: EventHandlerRef?
    private var action: (() -> Void)?
    private static let signature: OSType = 0x4541_5145 // "EAQE"

    func register(_ shortcut: QuickEntryShortcut, action: @escaping () -> Void) -> OSStatus {
        unregister()
        self.action = action
        if handler == nil {
            var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
            let installed = InstallEventHandler(GetApplicationEventTarget(), { _, _, data in
                guard let data else { return noErr }
                let registrar = Unmanaged<CarbonHotKeyRegistrar>.fromOpaque(data).takeUnretainedValue()
                NSLog("Earendel: Quick Entry shortcut pressed")
                DispatchQueue.main.async { registrar.action?() }
                return noErr
            }, 1, &spec, Unmanaged.passUnretained(self).toOpaque(), &handler)
            if installed != noErr {
                NSLog("Earendel: Quick Entry InstallEventHandler status %d", installed)
                return installed
            }
        }
        let id = EventHotKeyID(signature: Self.signature, id: 1)
        return RegisterEventHotKey(shortcut.keyCode, shortcut.carbonModifiers, id, GetApplicationEventTarget(), 0, &hotKey)
    }

    func unregister() {
        if let hotKey { UnregisterEventHotKey(hotKey) }
        hotKey = nil
    }
}

/// The saved choice (UserDefaults) and the app's one registration.
final class QuickEntryHotKeyCenter {
    static let shortcutKey = "EarendelQuickEntryShortcut"
    static let enabledKey = "EarendelQuickEntryEnabled"
    static let shared = QuickEntryHotKeyCenter()

    let defaults: UserDefaults
    let registrar: QuickEntryRegistrar
    var systemShortcuts: () -> [QuickEntryShortcut] = { QuickEntryConflicts.system() }
    var menuShortcuts: () -> [QuickEntryConflicts.MenuShortcut] = { QuickEntryConflicts.menu(NSApp?.mainMenu) }
    /// What the shortcut does; the app sets it to open the panel.
    var action: () -> Void = {}
    /// Each registration's outcome, for Console (final27c: the shortcut opened nothing and the setting
    /// showed no problem, so what macOS answered was nowhere to read).
    var log: (String) -> Void = { NSLog("Earendel: Quick Entry %@", $0) }
    /// The last problem, shown under the setting; nil when the shortcut works or is off.
    private(set) var problem: String?
    private(set) var active = false

    init(defaults: UserDefaults = .standard, registrar: QuickEntryRegistrar = CarbonHotKeyRegistrar()) {
        self.defaults = defaults
        self.registrar = registrar
    }

    var enabled: Bool { defaults.object(forKey: Self.enabledKey) as? Bool ?? true }
    var shortcut: QuickEntryShortcut {
        defaults.string(forKey: Self.shortcutKey).flatMap(QuickEntryShortcut.init(stored:)) ?? .standard
    }

    /// Recorders listening now: while any does, the global key is off, or pressing it (or recording
    /// over it) would open Quick Entry instead of reaching the recorder (D-063).
    private var pauses = 0
    private var resumeActive = false

    func pause() {
        pauses += 1
        guard pauses == 1 else { return }
        resumeActive = active
        if active { registrar.unregister() }
    }

    func resume() {
        guard pauses > 0 else { return }
        pauses -= 1
        guard pauses == 0, resumeActive else { return }
        active = registrar.register(shortcut) { [weak self] in self?.action() } == noErr
    }

    /// Registers the saved choice (at launch); a problem is kept for the setting to show.
    @discardableResult
    func start() -> String? { apply(shortcut, enabled: enabled, save: false) }

    /// A new choice from the setting. A refused combination is not saved and the previous one stays
    /// active; turning the shortcut off always works.
    @discardableResult
    func apply(_ next: QuickEntryShortcut, enabled on: Bool, save: Bool = true) -> String? {
        guard on else {
            registrar.unregister()
            active = false
            problem = nil
            if save { defaults.set(false, forKey: Self.enabledKey) }
            return nil
        }
        if let refusal = next.problem ?? QuickEntryConflicts.find(next, system: systemShortcuts(), menu: menuShortcuts()) {
            log("\(next.stored) refused: \(refusal)")
            problem = refusal
            return refusal
        }
        let previous = active ? shortcut : nil
        let status = registrar.register(next) { [weak self] in self?.action() }
        log("\(next.stored) \(status == noErr ? "registered" : "not registered") (status \(status))")
        if let refusal = QuickEntryConflicts.registration(status, next) {
            problem = refusal
            active = false
            if let previous, previous != next {
                active = registrar.register(previous) { [weak self] in self?.action() } == noErr
            }
            return refusal
        }
        active = true
        problem = nil
        if save {
            defaults.set(next.stored, forKey: Self.shortcutKey)
            defaults.set(true, forKey: Self.enabledKey)
        }
        return nil
    }
}

// MARK: - Targets

/// Where the text goes: a new session or one of the recent ones.
enum QuickEntryTarget: Equatable {
    case new
    case chat(String)

    var chatID: String? {
        if case .chat(let id) = self { return id }
        return nil
    }

    /// The page the chat window opens before sending.
    var path: String { chatID.map { "/c/" + $0 } ?? "/" }

    struct Option: Equatable {
        var target: QuickEntryTarget
        var title: String
    }

    static let recentLimit = 8

    /// "Nuova sessione" first, then the most recently active sessions.
    static func options(_ recent: [(id: String, title: String, updatedAt: Double)]) -> [Option] {
        let rows = recent.filter { $0.id.range(of: "^[0-9A-Za-z-]{1,64}$", options: .regularExpression) != nil }
            .sorted { $0.updatedAt > $1.updatedAt }
            .prefix(recentLimit)
        return [Option(target: .new, title: L("Nuova sessione"))] + rows.map { Option(target: .chat($0.id), title: $0.title) }
    }
}

/// What the chat page answered (QuickEntrySend.script), as the panel says it.
enum QuickEntrySendResult: Equatable {
    case sent
    case failed(String)

    static func from(_ answer: Any?, error: Error?) -> QuickEntrySendResult {
        if error != nil || answer as? String == "offline" { return .failed(L("La chat non ha risposto. Il testo è ancora qui: riprova.")) }
        switch answer as? String {
        case "sent": return .sent
        case "draft": return .failed(L("Nella sessione c’è già un testo non inviato: non l’ho toccato. Il testo è ancora qui."))
        case "busy": return .failed(L("Arc sta ancora rispondendo in quella sessione. Il testo è ancora qui: riprova tra poco."))
        default: return .failed(L("La chat non era pronta. Il testo è ancora qui: riprova."))
        }
    }

    /// Before the page is touched: while the window says Earendel's services are not answering (the
    /// banner over the chat says which and what it is doing), nothing is sent and the text stays.
    static func unavailable(servicesAnswering: Bool) -> QuickEntrySendResult? {
        servicesAnswering ? nil : .failed(L("I servizi di Earendel non rispondono adesso: la finestra dice cosa sta facendo. Il testo è ancora qui: riprova quando la chat risponde."))
    }
}

/// Run in the chat page (callAsyncJavaScript, arguments `text` and `chat`, "" for a new session)
/// after the window opened that page: it waits for the page and its box, writes the text there the
/// way typing does, and presses the page's own send button. A draft in the box is never overwritten.
/// No clock runs from the press (work-swift-app-2: a fixed 20 s failed a slow Mac or a chat being
/// restarted): the wait counts only the moments the page has loaded and has no request in flight (the
/// window's startup script counts them in `__earendelPending`), so a page still waiting for the
/// service is waited for, and a page that never shows its box is given up after a minute of such
/// moments (the page's own polls pause the count, they do not start it again).
/// A page that fails to load ends the script with an error, which the panel reports.
enum QuickEntrySend {
    static let script = """
    const quietLimit = typeof quietMs === 'number' ? quietMs : 60000;
    const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
    let idle = 0, missed = 0, nextProbe = Date.now() + 5000;
    const wait = async (ms) => {
      const from = Date.now();
      await sleep(ms);
      const busy = document.readyState !== 'complete' || (window.__earendelPending || 0) > 0;
      if (!busy) {
        idle += Date.now() - from;
        missed = 0;
      } else if (Date.now() >= nextProbe) {
        // A pending page request can outlive the local chat. Probe the chat independently.
        try {
          const response = await fetch('/api/config', {cache: 'no-store', signal: AbortSignal.timeout(5000)});
          missed = response.status >= 500 ? missed + 1 : 0;
        } catch (_) { missed++; }
        nextProbe = Date.now() + 5000;
      }
    };
    const wanted = chat ? '/c/' + chat : '/';
    let input = null;
    while (idle < quietLimit) {
      input = document.getElementById('chat-input');
      if (location.pathname === wanted && input) break;
      input = null;
      await wait(150);
      if (missed >= 2) return 'offline';
    }
    if (!input) return 'not-ready';
    await sleep(300);
    input = document.getElementById('chat-input');
    if (!input || location.pathname !== wanted) return 'not-ready';
    const current = input.tagName === 'TEXTAREA' ? input.value : input.textContent;
    if ((current || '').trim()) return 'draft';
    input.focus();
    if (input.tagName === 'TEXTAREA') {
      input.value = text;
      input.dispatchEvent(new Event('input', {bubbles: true}));
    } else {
      document.execCommand('insertText', false, text);
    }
    idle = 0;
    while (idle < quietLimit) {
      const button = document.getElementById('send-message-button');
      if (button && !button.disabled) { button.click(); return 'sent'; }
      if (document.getElementById('stop-response-button')) return 'busy';
      await wait(150);
      if (missed >= 2) return 'offline';
    }
    return 'not-ready';
    """
}

// MARK: - Panel

/// A panel that takes the keyboard without bringing Earendel forward (the app the person was in stays
/// active); Esc closes it.
final class QuickEntryWindow: NSPanel {
    var onCancel: (() -> Void)?
    /// Impostazioni › Scorciatoie › Detta in Quick Entry (AppShortcuts "dictation").
    var onDictationKey: (() -> Void)?
    override var canBecomeKey: Bool { true }
    override func cancelOperation(_ sender: Any?) { onCancel?() }
    override func performKeyEquivalent(with event: NSEvent) -> Bool {
        if let onDictationKey, AppShortcuts.isDictation(event) { onDictationKey(); return true }
        return super.performKeyEquivalent(with: event)
    }
}

final class QuickEntryPanel: NSObject, NSTextFieldDelegate {
    static let size = NSSize(width: 640, height: 132)

    let window: QuickEntryWindow
    let field = NSTextField(string: "")
    let target = NSPopUpButton(frame: .zero, pullsDown: false)
    let send = NSButton(title: L("Invia"), target: nil, action: nil)
    /// The microphone: hidden until `dictate` is set (the voice session's Dictation.swift).
    let microphone = NSButton(title: "", target: nil, action: nil)
    let status = NSTextField(wrappingLabelWithString: "")

    /// Recent sessions, read each time the panel opens (the sidebar's list).
    var recent: () -> [(id: String, title: String, updatedAt: Double)] = { [] }
    /// The chat window's send; it calls back once with what the page answered.
    var onSend: (String, QuickEntryTarget, @escaping (QuickEntrySendResult) -> Void) -> Void = { _, _, done in
        done(.failed(L("La chat non è ancora pronta: riprova tra poco.")))
    }
    /// Where dictation comes in: it records and hands back the text, which goes after what is in
    /// the field, one space between. Nil leaves the microphone hidden.
    var dictate: ((@escaping (String) -> Void) -> Void)? { didSet { microphone.isHidden = dictate == nil } }
    /// False in the check: the panel is laid out but never put on screen.
    var displays = true

    private(set) var options: [QuickEntryTarget.Option] = []
    private(set) var isOpen = false
    private(set) var sending = false
    private var attempt = 0
    /// The session picked last time, offered again while it is still among the recent ones.
    private var lastTarget: QuickEntryTarget = .new

    override init() {
        window = QuickEntryWindow(contentRect: NSRect(origin: .zero, size: Self.size),
                                  styleMask: [.nonactivatingPanel, .titled, .fullSizeContentView], backing: .buffered, defer: true)
        super.init()
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        [NSWindow.ButtonType.closeButton, .miniaturizeButton, .zoomButton].forEach { window.standardWindowButton($0)?.isHidden = true }
        window.isMovableByWindowBackground = true
        window.level = .floating
        window.hidesOnDeactivate = false
        window.isReleasedWhenClosed = false
        window.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .transient]
        window.onCancel = { [weak self] in self?.close() }
        layout()
    }

    private func layout() {
        field.placeholderString = L("Scrivi ad Arc…")
        field.font = .systemFont(ofSize: 17)
        field.isBordered = false
        field.drawsBackground = false
        field.focusRingType = .none
        field.delegate = self
        field.setAccessibilityLabel(L("Messaggio per Arc"))
        target.setAccessibilityLabel(L("Sessione"))
        send.bezelStyle = .rounded
        send.target = self
        send.action = #selector(submit(_:))
        microphone.image = NSImage(systemSymbolName: "mic", accessibilityDescription: L("Detta"))
        microphone.isBordered = false
        microphone.setAccessibilityLabel(L("Detta"))
        microphone.toolTip = L("Detta")
        microphone.target = self
        microphone.action = #selector(dictatePressed(_:))
        microphone.isHidden = true
        status.font = .systemFont(ofSize: 12)
        status.textColor = .secondaryLabelColor
        status.isHidden = true

        let top = NSStackView(views: [field, microphone])
        top.spacing = 8
        let label = NSTextField(labelWithString: L("Sessione"))
        let hint = NSTextField(labelWithString: L("Invio per inviare · Esc per chiudere"))
        [label, hint].forEach { $0.textColor = .secondaryLabelColor; $0.font = .systemFont(ofSize: 12) }
        let spacer = NSView()
        spacer.setContentHuggingPriority(.defaultLow, for: .horizontal)
        let bottom = NSStackView(views: [label, target, spacer, hint, send])
        bottom.spacing = 8
        let stack = NSStackView(views: [top, bottom, status])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 12
        stack.translatesAutoresizingMaskIntoConstraints = false
        let content = NSVisualEffectView()
        content.material = .popover
        content.state = .active
        content.addSubview(stack)
        window.contentView = content
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 20),
            stack.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -20),
            stack.topAnchor.constraint(equalTo: content.topAnchor, constant: 22),
            top.widthAnchor.constraint(equalTo: stack.widthAnchor),
            bottom.widthAnchor.constraint(equalTo: stack.widthAnchor),
        ])
    }

    /// The shortcut: opens the panel, or closes it when it is already open.
    func toggle() { isOpen ? close() : open() }

    func open() {
        options = QuickEntryTarget.options(recent())
        target.removeAllItems()
        target.addItems(withTitles: options.map(\.title))
        target.selectItem(at: options.firstIndex { $0.target == lastTarget } ?? 0)
        isOpen = true
        guard displays else { return }
        // Centred on the screen with the pointer, a fifth of the way down.
        let screen = NSScreen.screens.first { NSMouseInRect(NSEvent.mouseLocation, $0.frame, false) } ?? NSScreen.main
        if let area = screen?.visibleFrame {
            window.setFrameOrigin(NSPoint(x: area.midX - Self.size.width / 2, y: area.maxY - area.height * 0.22 - Self.size.height))
        }
        window.makeKeyAndOrderFront(nil)
        window.makeFirstResponder(field)
        NSLog("Earendel: Quick Entry panel opened (visible %d, key %d)", window.isVisible ? 1 : 0, window.isKeyWindow ? 1 : 0)
    }

    func close() {
        isOpen = false
        if displays { window.orderOut(nil) }
    }

    var chosen: QuickEntryTarget {
        let index = target.indexOfSelectedItem
        return options.indices.contains(index) ? options[index].target : .new
    }

    @objc func submit(_ sender: Any?) {
        let text = field.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !sending else { return }
        let destination = chosen
        lastTarget = destination
        attempt += 1
        let mine = attempt
        sending = true
        field.isEnabled = false
        send.isEnabled = false
        show(L("Invio…"))
        let started = ProcessInfo.processInfo.systemUptime
        Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] timer in
            guard let self, self.sending, self.attempt == mine else {
                timer.invalidate()
                return
            }
            let elapsed = Int(ProcessInfo.processInfo.systemUptime - started)
            self.show(L("Attendo la chat per inviare il testo (\(elapsed) s)."))
        }
        onSend(text, destination) { [weak self] result in
            guard let self, mine == self.attempt else { return }
            self.finished(result, destination)
        }
    }

    /// The page's answer, also when it comes after the panel was closed: a failure opens the panel
    /// again with the text and its session, so nothing typed is lost.
    private func finished(_ result: QuickEntrySendResult, _ destination: QuickEntryTarget) {
        sending = false
        field.isEnabled = true
        send.isEnabled = true
        switch result {
        case .sent:
            field.stringValue = ""
            show(nil)
            close()
        case .failed(let message):
            if !isOpen { open() }
            if let index = options.firstIndex(where: { $0.target == destination }) { target.selectItem(at: index) }
            show(message)
        }
    }

    private func show(_ message: String?) {
        status.stringValue = message ?? ""
        status.isHidden = message == nil
    }

    @objc func dictatePressed(_ sender: Any?) {
        dictate? { [weak self] text in
            guard let self, !text.isEmpty else { return }
            let current = self.field.stringValue
            self.field.stringValue = current.isEmpty ? text : current + (current.last?.isWhitespace == true ? "" : " ") + text
        }
    }

    func control(_ control: NSControl, textView: NSTextView, doCommandBy selector: Selector) -> Bool {
        if selector == #selector(NSResponder.insertNewline(_:)) { submit(nil); return true }
        if selector == #selector(NSResponder.cancelOperation(_:)) { close(); return true }
        return false
    }
}

// MARK: - Setting

/// Anything with an on/off state: the checkbox here, Impostazioni's own switch there.
protocol QuickEntryToggle: NSControl {
    var state: NSControl.StateValue { get set }
}

extension NSButton: QuickEntryToggle {}

/// The setting of Impostazioni › Generale: on/off, the combination (click, then press it), and why a
/// combination was refused. Impostazioni passes its own switch and buttons and shows the parts in two
/// rows of its own (`stacked: false`, the message through `onMessage`); stacked, it lays them out
/// itself.
final class QuickEntryShortcutControl: NSStackView {
    let enabled: any QuickEntryToggle
    let record: NSButton
    let reset: NSButton
    let message = NSTextField(wrappingLabelWithString: "")
    /// The message, for a page that shows it in its own place.
    var onMessage: ((String) -> Void)?
    let center: QuickEntryHotKeyCenter
    private var monitor: Any?
    private(set) var recording = false

    init(center: QuickEntryHotKeyCenter = .shared, toggle: (any QuickEntryToggle)? = nil,
         button: (String) -> NSButton = { NSButton(title: $0, target: nil, action: nil) }, stacked: Bool = true) {
        self.center = center
        enabled = toggle ?? NSButton(checkboxWithTitle: L("Apri Quick Entry da qualunque app con"), target: nil, action: nil)
        record = button("")
        reset = button(L("Ripristina", context: "reset"))
        super.init(frame: .zero)
        orientation = .vertical
        alignment = .leading
        spacing = 6
        enabled.target = self
        enabled.action = #selector(toggled(_:))
        if toggle == nil { record.bezelStyle = .rounded; reset.bezelStyle = .rounded }
        record.target = self
        record.action = #selector(startRecording(_:))
        record.setAccessibilityLabel(L("Scorciatoia di Quick Entry"))
        reset.target = self
        reset.action = #selector(resetPressed(_:))
        message.font = .systemFont(ofSize: 12)
        message.textColor = .secondaryLabelColor
        message.preferredMaxLayoutWidth = 420
        if stacked {
            let row = NSStackView(views: [enabled, record, reset])
            row.spacing = 8
            addArrangedSubview(row)
            addArrangedSubview(message)
        }
        refresh()
    }

    required init?(coder: NSCoder) { fatalError("not used") }

    func refresh(_ problem: String? = nil) {
        enabled.state = center.enabled ? .on : .off
        record.title = recording ? L("Premi la combinazione…") : center.shortcut.title
        record.isEnabled = center.enabled
        reset.isEnabled = center.enabled && center.shortcut != .standard
        message.stringValue = problem ?? center.problem ?? L("Un pannello sopra ogni app: scrivi, scegli la sessione, Invio.")
        onMessage?(message.stringValue)
    }

    @objc func toggled(_ sender: Any?) {
        refresh(center.apply(center.shortcut, enabled: enabled.state == .on))
    }

    @objc func resetPressed(_ sender: Any?) {
        refresh(center.apply(.standard, enabled: true))
    }

    @objc func startRecording(_ sender: Any?) {
        guard !recording else { return }
        recording = true
        center.pause()
        refresh()
        monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            guard let self else { return event }
            self.pressed(QuickEntryShortcut(event: event))
            return nil
        }
    }

    /// The combination pressed while recording; Esc alone stops without changing anything.
    func pressed(_ shortcut: QuickEntryShortcut) {
        if let monitor { NSEvent.removeMonitor(monitor) }
        monitor = nil
        if recording { center.resume() }
        recording = false
        if shortcut.keyCode == UInt32(kVK_Escape) && shortcut.modifiers.isEmpty { return refresh() }
        refresh(center.apply(shortcut, enabled: true))
    }

    deinit {
        if let monitor { NSEvent.removeMonitor(monitor) }
        if recording { center.resume() }
    }
}
