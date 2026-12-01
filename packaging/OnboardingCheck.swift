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
        if method == "GET", path == "/earendel/memory" { return done(200, view()) }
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

    /// E-046: Rifai filled the voice answer from read-aloud alone and Salva wrote it to dictation
    /// too, so Rifai then Salva with nothing changed turned dictation off. An unchanged answer
    /// writes neither; a changed one sets both, as the step asks one question.
    static func redoKeepsEachVoiceSetting() {
        let defaults = fresh("redo-voice")
        defaults.set(true, forKey: OnboardingStore.seenKey)
        defaults.set(false, forKey: OnboardingStore.readAloudKey)
        defaults.set(true, forKey: OnboardingStore.dictationKey)
        let store = OnboardingStore(defaults: defaults)
        let start = store.current(accent: "", theme: .dark)
        store.save(start, voiceShown: true, from: start)
        expect(defaults.bool(forKey: OnboardingStore.dictationKey) && !defaults.bool(forKey: OnboardingStore.readAloudKey),
               "Rifai then Salva, nothing changed: each voice setting keeps its own value")
        var changed = start
        changed.voice = true
        store.save(changed, voiceShown: true, from: start)
        expect(defaults.bool(forKey: OnboardingStore.readAloudKey) && OnboardingStore.dictation(defaults), "a changed answer sets both")
    }

    /// E-046: a layout that is none of the three presets read as Semplice and Salva wrote Semplice
    /// over it. It stays unless the person picks a preset.
    static func redoKeepsAHandMadeLayout() {
        let defaults = fresh("redo-layout")
        defaults.set(true, forKey: OnboardingStore.seenKey)
        LayoutPreset.develop.save(defaults)
        WorkspacePrefs(defaults: defaults).rightColumnOpen = !LayoutPreset.develop.panel
        expect(LayoutPreset.current(defaults) == nil, "a hand-made layout")
        let before = LayoutPreset.snapshot(defaults).mapValues { $0.map { "\($0)" } }
        let store = OnboardingStore(defaults: defaults)
        let start = store.current(accent: "", theme: .dark)
        store.save(start, voiceShown: false, from: start)
        expect(LayoutPreset.snapshot(defaults).mapValues { $0.map { "\($0)" } } == before, "Rifai then Salva keeps the hand-made layout")
        var picked = start
        picked.layout = .focus
        store.save(picked, voiceShown: false, from: start)
        expect(LayoutPreset.current(defaults) == .focus, "a picked preset is saved")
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
        // EARENDEL_LANGUAGE=en (tests/test_onboarding.py): every step in English, nothing Italian.
        if L10n.isEnglish && !L10n.table.isEmpty {
            inEnglish()
            if let folder = ProcessInfo.processInfo.environment["EARENDEL_ONBOARDING_RENDER"] { render(to: URL(fileURLWithPath: folder)) }
            print(failures == 0 ? "PASS" : "FAIL \(failures)")
            exit(failures == 0 ? 0 : 1)
        }
        firstAndSecondLaunch()
        seenStaysWithThePersonsData()
        skipSavesNothing()
        answersReachSettingsAndMemory()
        redoEditsTheSameEntries()
        theLanguageSwitchKeepsTheLanguageLine()
        redoKeepsEachVoiceSetting()
        redoKeepsAHandMadeLayout()
        voiceStepOnlyWithThePackage()
        voiceWaitsForAnAnswer()
        theNameReachesTheChatAccount()
        summaryEditReturnsToTheSummary()
        backDuringAnEditReturnsToTheSummary()
        greetingWithoutAModel()
        theAppearanceIsAspettos()
        continuaFollowsTheAccentDot()
        typingKeepsEveryKey()
        noNativeControlAtAnyStep()
        fitsTheNarrowestChat()
        layoutsApplyTheirZonesAndStay()
        appsAskBeforeLooking()
        nothingReachesTheChatUnderneath()
        choicesShowWhileChosen()
        appsAnswerStaysAfterBackAndEdit()
        if let folder = ProcessInfo.processInfo.environment["EARENDEL_ONBOARDING_RENDER"] { render(to: URL(fileURLWithPath: folder)) }
        print(failures == 0 ? "PASS" : "FAIL \(failures)")
        exit(failures == 0 ? 0 : 1)
    }

    static func go(_ view: OnboardingView, _ step: OnboardingStep) {
        while view.flow.step != step && !view.flow.atSummary { view.continuePressed(nil) }
    }

    static let listing: [[String: Any]] = [("github", "GitHub"), ("linear", "Linear"), ("atlassian", "Jira e Confluence"),
                                           ("sentry", "Sentry"), ("notion", "Notion")].map { id, title in
        ["id": id, "title": title, "description": "\(title) per Arc", "state": id == "github" ? "connected" : "needs_auth"]
    }

    static func firstAndSecondLaunch() {
        let defaults = fresh("launch")
        expect(OnboardingStore(defaults: defaults).shouldShow, "a first launch shows the presentation")
        let view = make(defaults, host: FakeMemoryHost(), log: LookLog(), voice: false)
        view.nameField.stringValue = "TestUser"
        view.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification))
        while !view.flow.atSummary { view.continuePressed(nil) }
        view.continuePressed(nil)
        expect(!OnboardingStore(defaults: defaults).shouldShow, "after Salva the second launch does not show it")
        let skipped = fresh("launch-skip")
        make(skipped, host: FakeMemoryHost(), log: LookLog(), voice: false).skipPressed(nil)
        expect(!OnboardingStore(defaults: skipped).shouldShow, "after Salta the second launch does not show it either")
    }

    /// 2026-11-26/28: a new build showed the nine steps again on a Mac with Earendel's data. «Done» is
    /// kept with the person's data too (<support>/onboarding-seen), so it holds when the app's macOS
    /// preferences are gone while the data stays.
    static func seenStaysWithThePersonsData() {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("onboarding-seen-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: folder) }
        let marker = folder.appendingPathComponent("onboarding-seen")
        let first = OnboardingStore(defaults: fresh("data"), marker: marker)
        expect(first.shouldShow, "with neither preference nor marker the presentation shows")
        first.markSeen()
        expect(FileManager.default.fileExists(atPath: marker.path), "Salta or Salva writes the marker beside the data")
        expect(!OnboardingStore(defaults: fresh("data-prefs-lost"), marker: marker).shouldShow,
               "preferences lost, data kept: the presentation is not shown again")
        // A Mac that did it before the marker existed: seen in its preferences, no marker yet.
        // The launch writes the marker, so losing the preferences later does not show it again.
        let earlier = folder.appendingPathComponent("earlier/onboarding-seen")
        let before = fresh("data-earlier")
        before.set(true, forKey: OnboardingStore.seenKey)
        expect(!OnboardingStore(defaults: before, marker: earlier).showAtLaunch(), "seen in the preferences: not shown at launch")
        expect(FileManager.default.fileExists(atPath: earlier.path), "and the launch keeps it beside the data too")
        expect(OnboardingStore(defaults: fresh("data-new"), marker: folder.appendingPathComponent("new/onboarding-seen")).showAtLaunch(),
               "a new person: shown at launch")
        // First start 2026-12-01: the voice's models came down although the voice was «Non scelta». Only
        // a yes reaches the engine's downloads (arc-settings.json `voice`, beside the marker).
        let host = folder.appendingPathComponent("arc-settings.json")
        OnboardingStore(defaults: fresh("voice-none"), marker: marker).save(OnboardingAnswers(), voiceShown: true, from: OnboardingAnswers())
        expect(!FileManager.default.fileExists(atPath: host.path), "voice not chosen: nothing for the engine to download")
        var yes = OnboardingAnswers()
        yes.voice = true
        OnboardingStore(defaults: fresh("voice-yes"), marker: marker).save(yes, voiceShown: true, from: OnboardingAnswers())
        let chosen = (try? JSONSerialization.jsonObject(with: Data(contentsOf: host))) as? [String: Any]
        expect(chosen?["voice"] as? Bool == true, "voice chosen: the engine downloads it: \(String(describing: chosen))")
        let support = ProcessInfo.processInfo.environment["EARENDEL_SUPPORT_DIR"] ?? ""
        expect(OnboardingStore.app().marker?.path == URL(fileURLWithPath: support).appendingPathComponent("onboarding-seen").path,
               "the app's store keeps the marker in the support folder: \(OnboardingStore.app().marker?.path ?? "none")")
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
        view.nameField.stringValue = "TestUser"
        view.continuePressed(nil)
        expect(view.flow.step == .accent && !view.skip.isHidden, "Salta is shown on the accent step")
        view.dotPressed(view.dots[1])
        expect(log.previews.last?.0 == "sage", "the dot applies the accent at once: \(log.previews)")
        view.continuePressed(nil)
        view.themeChoice.selectedSegment = 1
        view.themeChanged(nil)
        view.continuePressed(nil)
        view.continuePressed(nil)
        view.layoutPicker.pick(view.layoutPicker.tiles[2])
        view.continuePressed(nil)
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
        var language: String?, voice: Bool?, laidOut = 0
        view.onLayout = { laidOut += 1 }
        view.onLanguage = { language = $0 }
        view.onVoice = { voice = $0 }
        expect(!view.primary.isEnabled, "Continua waits for a name")
        // The step says what it waits for (wiped install 2026-11-26: Continue did nothing, said nothing),
        // and the fields carry their visible labels for VoiceOver.
        expect(!view.nameHint.isHiddenOrHasHiddenAncestor && view.nameHint.stringValue == "Scrivi il tuo nome per continuare.", "the step says it needs a name")
        expect(view.nameField.accessibilityLabel() == "Nome" && view.callField.accessibilityLabel() == "Arc ti chiama", "fields labelled: \(view.nameField.accessibilityLabel() ?? "nil")")
        view.continuePressed(nil)
        expect(view.flow.step == .name, "no name, no next step")
        view.nameField.stringValue = "Ada Rossi"
        view.callField.stringValue = "Beppe"
        view.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification))
        expect(view.primary.isEnabled && view.primary.title == "Continua", "a name enables Continua")
        expect(view.nameHint.isHidden, "with a name the hint goes")
        view.continuePressed(nil)
        view.dotPressed(view.dots[1]); view.continuePressed(nil)
        view.themeChoice.selectedSegment = 0; view.themeChanged(nil); view.continuePressed(nil)
        expect(view.flow.step == .layout && view.layoutPicker.selected == .simple, "the layout follows the theme, from the saved one")
        view.layoutPicker.pick(view.layoutPicker.tiles[1])
        view.continuePressed(nil)
        expect(view.flow.step == .apps, "then the apps")
        view.continuePressed(nil)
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

        expect(defaults.string(forKey: "EarendelPersonName") == "Ada Rossi", "the name is Generale's")
        expect(defaults.string(forKey: OnboardingStore.callNameKey) == "Beppe", "the name Arc uses")
        expect(defaults.string(forKey: "chatLocale") == "en-US" && language == "en-US", "the chat's language, and the chat is told")
        expect(defaults.string(forKey: OnboardingStore.aboutKey) == "Sviluppo app per il Mac. Voglio aiuto con i test.", "the about line")
        expect(defaults.string(forKey: OnboardingStore.projectsFolderKey) == "/Users/someone/Code", "the projects folder")
        expect(defaults.object(forKey: OnboardingStore.readAloudKey) as? Bool == false && !OnboardingStore.dictation(defaults) && voice == false, "voice off")
        expect(laidOut >= 1 && LayoutPreset.current(defaults) == .develop, "Salva keeps the chosen layout in the window's own state")
        expect(log.saves.count == 1 && log.saves[0].0 == "sage" && log.saves[0].1 == .system, "accent and theme through Aspetto: \(log.saves)")
        expect(host.texts == ["Mi chiamo Ada Rossi. Chiamami Beppe.", "Rispondimi in inglese.",
                              "Di me e di Earendel: Sviluppo app per il Mac. Voglio aiuto con i test.",
                              "I miei progetti sono in /Users/someone/Code."], "the memory, confirmed: \(host.texts)")
        expect(host.calls.allSatisfy { $0 == "POST /earendel/memory/entries" }, "added as entries the person wrote, never as proposals")
        expect(view.finished && view.greeting == "Nice to meet you, Beppe. I'm ready when you are." && view.primary.title == "Inizia", "the fixed line without a model: \(view.greeting)")
        var closed = false
        view.onClose = { closed = true }
        view.continuePressed(nil)
        expect(closed, "Inizia closes the presentation")
    }

    /// Impostazioni › Lingua changes the answer language: the presentation's own line follows it (seen
    /// live 2026-11-26: English app, «Rispondimi in italiano.» in Memoria, Italian summaries). A line
    /// the person edited or wrote is never touched.
    static func theLanguageSwitchKeepsTheLanguageLine() {
        let defaults = fresh("language-switch")
        let store = OnboardingStore(defaults: defaults)
        let host = FakeMemoryHost()
        host.entries = [["id": "m1", "text": "Rispondimi in italiano.", "source": "page", "added_at": 1.0],
                        ["id": "m2", "text": "Rispondimi in italiano quando parlo di cucina.", "source": "page", "added_at": 2.0]]
        store.memoryIDs = ["language": "m1"]
        let memory = OnboardingMemory(store: store, send: host.send)
        var changed: Bool?
        memory.followLanguage(english: true) { changed = $0 }
        expect(changed == true && host.texts == ["Answer me in English.", "Rispondimi in italiano quando parlo di cucina."], "to English: \(host.texts)")
        memory.followLanguage(english: true) { changed = $0 }
        expect(changed == false && host.calls.filter { $0.hasPrefix("POST") }.count == 1, "already true: nothing written")
        memory.followLanguage(english: false) { changed = $0 }
        expect(changed == true && host.texts[0] == "Rispondimi in italiano.", "back to Italian: \(host.texts)")

        // The person edited the presentation's line: it is theirs now.
        host.entries[0]["text"] = "Rispondimi in italiano, con calma."
        memory.followLanguage(english: true) { changed = $0 }
        expect(changed == false && host.texts[0] == "Rispondimi in italiano, con calma.", "an edited line stays: \(host.texts)")

        // No saved id (an older install): the presentation's exact sentence, in either language, is still found.
        let older = OnboardingStore(defaults: fresh("language-switch-older"))
        let other = FakeMemoryHost()
        other.entries = [["id": "x1", "text": "Answer me in Italian.", "source": "page", "added_at": 1.0]]
        OnboardingMemory(store: older, send: other.send).followLanguage(english: true) { changed = $0 }
        expect(changed == true && other.texts == ["Answer me in English."] && older.memoryIDs["language"] == "x1", "found by its text: \(other.texts)")

        // No such line, or no host: nothing is added.
        let none = FakeMemoryHost()
        OnboardingMemory(store: OnboardingStore(defaults: fresh("language-switch-none")), send: none.send).followLanguage(english: true) { changed = $0 }
        expect(changed == false && none.entries.isEmpty, "no line, nothing added")
    }

    static func redoEditsTheSameEntries() {
        let defaults = fresh("redo")
        let host = FakeMemoryHost()
        let first = make(defaults, host: host, log: LookLog(), voice: false)
        first.nameField.stringValue = "TestUser"
        go(first, .about)
        first.aboutField.stringValue = "Faccio app."
        while !first.flow.atSummary { first.continuePressed(nil) }
        first.continuePressed(nil)
        let ids = host.entries.compactMap { $0["id"] as? String }
        expect(ids.count == 3, "name, language and about: \(host.texts)")
        // The person deletes the language entry from Memoria meanwhile.
        host.entries.removeAll { $0["text"] as? String == "Rispondimi in italiano." }

        // Rifai: the same answers come back, ready to change.
        let again = make(defaults, host: host, log: LookLog(), voice: false)
        expect(again.flow.answers.name == "TestUser" && again.flow.answers.about == "Faccio app.", "Rifai starts from the saved answers")
        expect(again.nameField.stringValue == "TestUser", "the name field shows it")
        again.nameField.stringValue = "Beppe"
        go(again, .about)
        again.aboutField.stringValue = ""
        while !again.flow.atSummary { again.continuePressed(nil) }
        again.continuePressed(nil)
        expect(host.texts.contains("Mi chiamo Beppe.") && !host.texts.contains("Mi chiamo TestUser."), "the name entry is edited: \(host.texts)")
        expect(host.entries.first { $0["text"] as? String == "Mi chiamo Beppe." }?["id"] as? String == ids[0], "same entry, same id")
        expect(host.texts.contains("Rispondimi in italiano."), "an entry deleted meanwhile is written again")
        expect(!host.texts.contains { $0.hasPrefix("Di me") }, "an answer emptied removes its entry")
        expect(host.entries.count == 2, "no duplicates: \(host.texts)")
    }

    /// final26 (E-043): «No» arrived already chosen on the voice step, from a read-aloud setting
    /// saved before. The first presentation chooses nothing until the person does (as the apps' Sì
    /// and No, G-129); nothing chosen saves nothing; Rifai shows the saved choice.
    /// The chat's account is named from macOS at the first start (no question there); the name
    /// written here renames it at Salva. Salta renames nothing.
    static func theNameReachesTheChatAccount() {
        let view = make(fresh("account-name"), host: FakeMemoryHost(), log: LookLog(), voice: false)
        var names: [String] = []
        view.onName = { names.append($0) }
        view.nameField.stringValue = "  Ada Rossi "
        go(view, .summary)
        view.continuePressed(nil)
        expect(names == ["Ada Rossi"], "Salva renames the chat account: \(names)")
        let skipped = make(fresh("account-skip"), host: FakeMemoryHost(), log: LookLog(), voice: false)
        var none: [String] = []
        skipped.onName = { none.append($0) }
        skipped.nameField.stringValue = "Altro"
        skipped.skipPressed(nil)
        expect(none.isEmpty, "Salta renames nothing")
    }

    static func voiceWaitsForAnAnswer() {
        for saved in [nil, false, true] as [Bool?] {
            let defaults = fresh("voice-first-\(String(describing: saved))")
            if let saved { defaults.set(saved, forKey: OnboardingStore.readAloudKey) }
            let view = make(defaults, host: FakeMemoryHost(), log: LookLog(), voice: true)
            view.nameField.stringValue = "G"
            go(view, .voice)
            expect(view.flow.step == .voice && view.voiceChoice.selectedSegment == -1 && view.flow.answers.voice == nil,
                   "first presentation, saved \(String(describing: saved)): nothing chosen (\(view.voiceChoice.selectedSegment))")
            go(view, .summary)
            view.continuePressed(nil)
            expect(defaults.object(forKey: OnboardingStore.readAloudKey) as? Bool == saved, "no answer, the setting stays as it was")
        }
        let defaults = fresh("voice-again")
        defaults.set(true, forKey: OnboardingStore.readAloudKey)
        OnboardingStore(defaults: defaults).markSeen()
        let again = make(defaults, host: FakeMemoryHost(), log: LookLog(), voice: true)
        again.nameField.stringValue = "G"
        go(again, .voice)
        expect(again.voiceChoice.selectedSegment == 0, "Rifai shows the saved choice")
    }

    static func voiceStepOnlyWithThePackage() {
        expect(!OnboardingStep.shown(voice: false).contains(.voice) && OnboardingStep.shown(voice: true).contains(.voice), "voice only with the package")
        let defaults = fresh("novoice")
        let view = make(defaults, host: FakeMemoryHost(), log: LookLog(), voice: false)
        view.nameField.stringValue = "G"
        var seen: [OnboardingStep] = [view.flow.step]
        while !view.flow.atSummary { view.continuePressed(nil); seen.append(view.flow.step) }
        expect(seen == [.name, .accent, .theme, .layout, .apps, .language, .about, .folder, .summary], "the steps without voice: \(seen)")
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
        expect(view.flow.progress == (9, 9), "nine questions with voice")
    }

    /// final27 live: after «Modifica Voce», Indietro stayed on «9 di 9». During an edit Indietro
    /// is shown and goes back to the summary with the earlier answer; Continua keeps the new one.
    static func backDuringAnEditReturnsToTheSummary() {
        let log = LookLog()
        let view = make(fresh("edit-back"), host: FakeMemoryHost(), log: log, voice: true)
        view.nameField.stringValue = "G"
        go(view, .voice)
        view.voiceChoice.selectedSegment = 0
        view.voiceChanged(nil)
        while !view.flow.atSummary { view.continuePressed(nil) }
        for step in [OnboardingStep.voice, .name, .accent, .theme, .layout, .about] {
            view.editPressed(view.editButtons[step]!)
            expect(view.flow.step == step && !view.back.isHidden && view.back.isEnabled, "Indietro shows while editing \(step)")
            switch step {
            case .voice: view.voiceChoice.selectedSegment = 1; view.voiceChanged(nil)
            case .name: view.nameField.stringValue = "Altro"
            case .accent: view.dotPressed(view.dots[1])
            case .theme: view.themeChoice.selectedSegment = 1; view.themeChanged(nil)
            case .layout: view.pickLayout(.focus)
            default: view.aboutField.stringValue = "Cambiato"
            }
            view.backPressed(nil)
            expect(view.flow.atSummary && view.header.stringValue == "Riepilogo", "Indietro during an edit of \(step) goes back to the summary: \(view.header.stringValue)")
        }
        let answers = view.flow.answers
        expect(answers.voice == true && answers.name == "G" && answers.accent == "earendel" && answers.theme == .dark
               && answers.layout == .simple && answers.about == "", "Indietro keeps the earlier answers: \(answers)")
        expect(log.previews.last.map { $0.0 == "earendel" && $0.1 == .dark } == true, "the colour and theme shown go back too")
        expect(LayoutPreset.current(view.store.defaults) == .simple, "the window goes back to the earlier layout")
        view.editPressed(view.editButtons[.voice]!)
        view.voiceChoice.selectedSegment = 1
        view.voiceChanged(nil)
        view.continuePressed(nil)
        expect(view.flow.atSummary && view.flow.answers.voice == false, "Continua keeps the change")
        // Indietro from the summary itself still walks back through the steps.
        view.backPressed(nil)
        expect(view.flow.step == .voice && view.header.stringValue == "Presentazione · 9 di 9", "Indietro from the summary")
        view.backPressed(nil)
        expect(view.flow.step == .folder && view.header.stringValue == "Presentazione · 8 di 9", "and once more: \(view.header.stringValue)")
    }

    /// Every step of la presentazione in English: Arc's questions, the controls, the summary, the
    /// replies and the last line; no Italian word left.
    static func inEnglish() {
        let italian = ["Ciao", "Scegli", "Chiaro", "Scuro", "Come il Mac", "Finestra", "Semplice", "Sviluppo", "Concentrato", "Sessioni",
                       "Lingua", "Cartella", "Voce", "Nessun", "Non indicat", "Non scelta", "Riepilogo", "Modifica", "Salta", "Indietro",
                       "Continua", "Presentazione", "scelto", "Sì", "Inglese", "lettura", "Tutte", "Suggeriti", "Collega", "Ecco",
                       " di ", " che ", " per ", "Piacere", "Rispondimi", "Mi chiamo", "Da collegare", "Collegato", "Spento"]
        func all(_ view: NSView) -> [NSView] { view.subviews + view.subviews.flatMap(all) }
        func shown(_ view: NSView) -> [String] {
            all(view).filter { !$0.isHiddenOrHasHiddenAncestor }.flatMap { v -> [String] in
                var texts: [String] = []
                if let field = v as? NSTextField { texts += [field.stringValue, field.placeholderString ?? ""] }
                if let button = v as? NSButton { texts.append(button.title) }
                if let segmented = v as? NSSegmentedControl { texts += (0..<segmented.segmentCount).compactMap { segmented.label(forSegment: $0) } }
                texts += [v.accessibilityLabel() ?? "", v.accessibilityHelp() ?? "", (v.accessibilityValue() as? String) ?? "", v.toolTip ?? ""]
                return texts
            }.filter { !$0.isEmpty }
        }
        func check(_ view: OnboardingView, _ at: String) {
            let wrong = shown(view).filter { text in italian.contains { text.contains($0) } }
            expect(wrong.isEmpty, "\(at): Italian left: \(Array(Set(wrong)).sorted())")
        }
        let defaults = fresh("english")
        let view = make(defaults, host: FakeMemoryHost(), log: LookLog(), voice: true)
        view.scanMac = { MacInventory(apps: ["Linear"], tools: ["git"]) }
        // The host's descriptions are the host's (English there too); only the app's own words are checked.
        let english = listing.map { row in row.merging(["description": "\(row["title"]!) for Arc"]) { $1 } }
        view.loadConnectors = { _, done in done(english.compactMap(ConnectorRow.init)) }
        expect(view.header.stringValue == "Introduction · 1 of 9" && view.primary.title == "Continue", "header and Continue: \(view.header.stringValue)")
        check(view, "name")
        expect(view.nameHint.stringValue == "Write your name to continue." && view.nameField.accessibilityLabel() == "Name"
               && view.callField.accessibilityLabel() == "Arc calls you", "the name step in English: \(view.nameHint.stringValue)")
        view.nameField.stringValue = "TestUser"
        view.callField.stringValue = "Beppe"
        view.continuePressed(nil)
        while !view.flow.atSummary {
            if view.flow.step == .apps { view.allowScanPressed(nil) }
            if view.flow.step == .voice { view.voiceChoice.selectedSegment = 0; view.voiceChanged(nil) }
            check(view, "\(view.flow.step)")
            view.continuePressed(nil)
        }
        check(view, "summary")
        expect(view.flow.answers.text(.voice, accents: accents) == "Yes, reading aloud and dictation", "voice in the summary")
        view.continuePressed(nil)
        check(view, "done")
        expect(view.flow.answers.memory.map(\.text).allSatisfy { line in !italian.contains { line.contains($0) } }, "memory lines in English: \(view.flow.answers.memory.map(\.text))")
        let fresh = OnboardingAnswers()
        expect(fresh.text(.folder, accents: accents) == "Not given" && fresh.text(.apps, accents: accents) == "None for now", "empty answers in English")
        expect(LayoutPreset.allCases.map(\.title) == ["Simple", "Develop", "Focus"], "layout names: \(LayoutPreset.allCases.map(\.title))")
    }

    /// PNGs of the steps in both appearances, for a person to look at.
    static func render(to folder: URL) {
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        for (name, appearance) in [("light", NSAppearance.Name.aqua), ("dark", .darkAqua)] {
            let view = make(fresh("render-\(name)"), host: FakeMemoryHost(), log: LookLog(), voice: true)
            // EARENDEL_ONBOARDING_RENDER_WIDTH: a narrower chat (Sviluppo's columns in a small window).
            // In a holder, as in the window: a view without a superview keeps its first layout's width.
            let holder = NSView(frame: view.frame)
            if let width = ProcessInfo.processInfo.environment["EARENDEL_ONBOARDING_RENDER_WIDTH"].flatMap(Double.init) { holder.frame.size.width = width }
            view.translatesAutoresizingMaskIntoConstraints = false
            holder.addSubview(view)
            NSLayoutConstraint.activate([view.leadingAnchor.constraint(equalTo: holder.leadingAnchor), view.trailingAnchor.constraint(equalTo: holder.trailingAnchor),
                                         view.topAnchor.constraint(equalTo: holder.topAnchor), view.bottomAnchor.constraint(equalTo: holder.bottomAnchor),
                                         view.widthAnchor.constraint(equalToConstant: holder.frame.width), view.heightAnchor.constraint(equalToConstant: holder.frame.height)])
            holder.layoutSubtreeIfNeeded()
            view.appearance = NSAppearance(named: appearance)
            view.scanMac = { MacInventory(apps: ["Linear", "Notion"], tools: ["git"]) }
            view.loadConnectors = { _, done in done(listing.compactMap(ConnectorRow.init)) }
            func shot(_ step: String) {
                view.layoutSubtreeIfNeeded()
                guard let bitmap = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return }
                view.cacheDisplay(in: view.bounds, to: bitmap)
                try? bitmap.representation(using: .png, properties: [:])?.write(to: folder.appendingPathComponent("\(L10n.language)-\(name)-\(step).png"))
            }
            shot("1-name")
            view.nameField.stringValue = "TestUser"
            view.callField.stringValue = "Beppe"
            view.continuePressed(nil)
            view.dotPressed(view.dots[1])
            shot("2-accent")
            view.continuePressed(nil)
            view.continuePressed(nil)
            shot("4-layout")
            view.continuePressed(nil)
            view.allowScanPressed(nil)
            shot("5-apps")
            go(view, .about)
            view.aboutField.stringValue = "Sviluppo app per il Mac e voglio aiuto con i test."
            shot("7-about")
            while !view.flow.atSummary { view.continuePressed(nil) }
            shot("8-summary")
            view.editPressed(view.editButtons[.voice]!)
            shot("8b-edit-voice")
            view.backPressed(nil)
            view.continuePressed(nil)
            shot("9-done")
        }
    }

    static func layoutsApplyTheirZonesAndStay() {
        let zones: [LayoutPreset: (ViewMode, Bool, Bool)] = [.simple: (.simple, true, false), .develop: (.advanced, true, true), .focus: (.simple, false, false)]
        for preset in LayoutPreset.allCases {
            let defaults = fresh("layout-\(preset.rawValue)")
            preset.save(defaults)
            let prefs = WorkspacePrefs(defaults: defaults)
            let shown = (prefs.mode, !defaults.bool(forKey: "EarendelSessionsHidden"), prefs.rightColumnOpen)
            expect(shown == zones[preset]!, "\(preset): mode, sessions, panel \(shown)")
            // A restart: a new reader of the same saved state.
            let again = UserDefaults(suiteName: "earendel.onboarding.check.layout-\(preset.rawValue)")!
            expect(LayoutPreset.current(again) == preset, "\(preset) stays after a restart")
        }
        let custom = fresh("layout-custom")
        LayoutPreset.develop.save(custom)
        custom.set(true, forKey: "EarendelSessionsHidden")
        expect(LayoutPreset.current(custom) == nil, "a layout changed by hand is none of the three")
        expect(LayoutPreset.current(fresh("layout-default")) == .simple, "the window's defaults are Semplice")
    }

    /// final25 live: a click at step 5 went through to the chat's suggestion, which wrote a file.
    final class FakeChat: NSView {
        var clicks = 0, keys = 0
        override var acceptsFirstResponder: Bool { true }
        override func mouseDown(with event: NSEvent) { clicks += 1 }
        override func keyDown(with event: NSEvent) { keys += 1 }
    }

    static func nothingReachesTheChatUnderneath() {
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1000, height: 700), styleMask: [.titled], backing: .buffered, defer: false)
        let root = NSView(frame: NSRect(x: 0, y: 0, width: 1000, height: 700))
        window.contentView = root
        let chat = FakeChat(frame: NSRect(x: 200, y: 0, width: 800, height: 700))
        let suggestion = FakeChat(frame: NSRect(x: 300, y: 40, width: 300, height: 60))
        chat.addSubview(suggestion)
        root.addSubview(chat)
        let view = make(fresh("guard"), host: FakeMemoryHost(), log: LookLog(), voice: false)
        view.cover(chat, in: root)
        root.layoutSubtreeIfNeeded()
        window.makeFirstResponder(chat)
        expect(chat.isHidden, "the chat under the presentation takes no event at all")
        var through: [NSPoint] = []
        for x in stride(from: 205.0, to: 1000, by: 25) {
            for y in stride(from: 5.0, to: 700, by: 25) {
                if let hit = root.hitTest(NSPoint(x: x, y: y)), hit === chat || hit.isDescendant(of: chat) { through.append(NSPoint(x: x, y: y)) }
            }
        }
        expect(through.isEmpty, "no point of the presentation reaches the chat: \(through.prefix(3))")
        let key = NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: [], timestamp: 0, windowNumber: window.windowNumber,
                                   context: nil, characters: "a", charactersIgnoringModifiers: "a", isARepeat: false, keyCode: 0)!
        expect(view.swallows(key, chat: chat), "a key meant for the chat is swallowed")
        expect(window.firstResponder === view.nameField.currentEditor() || window.firstResponder === view || window.firstResponder === view.nameField,
               "the presentation takes the keyboard: \(String(describing: window.firstResponder))")
        let click = NSEvent.mouseEvent(with: .leftMouseDown, location: NSPoint(x: 400, y: 70), modifierFlags: [], timestamp: 0,
                                       windowNumber: window.windowNumber, context: nil, eventNumber: 0, clickCount: 1, pressure: 1)!
        view.isHidden = true
        expect(view.swallows(click, chat: chat), "even a click that would land on the chat is swallowed")
        view.isHidden = false
        // final26 (E-038): the Connettori page opened from a tile lies over the presentation, on the
        // chat's area; its «Torna alla conversazione» took no click.
        let page = FakeChat(frame: chat.frame)
        root.addSubview(page, positioned: .above, relativeTo: view)
        expect(!view.swallows(click, chat: chat), "a click on a page over the presentation reaches it")
        page.removeFromSuperview()
        view.uncover(chat)
        expect(!chat.isHidden && view.superview == nil, "closing gives the chat back")
    }

    /// final25 live: colour, theme and layout showed only after Salva.
    static func choicesShowWhileChosen() {
        let defaults = fresh("live")
        let look = OnboardingLook.app(defaults)
        var shown: AppearanceSettings?
        let observer = NotificationCenter.default.addObserver(forName: AppearanceSettings.changed, object: nil, queue: nil) { note in
            shown = note.userInfo?["settings"] as? AppearanceSettings
        }
        look.preview("sage", .light)
        NotificationCenter.default.removeObserver(observer)
        expect(shown?.accent == .sage && shown?.theme == .light, "the work window is told the previewed look, not the saved one: \(String(describing: shown))")
        expect(defaults.object(forKey: AppearanceSettings.accentKey) == nil, "and nothing is saved")
        look.restore()

        let before = domain(defaults, "live")
        let view = make(defaults, host: FakeMemoryHost(), log: LookLog(), voice: false)
        var laidOut = 0
        view.onLayout = { laidOut += 1 }
        view.nameField.stringValue = "G"
        go(view, .layout)
        view.layoutPicker.pick(view.layoutPicker.tiles[1])
        expect(LayoutPreset.current(defaults) == .develop && laidOut == 1, "a layout shows as soon as it is picked")
        view.layoutPicker.pick(view.layoutPicker.tiles[2])
        expect(LayoutPreset.current(defaults) == .focus && laidOut == 2, "and again for the next one")
        view.skipPressed(nil)
        var after = domain(defaults, "live")
        after.removeValue(forKey: OnboardingStore.seenKey)
        expect(NSDictionary(dictionary: after).isEqual(to: before), "Salta puts the window back as it was: \(after)")
        expect(laidOut == 3, "and lays it out again")
    }

    /// final25 live: after Indietro or Modifica the apps step lost Sì and No.
    static func appsAnswerStaysAfterBackAndEdit() {
        let view = make(fresh("apps-back"), host: FakeMemoryHost(), log: LookLog(), voice: false)
        view.scanMac = { MacInventory(apps: ["Linear"], tools: []) }
        view.loadConnectors = { _, done in done(listing.compactMap(ConnectorRow.init)) }
        view.nameField.stringValue = "G"
        go(view, .apps)
        view.allowScanPressed(nil)
        func visible(_ control: NSView) -> Bool { control.isDescendant(of: view) && !control.isHiddenOrHasHiddenAncestor }
        expect(visible(view.allowScan) && visible(view.denyScan), "Sì and No stay after the answer")
        view.continuePressed(nil)
        view.backPressed(nil)
        expect(view.flow.step == .apps && visible(view.allowScan) && visible(view.denyScan), "and after Indietro")
        expect(view.allowScan.identifier?.rawValue == "role-primary" && view.denyScan.identifier?.rawValue != "role-primary", "the answer given is the marked one")
        expect(visible(view.appsGrid) && view.appsGrid.shownIDs.suggested == ["linear"], "the grid and its suggestions stay")
        while !view.flow.atSummary { view.continuePressed(nil) }
        view.editPressed(view.editButtons[.apps]!)
        expect(view.flow.step == .apps && visible(view.allowScan) && visible(view.denyScan) && visible(view.appsGrid), "and after Modifica")
        view.denyScanPressed(nil)
        expect(view.denyScan.identifier?.rawValue == "role-primary" && view.appsGrid.shownIDs.suggested.isEmpty, "No can still be chosen later")
    }

    static func appsAskBeforeLooking() {
        let defaults = fresh("apps")
        let view = make(defaults, host: FakeMemoryHost(), log: LookLog(), voice: false)
        var scans = 0, opened: [String] = [], asked: [Bool] = []
        view.scanMac = { scans += 1; return MacInventory(apps: ["Linear", "Blender", "Notion Calendar", "Safari"], tools: ["git", "docker"]) }
        view.loadConnectors = { desktop, done in asked.append(desktop); done(listing.compactMap(ConnectorRow.init)) }
        view.openConnector = { opened.append($0) }
        view.nameField.stringValue = "G"
        go(view, .apps)
        expect(view.flow.step == .apps && view.flow.answers.scanAllowed == nil && !view.allowScan.isHidden, "the step asks first")
        view.continuePressed(nil)
        expect(view.flow.step == .language && scans == 0 && asked.isEmpty, "Continua without an answer: nothing is looked at, not even by the host")
        view.backPressed(nil)
        view.denyScanPressed(nil)
        expect(scans == 0 && view.appsGrid.shownIDs.suggested.isEmpty, "No: nothing looked at, no suggestions")
        expect(asked == [false], "No: the host's list without desktop apps: \(asked)")
        expect(view.appsGrid.shownIDs.all == ["github", "linear", "atlassian", "sentry", "notion"], "the grid is the host's connectors: \(view.appsGrid.shownIDs.all)")
        view.allowScanPressed(nil)
        expect(scans == 1 && asked == [false, true], "Sì: the Mac is looked at once, desktop apps included")
        expect(view.appsGrid.shownIDs.suggested == ["github", "linear", "notion"], "suggested from what was found: \(view.appsGrid.shownIDs.suggested)")
        view.appsGrid.search.stringValue = "jira"
        view.appsGrid.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification))
        expect(view.appsGrid.shownIDs.all == ["atlassian"], "the search narrows the grid")
        view.appsGrid.tiles.first?.press()
        expect(opened == ["atlassian"], "a tile opens that connector's flow")
        expect(view.flow.answers.connected == ["GitHub"], "the summary knows what is connected")
        let found = ConnectorSuggestions.suggested([("blender", "Blender"), ("unity", "Unity"), ("github", "GitHub")],
                                                   MacInventory(apps: ["Blender", "Unity Hub", "Docker"], tools: ["docker"]))
        expect(found == ["blender", "unity"], "a new connector is suggested by its own name, docker by none: \(found)")
        let none = make(fresh("apps-down"), host: FakeMemoryHost(), log: LookLog(), voice: false)
        none.nameField.stringValue = "G"
        go(none, .apps)
        none.denyScanPressed(nil)
        expect(none.appsGrid.tiles.isEmpty && none.appsGrid.shownIDs.all.isEmpty, "no host answer: no tiles invented")
        none.continuePressed(nil)
        expect(none.flow.step == .language, "Continua goes on anyway")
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

    /// final26 (E-029): a dot changed only the ring and the name; «Continua» kept the old accent until
    /// the theme changed. The button drawn after a dot is in the new accent's fill.
    static func continuaFollowsTheAccentDot() {
        let defaults = fresh("continua-accent")
        let store = OnboardingStore(defaults: defaults)
        let view = OnboardingView(look: OnboardingLook.app(defaults), store: store,
                                  memory: OnboardingMemory(store: store, send: FakeMemoryHost().send), voice: false)
        view.frame = NSRect(x: 0, y: 0, width: 900, height: 700)
        view.appearance = NSAppearance(named: .aqua)
        view.nameField.stringValue = "TestUser"
        view.continuePressed(nil)
        func fill() -> NSColor? {
            view.layoutSubtreeIfNeeded()
            let button = view.primary
            guard let bitmap = button.bitmapImageRepForCachingDisplay(in: button.bounds) else { return nil }
            button.cacheDisplay(in: button.bounds, to: bitmap)
            return bitmap.colorAt(x: 10, y: Int(bitmap.pixelsHigh / 2))?.usingColorSpace(.sRGB)
        }
        func near(_ a: NSColor?, _ b: NSColor) -> Bool {
            guard let a, let b = b.usingColorSpace(.sRGB) else { return false }
            return abs(a.redComponent - b.redComponent) < 0.04 && abs(a.greenComponent - b.greenComponent) < 0.04 && abs(a.blueComponent - b.blueComponent) < 0.04
        }
        for id in ["plum", "sage"] {
            guard let dot = view.dots.first(where: { $0.accent.id == id }) else { expect(false, "no \(id) dot"); continue }
            view.dotPressed(dot)
            let expected = EarendelPalette.rgb(EarendelLook.resolved(dark: false).fill)
            let seen = fill()
            expect(EarendelLook.accent.rawValue == id && near(seen, expected), "after \(id), Continua is drawn in its fill: \(String(describing: seen)) vs \(expected)")
        }
        applyEverywhere(AppearanceSettings(), syncReasoning: false)
    }

    /// final26 (E-036): typing «git» in «Cerca un servizio» left only the last key, and a key typed
    /// in Nome right after the presentation opened was lost. Keys typed through the field editor, with a
    /// redraw in between, all stay, and the search keeps the keyboard.
    static func typingKeepsEveryKey() {
        let view = make(fresh("typing"), host: FakeMemoryHost(), log: LookLog(), voice: false)
        view.scanMac = { MacInventory(apps: [], tools: []) }
        view.loadConnectors = { _, done in done(listing.compactMap(ConnectorRow.init)) }
        let window = NSWindow(contentRect: view.frame, styleMask: [.titled], backing: .buffered, defer: false)
        window.contentView = view
        func type(_ text: String, into field: NSTextField) {
            for key in text {
                guard let editor = window.firstResponder as? NSTextView, editor.delegate === field else {
                    expect(false, "\(field.placeholderString ?? "a field") lost the keyboard before «\(key)»"); return
                }
                editor.insertText(String(key), replacementRange: editor.selectedRange())
            }
        }
        window.makeFirstResponder(view.nameField)
        type("z", into: view.nameField)
        view.render()
        type("z", into: view.nameField)
        expect(view.nameField.stringValue == "zz", "a redraw keeps the name typed so far: «\(view.nameField.stringValue)»")
        go(view, .apps)
        view.denyScanPressed(nil)
        window.makeFirstResponder(view.appsGrid.search)
        type("git", into: view.appsGrid.search)
        expect(view.appsGrid.search.stringValue == "git", "the search keeps every key: «\(view.appsGrid.search.stringValue)»")
        expect(view.appsGrid.shownIDs.all == ["github"], "and narrows the grid: \(view.appsGrid.shownIDs.all)")
    }

    /// The founder: no macOS control beside the app's own. Every step, the summary and the end are
    /// walked; a native button, switch, menu, segmented choice, field or bordered scroll fails, as in
    /// SettingsCheck. «Salta» and «Indietro» stand as tall as «Continua».
    static func noNativeControlAtAnyStep() {
        let view = make(fresh("native"), host: FakeMemoryHost(), log: LookLog(), voice: true)
        view.scanMac = { MacInventory(apps: ["Linear"], tools: ["git"]) }
        view.loadConnectors = { _, done in done(listing.compactMap(ConnectorRow.init)) }
        func views(_ view: NSView) -> [NSView] { [view] + view.subviews.flatMap(views) }
        func audit(_ moment: String) {
            view.layoutSubtreeIfNeeded()
            for each in views(view) where !each.isHiddenOrHasHiddenAncestor {
                let native = (each is NSSwitch) || (each is NSPopUpButton && !(each is SettingsPopUp))
                    || (each is NSSegmentedControl && !(each is SettingsPills))
                    || ((each as? NSButton).map { !($0 is SettingsButton) && !($0 is SettingsPopUp) && !($0 is SettingsLabeledSwitch) && ($0.isBordered || $0.bezelStyle == .rounded) } ?? false)
                    || (each is NSTextField && (each as! NSTextField).isEditable && !(each is SettingsField))
                    || ((each as? NSScrollView).map { $0.borderType != .noBorder } ?? false)
                expect(!native, "\(moment): a native control: \(type(of: each)) \((each as? NSButton)?.title ?? (each as? NSTextField)?.placeholderString ?? "")")
            }
        }
        audit("name")
        view.nameField.stringValue = "TestUser"
        var seen = Set<String>()
        while !view.flow.atSummary {
            let step = "\(view.flow.step)"
            if seen.insert(step).inserted {
                if view.flow.step == .apps { view.denyScanPressed(nil) }
                audit(step)
            }
            view.continuePressed(nil)
        }
        audit("summary")
        expect(view.skip.frame.height == view.primary.frame.height && view.back.frame.height == view.primary.frame.height,
               "Salta and Indietro as tall as Continua: \(view.skip.frame.height), \(view.back.frame.height), \(view.primary.frame.height)")
        view.continuePressed(nil)
        audit("end")
    }

    /// final26 (G-130): in a 1100 pt window with Sviluppo's columns the chat is 560 pt wide; a step
    /// that asked for more pushed the sidebar out of the window and squeezed the terminal. Every step
    /// fits the narrowest chat the window allows (PaneWidths.chatMin), and a short one.
    static func fitsTheNarrowestChat() {
        let view = make(fresh("narrow"), host: FakeMemoryHost(), log: LookLog(), voice: true)
        view.scanMac = { MacInventory(apps: ["Linear"], tools: ["git"]) }
        view.loadConnectors = { _, done in done(listing.compactMap(ConnectorRow.init)) }
        // Asked for the narrowest chat just below «required»: only a required need can refuse it.
        let holder = NSView(frame: NSRect(x: 0, y: 0, width: 2000, height: 2000))
        view.translatesAutoresizingMaskIntoConstraints = false
        holder.addSubview(view)
        let narrow = [view.widthAnchor.constraint(equalToConstant: PaneWidths.chatMin), view.heightAnchor.constraint(equalToConstant: 320)]
        narrow.forEach { $0.priority = NSLayoutConstraint.Priority(999) }
        NSLayoutConstraint.activate(narrow + [view.leadingAnchor.constraint(equalTo: holder.leadingAnchor), view.topAnchor.constraint(equalTo: holder.topAnchor)])
        func measure(_ moment: String) {
            holder.layoutSubtreeIfNeeded()
            let size = view.frame.size
            expect(size.width <= PaneWidths.chatMin && size.height <= 320, "\(moment) needs \(size), more than the narrowest chat")
        }
        view.nameField.stringValue = "TestUser"
        var seen = Set<String>()
        while !view.flow.atSummary {
            if seen.insert("\(view.flow.step)").inserted {
                if view.flow.step == .apps { view.allowScanPressed(nil) }
                measure("\(view.flow.step)")
            }
            view.continuePressed(nil)
        }
        measure("summary")
        view.continuePressed(nil)
        measure("end")
        // Where there is room the rows stay three across, as before.
        let wide = make(fresh("wide"), host: FakeMemoryHost(), log: LookLog(), voice: false)
        wide.scanMac = { MacInventory(apps: ["Linear"], tools: ["git"]) }
        wide.loadConnectors = { _, done in done(listing.compactMap(ConnectorRow.init)) }
        wide.nameField.stringValue = "G"
        func across(_ view: NSView) -> [Int] {
            func all(_ v: NSView) -> [NSView] { [v] + v.subviews.flatMap(all) }
            return all(view).compactMap { ($0 as? WrappingTiles)?.perRow }
        }
        go(wide, .layout)
        wide.layoutSubtreeIfNeeded()
        expect(across(wide) == [3], "a wide chat keeps the three layouts in a row: \(across(wide))")
        go(wide, .apps)
        wide.denyScanPressed(nil)
        wide.layoutSubtreeIfNeeded()
        expect(across(wide) == [3], "and three services in a row: \(across(wide))")
    }

    static func greetingWithoutAModel() {
        var answers = OnboardingAnswers()
        answers.name = "TestUser"
        expect(OnboardingGreeting.fixed(answers) == "Piacere, TestUser. Quando vuoi, sono qui.", "fixed Italian line")
        answers.language = "en-US"
        expect(OnboardingGreeting.fixed(answers).hasPrefix("Nice to meet you, TestUser"), "fixed English line")
        expect(OnboardingGreeting.clean("<think>x</think>\n\"Ciao TestUser, benvenuto!\"\nAltro") == "Ciao TestUser, benvenuto!", "one clean line")
        expect(OnboardingGreeting.clean(String(repeating: "a", count: 200)) == nil && OnboardingGreeting.clean("  ") == nil, "a long or empty reply keeps the fixed line")
        expect(!OnboardingGreeting.prompt(answers).contains("Sviluppo"), "the model gets only name and language")
        let view = make(fresh("greet"), host: FakeMemoryHost(), log: LookLog(), voice: false, greeting: "Ciao TestUser, eccomi.")
        view.nameField.stringValue = "TestUser"
        while !view.flow.atSummary { view.continuePressed(nil) }
        view.continuePressed(nil)
        expect(view.greeting == "Ciao TestUser, eccomi.", "the model's line replaces the fixed one when it comes")
        let long = OnboardingAnswers(name: String(repeating: "x", count: 400), about: String(repeating: "y", count: 400))
        expect(long.memory.allSatisfy { $0.text.count <= 300 }, "every memory entry fits the host's 300 characters")
    }
}
