import Foundation

/// La presentazione: the first meeting with Arc, after the installation and again from
/// Impostazioni › Generale › Rifai la presentazione. The steps and the questions are fixed and
/// written here; the model only says one short line at the end, and a fixed line stands in when no
/// model is ready. OnboardingView.swift draws it as a conversation over the chat; this file is the
/// pure part: the steps, the answers, what is saved where, and the memory entries.
/// Design: docs/onboarding.md. Checked by OnboardingCheck.swift (tests/test_onboarding.py).

enum OnboardingStep: String, CaseIterable {
    case name, accent, theme, layout, apps, language, about, folder, voice, summary

    /// Arc's question, as it appears in the conversation.
    var question: String {
        switch self {
        case .name: return L("Ciao, sono Arc. Lavoro su questo Mac, anche senza internet. Come ti chiami, e come vuoi che ti chiami?")
        case .accent: return L("Scegli un colore: lo uso per pulsanti, link e selezione. Lo vedi subito.")
        case .theme: return L("Chiaro, scuro, o come il Mac?")
        case .layout: return L("Come vuoi la finestra? Puoi cambiarla quando vuoi dalla barra in alto.")
        case .apps: return L("Vuoi collegare le app che usi? Posso dare un’occhiata alle app e agli strumenti installati su questo Mac per suggerirti cosa collegare. Leggo solo i nomi, e niente esce dal Mac.")
        case .language: return L("In che lingua ti rispondo?")
        case .about: return L("Di cosa ti occupi, e cosa vuoi fare con Earendel? Una o due righe bastano.")
        case .folder: return L("Dove tieni i tuoi progetti? Parto da lì quando ne apri uno.")
        case .voice: return L("Vuoi la voce? Leggo le risposte ad alta voce e puoi dettarmi i messaggi. Tutto sul Mac.")
        case .summary: return L("Ecco cosa ho capito. Puoi cambiare ogni riga prima di salvare.")
        }
    }

    /// The summary's label for the step's answer.
    var label: String {
        switch self {
        case .name: return L("Nome")
        case .accent: return L("Colore")
        case .theme: return L("Tema")
        case .layout: return L("Finestra")
        case .apps: return L("App collegate")
        case .language: return L("Lingua")
        case .about: return L("Di cosa ti occupi")
        case .folder: return L("Cartella dei progetti")
        case .voice: return L("Voce")
        case .summary: return L("Riepilogo")
        }
    }

    /// The steps shown: voice only when the voice package is in the app.
    static func shown(voice: Bool) -> [OnboardingStep] {
        allCases.filter { $0 != .voice || voice }
    }
}

enum OnboardingTheme: String, CaseIterable {
    case system, light, dark

    var title: String {
        switch self {
        case .system: return L("Come il Mac")
        case .light: return L("Chiaro")
        case .dark: return L("Scuro")
        }
    }
}

/// One accent of Impostazioni › Aspetto as the dots show it (OnboardingAppearance.swift maps it).
struct OnboardingAccent: Equatable {
    var id: String
    var title: String
    var light: Int
    var dark: Int
}

/// What the person chose. `nil` folder and voice: not chosen.
struct OnboardingAnswers: Equatable {
    var name = ""
    var callName = ""
    var accent = ""
    var theme: OnboardingTheme = .dark
    var language = "it-IT"
    var about = ""
    var folder: String?
    var voice: Bool?
    var layout: LayoutPreset = .simple
    /// «Collega le tue app»: nil until asked, then the person's answer. Never saved.
    var scanAllowed: Bool?
    /// The connected services' titles, as the host last said (for the summary only).
    var connected: [String] = []

    static let limit = 200

    var trimmedName: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }
    var trimmedCallName: String { callName.trimmingCharacters(in: .whitespacesAndNewlines) }
    var trimmedAbout: String { oneLine(about, limit: Self.limit) }

    /// The name Arc uses: the one asked for, else the name.
    var addressed: String { trimmedCallName.isEmpty ? trimmedName : trimmedCallName }

    /// The summary's text for a step.
    func text(_ step: OnboardingStep, accents: [OnboardingAccent]) -> String {
        switch step {
        case .name:
            if trimmedName.isEmpty { return L("Non indicato") }
            return trimmedCallName.isEmpty || trimmedCallName == trimmedName ? trimmedName : L("\(trimmedName), per Arc \(trimmedCallName)")
        case .accent: return accents.first { $0.id == accent }?.title ?? accent
        case .theme: return theme.title
        case .layout: return layout.title
        case .apps: return connected.isEmpty ? L("Nessuna per ora") : connected.joined(separator: ", ")
        case .language: return language == "en-US" ? L("Inglese") : "Italiano"  // i18n: keep, as the choice shows it
        case .about: return trimmedAbout.isEmpty ? L("Non indicato") : trimmedAbout
        case .folder: return folder.map(displayPath) ?? L("Non indicata")
        case .voice: return voice == nil ? L("Non scelta") : voice == true ? L("Sì, lettura e dettatura") : L("No")
        case .summary: return ""
        }
    }

    /// What goes in the personal memory, confirmed: the person wrote it on purpose. One entry per
    /// subject, first person like the entries written in chat; an empty answer has no entry.
    var memory: [(key: String, text: String)] {
        var lines: [(key: String, text: String)] = []
        if !trimmedName.isEmpty {
            let call = trimmedCallName.isEmpty || trimmedCallName == trimmedName ? "" : L(" Chiamami \(oneLine(trimmedCallName, limit: 60)).")
            lines.append(("name", L("Mi chiamo \(oneLine(trimmedName, limit: 80)).\(call)")))
        }
        lines.append(("language", language == "en-US" ? L("Rispondimi in inglese.") : L("Rispondimi in italiano.")))
        if !trimmedAbout.isEmpty { lines.append(("about", L("Di me e di Earendel: \(trimmedAbout)"))) }
        if let folder { lines.append(("folder", L("I miei progetti sono in \(oneLine(displayPath(folder), limit: 200))."))) }
        return lines
    }
}

/// `~/Code` for a folder in the home folder.
func displayPath(_ path: String) -> String {
    let home = FileManager.default.homeDirectoryForCurrentUser.path
    return path == home ? "~" : path.hasPrefix(home + "/") ? "~" + path.dropFirst(home.count) : path
}

/// The walk through the steps. Continua moves on; Modifica on the summary goes back to one step
/// and Continua then returns to the summary.
struct OnboardingFlow {
    let steps: [OnboardingStep]
    private(set) var index = 0
    private(set) var editing = false
    var answers: OnboardingAnswers
    /// The answers when Modifica opened a step: Indietro puts them back.
    private var beforeEdit: OnboardingAnswers?

    init(voice: Bool, answers: OnboardingAnswers) {
        steps = OnboardingStep.shown(voice: voice)
        self.answers = answers
    }

    var step: OnboardingStep { steps[index] }
    var atSummary: Bool { step == .summary }
    /// The steps already answered, in order (the conversation above the current one).
    var answered: [OnboardingStep] { editing ? [] : Array(steps[..<index]) }
    /// "2 di 7": the question steps only.
    var progress: (Int, Int) { (min(index + 1, steps.count - 1), steps.count - 1) }

    /// Whether Continua may move on. Only the name needs something; the rest has a default or may
    /// stay empty.
    var canContinue: Bool { step != .name || !answers.trimmedName.isEmpty }

    mutating func next() {
        guard canContinue else { return }
        if editing { editing = false; beforeEdit = nil; index = steps.count - 1; return }
        index = min(index + 1, steps.count - 1)
    }

    /// Indietro: the step before; during a Modifica, the summary with the answer as it was (final27
    /// live: it stayed on «9 di 9»).
    mutating func back() {
        if editing {
            if let beforeEdit { answers = beforeEdit }
            editing = false; beforeEdit = nil; index = steps.count - 1
            return
        }
        guard index > 0 else { return }
        index -= 1
    }

    mutating func edit(_ step: OnboardingStep) {
        guard atSummary, step != .summary, let found = steps.firstIndex(of: step) else { return }
        index = found
        editing = true
        beforeEdit = answers
    }
}

/// Where the answers are saved. The keys of other sections are theirs: the name is AvatarPrefs'
/// (Generale), the language SettingsWindowController.localeKey (Generale), accent and theme
/// AppearanceSettings' (Aspetto, through OnboardingLook). Only the keys below are new.
struct OnboardingStore {
    /// Set once the presentation was finished or skipped: it is not shown again by itself.
    static let seenKey = "EarendelOnboardingSeen"
    /// The answers that have no other home, for the summary of a later Rifai.
    static let callNameKey = "EarendelCallName"
    static let aboutKey = "EarendelAbout"
    /// The person's own projects folder: where Progetti locali opens its folder picker.
    static let projectsFolderKey = "EarendelProjectsFolder"
    /// Voice: Open WebUI reads the answers aloud (its `responseAutoPlayback`) and Quick Entry shows
    /// its microphone. Unset means on, as before the presentation existed.
    static let readAloudKey = "EarendelVoiceReadAloud"
    static let dictationKey = "EarendelVoiceDictation"
    /// The ids of the memory entries the presentation wrote, so Rifai edits them instead of adding.
    static let memoryKey = "EarendelOnboardingMemory"
    static let localeKey = "chatLocale"
    static let nameKey = "EarendelPersonName"

    var defaults: UserDefaults = .standard
    /// «Done» kept with the person's data as well (`<support>/onboarding-seen`): the presentation
    /// comes once per person, not again when the app's macOS preferences are gone but the data is
    /// not (2026-11-26/28, a new build showed the nine steps again on existing data). Nil in checks
    /// that only look at their own defaults.
    var marker: URL? = nil

    /// The app's own store: the standard defaults and the marker in the support folder (the same
    /// folder as L10n's `language` file, `EARENDEL_SUPPORT_DIR` in checks).
    static func app() -> OnboardingStore {
        OnboardingStore(marker: L10n.hostFile().deletingLastPathComponent().appendingPathComponent("onboarding-seen"))
    }

    var shouldShow: Bool {
        if defaults.bool(forKey: Self.seenKey) { return false }
        guard let marker else { return true }
        return !FileManager.default.fileExists(atPath: marker.path)
    }

    /// At the app's launch: true to show the presentation. When it was already done, the marker is
    /// written too, for Macs that did it before the marker existed (idempotent).
    func showAtLaunch() -> Bool {
        if shouldShow { return true }
        markSeen()
        return false
    }

    func markSeen() {
        defaults.set(true, forKey: Self.seenKey)
        guard let marker, !L10n.refused(marker) else { return }
        try? FileManager.default.createDirectory(at: marker.deletingLastPathComponent(), withIntermediateDirectories: true)
        try? Data("1\n".utf8).write(to: marker, options: .atomic)
    }

    /// The answers to start from: what is already saved, so Rifai shows the current choices.
    func current(accent: String, theme: OnboardingTheme) -> OnboardingAnswers {
        var answers = OnboardingAnswers()
        answers.name = defaults.string(forKey: Self.nameKey) ?? ""
        answers.callName = defaults.string(forKey: Self.callNameKey) ?? ""
        answers.accent = accent
        answers.theme = theme
        answers.language = L10n.resolve(L10n.choice(defaults)) == "en" ? "en-US" : "it-IT"
        answers.about = defaults.string(forKey: Self.aboutKey) ?? ""
        answers.layout = LayoutPreset.current(defaults) ?? .simple
        answers.folder = defaults.string(forKey: Self.projectsFolderKey)
        // The voice answer only from an earlier presentation (Rifai): the first one chooses nothing
        // until the person does, whatever the voice setting holds (final26, E-043).
        if !shouldShow, defaults.object(forKey: Self.readAloudKey) != nil { answers.voice = defaults.bool(forKey: Self.readAloudKey) }
        return answers
    }

    /// The settings part of Fine (accent and theme go through OnboardingLook). Voice is written only
    /// when its step was shown and its answer differs from `start` (what the presentation began
    /// with): an unchanged Rifai answer leaves read-aloud and dictation each as they were, and an
    /// unchanged layout leaves a hand-made one as it is (E-046).
    func save(_ answers: OnboardingAnswers, voiceShown: Bool, from start: OnboardingAnswers) {
        defaults.set(answers.trimmedName, forKey: Self.nameKey)
        defaults.set(answers.trimmedCallName, forKey: Self.callNameKey)
        L10n.save(answers.language == "en-US" ? .en : .it, defaults: defaults)
        defaults.set(answers.trimmedAbout, forKey: Self.aboutKey)
        if let folder = answers.folder { defaults.set(folder, forKey: Self.projectsFolderKey) }
        // A layout that is none of the presets reads as Semplice: it stays unless one is picked (E-046).
        if answers.layout != start.layout || LayoutPreset.current(defaults) != nil { answers.layout.save(defaults) }
        if voiceShown, let voice = answers.voice, voice != start.voice {
            defaults.set(voice, forKey: Self.readAloudKey)
            defaults.set(voice, forKey: Self.dictationKey)
            // The engine downloads the voice's models only once it is chosen (beside the marker: the
            // app's own support folder; checks without a marker write nothing there).
            if let marker { ArcHostSettings.chooseVoice(voice, url: marker.deletingLastPathComponent().appendingPathComponent("arc-settings.json")) }
        }
        markSeen()
    }

    var memoryIDs: [String: String] {
        get { defaults.dictionary(forKey: Self.memoryKey) as? [String: String] ?? [:] }
        nonmutating set { defaults.set(newValue, forKey: Self.memoryKey) }
    }

    /// Whether Quick Entry shows its microphone: on unless the person said no.
    static func dictation(_ defaults: UserDefaults = .standard) -> Bool {
        defaults.object(forKey: dictationKey) == nil || defaults.bool(forKey: dictationKey)
    }
}

/// Writes the answers to the personal memory through the host (`/earendel/memory`, every change
/// answers the whole view). An entry the presentation wrote before is edited in place; one the
/// person deleted meanwhile (404) is written again; an answer now empty removes its entry.
final class OnboardingMemory {
    typealias Send = (_ method: String, _ path: String, _ body: [String: Any]?, _ done: @escaping (Int, [String: Any]?) -> Void) -> Void
    private let send: Send
    private let store: OnboardingStore

    init(store: OnboardingStore, send: @escaping Send) {
        self.store = store
        self.send = send
    }

    /// `done` gets the failures' reasons (empty: all saved).
    func write(_ answers: OnboardingAnswers, done: @escaping ([String]) -> Void) {
        let lines = answers.memory
        let wanted = Set(lines.map(\.key))
        var ids = store.memoryIDs
        var work: [(key: String, text: String?)] = lines.map { ($0.key, $0.text) }
        work += ids.keys.sorted().filter { !wanted.contains($0) }.map { ($0, nil) }
        var failures: [String] = []

        func step(_ rest: ArraySlice<(key: String, text: String?)>) {
            guard let item = rest.first else { store.memoryIDs = ids; return done(failures) }
            let more = rest.dropFirst()
            guard let text = item.text else {
                // An answer now empty: its entry goes.
                if let id = ids[item.key] {
                    send("DELETE", "/earendel/memory/entries/\(id)", nil) { code, _ in
                        if code == 200 || code == 404 { ids[item.key] = nil } else { failures.append(item.key) }
                        step(more)
                    }
                } else { step(more) }
                return
            }
            let add = {
                self.send("POST", "/earendel/memory/entries", ["text": text]) { code, view in
                    if code == 200, let id = Self.entryID(text, in: view) { ids[item.key] = id } else { failures.append(Self.reason(code, view, item.key)) }
                    step(more)
                }
            }
            guard let id = ids[item.key] else { return add() }
            send("POST", "/earendel/memory/entries/\(id)", ["text": text]) { code, view in
                if code == 200 { step(more) } else if code == 404 { ids[item.key] = nil; add() } else {
                    failures.append(Self.reason(code, view, item.key)); step(more)
                }
            }
        }
        step(work[...])
    }

    /// The presentation's answer-language line, exactly as it writes it in either app language. A
    /// Memoria entry is the presentation's own only while its text is one of these.
    static let languageLines = ["Rispondimi in inglese.", "Rispondimi in italiano.",  // i18n: keep, matched
                                "Answer me in English.", "Answer me in Italian."]  // i18n: keep, matched

    /// The line for an answer language, written in that language (the model reads it beside an app
    /// in that language).
    static func languageLine(english: Bool) -> String {
        english ? "Answer me in English." : "Rispondimi in italiano."  // i18n: keep, one per language on purpose
    }

    /// Impostazioni › Lingua changed: the presentation's own language line says the new language. It
    /// is rewritten only while its text is still one of `languageLines` (the saved entry, or for an
    /// older install the entry with that exact text); a line the person edited or wrote stays as it
    /// is, and no line is added. `done(true)` when a line was rewritten.
    func followLanguage(english: Bool, done: @escaping (Bool) -> Void = { _ in }) {
        let wanted = Self.languageLine(english: english)
        send("GET", "/earendel/memory", nil) { code, view in
            let entries = code == 200 ? (view?["entries"] as? [[String: Any]] ?? []).compactMap(MemoryEntry.init) : []
            let saved = self.store.memoryIDs["language"]
            let own = saved.flatMap { id in entries.first { $0.id == id } }
            // The saved entry decides when it is still there: edited, it is the person's now.
            let line = own.map { Self.languageLines.contains($0.text) ? $0 : nil } ?? entries.first { Self.languageLines.contains($0.text) }
            guard let line, line.text != wanted else { return done(false) }
            self.send("POST", "/earendel/memory/entries/\(line.id)", ["text": wanted]) { code, _ in
                if code == 200 { var ids = self.store.memoryIDs; ids["language"] = line.id; self.store.memoryIDs = ids }
                done(code == 200)
            }
        }
    }

    /// The new entry's id: the newest confirmed entry with that text.
    static func entryID(_ text: String, in view: [String: Any]?) -> String? {
        let entries = (view?["entries"] as? [[String: Any]] ?? []).compactMap(MemoryEntry.init)
        return entries.filter { $0.text == text }.max { ($0.addedAt ?? .distantPast) < ($1.addedAt ?? .distantPast) }?.id
    }

    static func reason(_ code: Int, _ view: [String: Any]?, _ key: String) -> String {
        "\(key): \(view?["reason"] as? String ?? (code == 0 ? "host non raggiungibile" : "HTTP \(code)"))"
    }
}

/// The last line: the model greets in one short line when a model is already loaded and answers in
/// time; otherwise the fixed line. Never waits on a model being loaded.
enum OnboardingGreeting {
    static func fixed(_ answers: OnboardingAnswers) -> String {
        let name = answers.addressed
        if answers.language == "en-US" { return name.isEmpty ? "Nice to meet you. I'm ready when you are." : "Nice to meet you, \(name). I'm ready when you are." }
        return name.isEmpty ? L("Piacere di conoscerti. Quando vuoi, sono qui.") : L("Piacere, \(name). Quando vuoi, sono qui.")
    }

    /// The model's prompt: only the name and the language, nothing else from the answers.
    static func prompt(_ answers: OnboardingAnswers) -> String {
        let language = answers.language == "en-US" ? L("in inglese") : L("in italiano")
        let name = answers.addressed.isEmpty ? L("la persona") : oneLine(answers.addressed, limit: 60)
        return L("Sei Arc, l’assistente di Earendel. Saluta \(name) \(language), in una sola frase breve e calda, senza domande, senza emoji.")
    }

    /// The model's reply made safe to show: one line, no markup or quotes, at most 160 characters;
    /// nil when nothing usable is left.
    static func clean(_ reply: String) -> String? {
        var text = reply
        if let end = text.range(of: "</think>") { text = String(text[end.upperBound...]) }
        let line = text.components(separatedBy: .newlines).map { $0.trimmingCharacters(in: .whitespaces) }.first { !$0.isEmpty } ?? ""
        let stripped = line.trimmingCharacters(in: CharacterSet(charactersIn: "\"“”«»*_#` "))
        guard stripped.count >= 4, stripped.count <= 160, !stripped.contains("<") else { return nil }
        return stripped
    }

    /// Asks the local engine: only when the Light model is already loaded (`/api/ps`), with a
    /// short limit. `done` gets nil to keep the fixed line.
    static func ask(_ answers: OnboardingAnswers, engine: URL = EngineAddress.base,
                    model: String = "qwen3.5:9b", done: @escaping (String?) -> Void) {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 2
        let session = URLSession(configuration: configuration)
        let finish = { (line: String?) in DispatchQueue.main.async { done(line) } }
        session.dataTask(with: engine.appendingPathComponent("api/ps")) { data, _, _ in
            let loaded = (data.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }?["models"] as? [[String: Any]] ?? [])
                .compactMap { $0["name"] as? String ?? $0["model"] as? String }
            guard loaded.contains(model) else { return finish(nil) }
            var request = URLRequest(url: engine.appendingPathComponent("api/chat"))
            request.httpMethod = "POST"
            request.timeoutInterval = 12
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try? JSONSerialization.data(withJSONObject: [
                "model": model, "stream": false, "think": false,
                "messages": [["role": "user", "content": prompt(answers)]],
                "options": ["num_predict": 60, "temperature": 0.7],
            ])
            URLSession.shared.dataTask(with: request) { data, response, _ in
                guard (response as? HTTPURLResponse)?.statusCode == 200,
                      let value = data.flatMap({ try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }),
                      let content = (value["message"] as? [String: Any])?["content"] as? String else { return finish(nil) }
                finish(clean(content))
            }.resume()
        }.resume()
    }
}
