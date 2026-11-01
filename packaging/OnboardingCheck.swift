import Cocoa

/// Drives la presentazione without the app (tests/test_onboarding.py): first launch and second,
/// Salta saves nothing, the answers reach the settings and the memory, Rifai edits instead of
/// adding, the voice step only with the voice package, the greeting without a model.
/// The host's memory is a fake that answers like personal_memory.rs; no network, no model.

final class FakeMemoryHost {
    var entries: [[String: Any]] = []
    var calls: [String] = []
    var next = 1
    var clock = 100.0

    var texts: [String] { entries.compactMap { $0["text"] as? String } }

    func send(_ method: String, _ path: String, _ body: [String: Any]?, _ done: @escaping (Int, [String: Any]?) -> Void) {
        calls.append("\(method) \(path)")
        let view = { () -> [String: Any] in ["entries": self.entries, "pending": [], "used": 0, "limit": 1500] }
        let text = body?["text"] as? String ?? ""
        if method == "POST", path == "/earendel/memory/entries" {
            guard !text.isEmpty, text.count <= 300 else { return done(400, ["reason": "too_long"]) }
            clock += 1
            entries.append(["id": "m\(next)", "text": text, "source": "page", "added_at": clock])
            next += 1
            return done(200, view())
        }
        let id = String(path.split(separator: "/").last ?? "")
        guard let index = entries.firstIndex(where: { $0["id"] as? String == id }) else { return done(404, ["reason": "not_found"]) }
        if method == "POST" { entries[index]["text"] = text } else if method == "DELETE" { entries.remove(at: index) }
        done(200, view())
    }
}

@main
enum OnboardingCheck {
    static var failures = 0

    static func expect(_ condition: Bool, _ message: String) {
        if !condition { failures += 1; FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8)) }
    }

    static let accents = [OnboardingAccent(id: "earendel", title: "Earendel", light: 0x1f5f7a, dark: 0xc7e6f3),
                          OnboardingAccent(id: "sage", title: "Salvia", light: 0x2e6650, dark: 0xbfe3cf)]

    final class LookLog {
        var previews: [(String, OnboardingTheme)] = []
        var restores = 0
        var saves: [(String, OnboardingTheme)] = []
    }

    static func look(_ log: LookLog, defaults: UserDefaults) -> OnboardingLook {
        OnboardingLook(accents: accents, accent: defaults.string(forKey: "EarendelAccent") ?? "earendel",
                       theme: OnboardingTheme(rawValue: defaults.string(forKey: "EarendelAppearance") ?? "") ?? .dark,
                       preview: { log.previews.append(($0, $1)) },
                       restore: { log.restores += 1 },
                       save: { accent, theme in
                           log.saves.append((accent, theme))
                           defaults.set(accent, forKey: "EarendelAccent")
                           defaults.set(theme.rawValue, forKey: "EarendelAppearance")
                       })
    }

    static func fresh(_ name: String) -> UserDefaults {
        let defaults = UserDefaults(suiteName: "earendel.onboarding.check.\(name)")!
        defaults.removePersistentDomain(forName: "earendel.onboarding.check.\(name)")
        defaults.set("it-IT", forKey: "chatLocale")
        return defaults
    }

    static func domain(_ defaults: UserDefaults, _ name: String) -> [String: Any] {
        defaults.persistentDomain(forName: "earendel.onboarding.check.\(name)") ?? [:]
    }

    static func make(_ defaults: UserDefaults, host: FakeMemoryHost, log: LookLog, voice: Bool,
                     greeting: String? = nil) -> OnboardingView {
        let store = OnboardingStore(defaults: defaults)
        let view = OnboardingView(look: look(log, defaults: defaults), store: store,
                                  memory: OnboardingMemory(store: store, send: host.send), voice: voice)
        view.greet = { _, done in done(greeting) }
        view.pickFolder = { _, done in done(URL(fileURLWithPath: "/Users/someone/Code", isDirectory: true)) }
        view.frame = NSRect(x: 0, y: 0, width: 900, height: 700)
        return view
    }

    static func main() {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        firstAndSecondLaunch()
        skipSavesNothing()
        answersReachSettingsAndMemory()
        redoEditsTheSameEntries()
        voiceStepOnlyWithThePackage()
        summaryEditReturnsToTheSummary()
        greetingWithoutAModel()
        theAppearanceIsAspettos()
        if let folder = ProcessInfo.processInfo.environment["EARENDEL_ONBOARDING_RENDER"] { render(to: URL(fileURLWithPath: folder)) }
        print(failures == 0 ? "PASS" : "FAIL \(failures)")
        exit(failures == 0 ? 0 : 1)
    }

    static func firstAndSecondLaunch() {
        let defaults = fresh("launch")
        expect(OnboardingStore(defaults: defaults).shouldShow, "a first launch shows the presentation")
        let view = make(defaults, host: FakeMemoryHost(), log: LookLog(), voice: false)
        view.nameField.stringValue = "Giuseppe"
        view.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification))
        while !view.flow.atSummary { view.continuePressed(nil) }
        view.continuePressed(nil)
        expect(!OnboardingStore(defaults: defaults).shouldShow, "after Salva the second launch does not show it")
        let skipped = fresh("launch-skip")
        make(skipped, host: FakeMemoryHost(), log: LookLog(), voice: false).skipPressed(nil)
        expect(!OnboardingStore(defaults: skipped).shouldShow, "after Salta the second launch does not show it either")
    }

    static func skipSavesNothing() {
        let defaults = fresh("skip")
        defaults.set("Old", forKey: "EarendelPersonName")
        let before = domain(defaults, "skip")
        let host = FakeMemoryHost()
        let log = LookLog()
        let view = make(defaults, host: host, log: log, voice: true)
        var closed = false
        view.onClose = { closed = true }
        var language: String?
        view.onLanguage = { language = $0 }
        view.nameField.stringValue = "Giuseppe"
        view.continuePressed(nil)
        expect(view.flow.step == .accent && !view.skip.isHidden, "Salta is shown on the accent step")
        view.dotPressed(view.dots[1])
        expect(log.previews.last?.0 == "sage", "the dot applies the accent at once: \(log.previews)")
        view.continuePressed(nil)
        view.themeChoice.selectedSegment = 1
        view.themeChanged(nil)
        view.continuePressed(nil)
        view.languageChoice.selectedSegment = 1
        view.languageChanged(nil)
        view.skipPressed(nil)
        var after = domain(defaults, "skip")
        expect(after.removeValue(forKey: OnboardingStore.seenKey) as? Bool == true, "Salta remembers only that it was offered")
        expect(NSDictionary(dictionary: after).isEqual(to: before), "Salta saves no setting: \(after)")
        expect(host.calls.isEmpty, "Salta writes nothing to the memory: \(host.calls)")
        expect(log.restores == 1 && log.saves.isEmpty, "Salta puts back the saved colour and theme")
        expect(closed && language == nil, "Salta closes without touching the chat's language")
    }

    static func answersReachSettingsAndMemory() {
        let defaults = fresh("save")
        let host = FakeMemoryHost()
        let log = LookLog()
        let view = make(defaults, host: host, log: log, voice: true, greeting: nil)
        var language: String?, voice: Bool?
        view.onLanguage = { language = $0 }
        view.onVoice = { voice = $0 }
        expect(!view.primary.isEnabled, "Continua waits for a name")
        view.continuePressed(nil)
        expect(view.flow.step == .name, "no name, no next step")
        view.nameField.stringValue = "Giuseppe Albrizio"
        view.callField.stringValue = "Beppe"
        view.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification))
        expect(view.primary.isEnabled && view.primary.title == "Continua", "a name enables Continua")
        view.continuePressed(nil)
        view.dotPressed(view.dots[1]); view.continuePressed(nil)
        view.themeChoice.selectedSegment = 0; view.themeChanged(nil); view.continuePressed(nil)
        view.languageChoice.selectedSegment = 1; view.languageChanged(nil); view.continuePressed(nil)
        expect(view.flow.step == .about, "the fifth step is about the person")
        view.aboutField.stringValue = "Sviluppo app per il Mac.\nVoglio aiuto con i test."
        view.continuePressed(nil)
        view.chooseFolderPressed(nil); view.continuePressed(nil)
        view.voiceChoice.selectedSegment = 1; view.voiceChanged(nil); view.continuePressed(nil)
        expect(view.flow.atSummary && view.primary.title == "Salva", "the summary ends with Salva")
        expect(Set(view.editButtons.keys) == Set(OnboardingStep.allCases.filter { $0 != .summary }), "every answer has Modifica")
        expect(host.calls.isEmpty && log.saves.isEmpty && OnboardingStore(defaults: defaults).shouldShow, "nothing is saved before Salva")
        view.continuePressed(nil)

        expect(defaults.string(forKey: "EarendelPersonName") == "Giuseppe Albrizio", "the name is Generale's")
        expect(defaults.string(forKey: OnboardingStore.callNameKey) == "Beppe", "the name Arc uses")
        expect(defaults.string(forKey: "chatLocale") == "en-US" && language == "en-US", "the chat's language, and the chat is told")
        expect(defaults.string(forKey: OnboardingStore.aboutKey) == "Sviluppo app per il Mac. Voglio aiuto con i test.", "the about line")
        expect(defaults.string(forKey: OnboardingStore.projectsFolderKey) == "/Users/someone/Code", "the projects folder")
        expect(defaults.object(forKey: OnboardingStore.readAloudKey) as? Bool == false && !OnboardingStore.dictation(defaults) && voice == false, "voice off")
        expect(log.saves.count == 1 && log.saves[0].0 == "sage" && log.saves[0].1 == .system, "accent and theme through Aspetto: \(log.saves)")
        expect(host.texts == ["Mi chiamo Giuseppe Albrizio. Chiamami Beppe.", "Rispondimi in inglese.",
                              "Di me e di Earendel: Sviluppo app per il Mac. Voglio aiuto con i test.",
                              "I miei progetti sono in /Users/someone/Code."], "the memory, confirmed: \(host.texts)")
        expect(host.calls.allSatisfy { $0 == "POST /earendel/memory/entries" }, "added as entries the person wrote, never as proposals")
        expect(view.finished && view.greeting == "Nice to meet you, Beppe. I'm ready when you are." && view.primary.title == "Inizia", "the fixed line without a model: \(view.greeting)")
        var closed = false
        view.onClose = { closed = true }
        view.continuePressed(nil)
        expect(closed, "Inizia closes the presentation")
    }

    static func redoEditsTheSameEntries() {
        let defaults = fresh("redo")
        let host = FakeMemoryHost()
        let first = make(defaults, host: host, log: LookLog(), voice: false)
        first.nameField.stringValue = "Giuseppe"
        first.continuePressed(nil); first.continuePressed(nil); first.continuePressed(nil); first.continuePressed(nil)
        first.aboutField.stringValue = "Faccio app."
        while !first.flow.atSummary { first.continuePressed(nil) }
        first.continuePressed(nil)
        let ids = host.entries.compactMap { $0["id"] as? String }
        expect(ids.count == 3, "name, language and about: \(host.texts)")
        // The person deletes the language entry from Memoria meanwhile.
        host.entries.removeAll { $0["text"] as? String == "Rispondimi in italiano." }

        // Rifai: the same answers come back, ready to change.
        let again = make(defaults, host: host, log: LookLog(), voice: false)
        expect(again.flow.answers.name == "Giuseppe" && again.flow.answers.about == "Faccio app.", "Rifai starts from the saved answers")
        expect(again.nameField.stringValue == "Giuseppe", "the name field shows it")
        again.nameField.stringValue = "Beppe"
        again.continuePressed(nil); again.continuePressed(nil); again.continuePressed(nil); again.continuePressed(nil)
        again.aboutField.stringValue = ""
        while !again.flow.atSummary { again.continuePressed(nil) }
        again.continuePressed(nil)
        expect(host.texts.contains("Mi chiamo Beppe.") && !host.texts.contains("Mi chiamo Giuseppe."), "the name entry is edited: \(host.texts)")
        expect(host.entries.first { $0["text"] as? String == "Mi chiamo Beppe." }?["id"] as? String == ids[0], "same entry, same id")
        expect(host.texts.contains("Rispondimi in italiano."), "an entry deleted meanwhile is written again")
        expect(!host.texts.contains { $0.hasPrefix("Di me") }, "an answer emptied removes its entry")
        expect(host.entries.count == 2, "no duplicates: \(host.texts)")
    }

    static func voiceStepOnlyWithThePackage() {
        expect(!OnboardingStep.shown(voice: false).contains(.voice) && OnboardingStep.shown(voice: true).contains(.voice), "voice only with the package")
        let defaults = fresh("novoice")
        let view = make(defaults, host: FakeMemoryHost(), log: LookLog(), voice: false)
        view.nameField.stringValue = "G"
        var seen: [OnboardingStep] = [view.flow.step]
        while !view.flow.atSummary { view.continuePressed(nil); seen.append(view.flow.step) }
        expect(seen == [.name, .accent, .theme, .language, .about, .folder, .summary], "the steps without voice: \(seen)")
        view.continuePressed(nil)
        expect(defaults.object(forKey: OnboardingStore.readAloudKey) == nil && OnboardingStore.dictation(defaults), "no voice step, voice settings untouched")
    }

    static func summaryEditReturnsToTheSummary() {
        let view = make(fresh("edit"), host: FakeMemoryHost(), log: LookLog(), voice: true)
        view.nameField.stringValue = "G"
        while !view.flow.atSummary { view.continuePressed(nil) }
        view.editPressed(view.editButtons[.about]!)
        expect(view.flow.step == .about && view.primary.title == "Continua" && !view.skip.isHidden, "Modifica opens the step")
        view.aboutField.stringValue = "Altro"
        view.continuePressed(nil)
        expect(view.flow.atSummary && view.flow.answers.about == "Altro", "Continua goes back to the summary")
        expect(view.flow.progress == (7, 7), "seven questions with voice")
    }

    /// PNGs of the steps in both appearances, for a person to look at.
    static func render(to folder: URL) {
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        for (name, appearance) in [("light", NSAppearance.Name.aqua), ("dark", .darkAqua)] {
            let view = make(fresh("render-\(name)"), host: FakeMemoryHost(), log: LookLog(), voice: true)
            view.appearance = NSAppearance(named: appearance)
            func shot(_ step: String) {
                view.layoutSubtreeIfNeeded()
                guard let bitmap = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return }
                view.cacheDisplay(in: view.bounds, to: bitmap)
                try? bitmap.representation(using: .png, properties: [:])?.write(to: folder.appendingPathComponent("\(name)-\(step).png"))
            }
            shot("1-name")
            view.nameField.stringValue = "Giuseppe"
            view.callField.stringValue = "Beppe"
            view.continuePressed(nil)
            view.dotPressed(view.dots[1])
            shot("2-accent")
            view.continuePressed(nil); view.continuePressed(nil); view.continuePressed(nil)
            view.aboutField.stringValue = "Sviluppo app per il Mac e voglio aiuto con i test."
            shot("5-about")
            while !view.flow.atSummary { view.continuePressed(nil) }
            shot("8-summary")
            view.continuePressed(nil)
            shot("9-done")
        }
    }

    /// The app's look is Aspetto's: its accents, its keys, nothing saved before Salva.
    static func theAppearanceIsAspettos() {
        let defaults = fresh("aspetto")
        let look = OnboardingLook.app(defaults)
        expect(look.accents.map(\.id) == AccentChoice.allCases.map(\.rawValue), "the dots are Aspetto's accents")
        expect(look.accent == AppearanceSettings(defaults).accent.rawValue && look.theme.rawValue == AppearanceSettings(defaults).theme.rawValue, "starts from the saved look")
        look.preview("sage", .light)
        expect(defaults.object(forKey: AppearanceSettings.accentKey) == nil, "a preview saves nothing")
        expect(EarendelLook.accent == .sage, "a preview applies the accent at once")
        look.restore()
        expect(EarendelLook.accent == AppearanceSettings(defaults).accent, "Salta puts the saved accent back")
        look.save("plum", .system)
        expect(defaults.string(forKey: AppearanceSettings.accentKey) == "plum" && defaults.string(forKey: WorkspacePrefs.appearanceKey) == "system",
               "Salva writes Aspetto's own keys")
        applyEverywhere(AppearanceSettings(), syncReasoning: false)
    }

    static func greetingWithoutAModel() {
        var answers = OnboardingAnswers()
        answers.name = "Giuseppe"
        expect(OnboardingGreeting.fixed(answers) == "Piacere, Giuseppe. Quando vuoi, sono qui.", "fixed Italian line")
        answers.language = "en-US"
        expect(OnboardingGreeting.fixed(answers).hasPrefix("Nice to meet you, Giuseppe"), "fixed English line")
        expect(OnboardingGreeting.clean("<think>x</think>\n\"Ciao Giuseppe, benvenuto!\"\nAltro") == "Ciao Giuseppe, benvenuto!", "one clean line")
        expect(OnboardingGreeting.clean(String(repeating: "a", count: 200)) == nil && OnboardingGreeting.clean("  ") == nil, "a long or empty reply keeps the fixed line")
        expect(!OnboardingGreeting.prompt(answers).contains("Sviluppo"), "the model gets only name and language")
        let view = make(fresh("greet"), host: FakeMemoryHost(), log: LookLog(), voice: false, greeting: "Ciao Giuseppe, eccomi.")
        view.nameField.stringValue = "Giuseppe"
        while !view.flow.atSummary { view.continuePressed(nil) }
        view.continuePressed(nil)
        expect(view.greeting == "Ciao Giuseppe, eccomi.", "the model's line replaces the fixed one when it comes")
        let long = OnboardingAnswers(name: String(repeating: "x", count: 400), about: String(repeating: "y", count: 400))
        expect(long.memory.allSatisfy { $0.text.count <= 300 }, "every memory entry fits the host's 300 characters")
    }
}
