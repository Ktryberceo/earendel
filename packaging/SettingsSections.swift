import Foundation

/// Impostazioni: the sections of the one settings window (SettingsWindow.swift) and the app menu's
/// entries, each of which opens its section. Pure logic, checked by SettingsCheck.swift.
enum SettingsSection: String, CaseIterable {
    case general, appearance, models, projects, connections, memory, diagnostics, advanced

    var title: String {
        switch self {
        case .general: return "Generale"
        case .appearance: return "Aspetto"
        case .models: return "Modelli"
        case .projects: return "Progetti"
        case .connections: return "Connessioni"
        case .memory: return "Memoria e copia"
        case .diagnostics: return "Diagnostica"
        case .advanced: return "Avanzate"
        }
    }

    var symbol: String {
        switch self {
        case .general: return "gearshape"
        case .appearance: return "paintpalette"
        case .models: return "cpu"
        case .projects: return "folder"
        case .connections: return "link"
        case .memory: return "brain.head.profile"
        case .diagnostics: return "stethoscope"
        case .advanced: return "slider.horizontal.3"
        }
    }

    /// What the section is for, under its title.
    var summary: String {
        switch self {
        case .general: return "La lingua, il lavoro di Arc e come vi vedete in chat."
        case .appearance: return "Tema, colore, caratteri e spazi: valgono subito per l’app e per la chat."
        case .models: return "I modelli che usa Arc: sul Mac, senza internet, o nel cloud se lo scegli tu."
        case .projects: return "Le cartelle di questo Mac su cui Arc lavora."
        case .connections: return "I servizi da cui Arc legge e le app che possono usare Arc."
        case .memory: return "Cosa Arc ricorda di te e la copia di sicurezza di tutto."
        case .diagnostics: return "Per capire cosa non va, senza mandare niente fuori dal Mac."
        case .advanced: return "Scelte per chi sa cosa cambiano."
        }
    }

    /// The subsections in the sidebar. In a paged section each is a page of its own (an embedded
    /// page: Nel cloud, Connettori, App collegate, Memoria); otherwise each is a group of the page.
    var subsections: [String] {
        switch self {
        case .general: return ["Lingua", "Lavoro di Arc", "Il tuo avatar", "Avatar di Arc", "Quick Entry", "Presentazione"]
        case .appearance: return ["Anteprima", "Tema e colore", "Testo", "Codice", "Densità", "Chat", "Movimento", "Finestra"]
        case .models: return ["Sul Mac", "Nel cloud"]
        case .projects: return ["Progetti locali"]
        case .connections: return ["Connettori", "App collegate"]
        case .memory: return ["Memoria", "Copia di sicurezza"]
        case .diagnostics: return ["Verifica", "Diagnostica runtime"]
        case .advanced: return ["Motore dei progetti"]
        }
    }

    var paged: Bool { self == .models || self == .connections || self == .memory }

    /// The last section shown opens again next time (⌘, from anywhere).
    static let lastKey = "settingsLastSection"
    static func last(_ defaults: UserDefaults = .standard) -> SettingsSection {
        defaults.string(forKey: lastKey).flatMap(SettingsSection.init(rawValue:)) ?? .general
    }
}

/// One entry of the app menu (Earendel › …). `section` is where it lands; `pane` is the
/// subsection (SettingsSection.subsections).
struct SettingsMenuEntry: Equatable {
    var italian: String
    var english: String
    var section: SettingsSection
    var pane: Int = 0
}

/// The app menu below "Impostazioni…", in the order it had before the window existed.
let settingsMenuEntries: [SettingsMenuEntry] = [
    SettingsMenuEntry(italian: "Lingua", english: "Language", section: .general),
    SettingsMenuEntry(italian: "Copia di sicurezza", english: "Backup", section: .memory, pane: 1),
    SettingsMenuEntry(italian: "Scarica Arc Heavy…", english: "Download Arc Heavy…", section: .models),
    SettingsMenuEntry(italian: "Esporta diagnostica runtime (24 ore)…", english: "Export runtime diagnostics (24 hours)…", section: .diagnostics, pane: 1),
    SettingsMenuEntry(italian: "Verifica Earendel…", english: "Verify Earendel…", section: .diagnostics),
    SettingsMenuEntry(italian: "Modelli cloud…", english: "Cloud models…", section: .models, pane: 1),
    SettingsMenuEntry(italian: "Progetti locali…", english: "Local projects…", section: .projects),
    SettingsMenuEntry(italian: "App collegate…", english: "Connected apps…", section: .connections, pane: 1),
    SettingsMenuEntry(italian: "Sviluppo con un piano per giro…", english: "One-plan-per-round development…", section: .advanced),
    SettingsMenuEntry(italian: "Avvisa quando Arc finisce un lavoro…", english: "Notify when Arc finishes a job…", section: .general, pane: 1),
    SettingsMenuEntry(italian: "Tieni sveglio il Mac mentre Arc lavora…", english: "Keep the Mac awake while Arc works…", section: .general, pane: 1),
]

/// App settings for Arc's work, both on unless the person turns them off in Impostazioni › Generale.
enum ArcWorkSettings {
    static let notifyKey = "notifyWhenArcFinishes"
    static let awakeKey = "keepMacAwakeWhileArcWorks"
    static func register() { UserDefaults.standard.register(defaults: [notifyKey: true, awakeKey: true]) }
    static var notify: Bool { UserDefaults.standard.bool(forKey: notifyKey) }
    static var awake: Bool { UserDefaults.standard.bool(forKey: awakeKey) }
}

/// The engine of new project jobs, in developer-settings.json (host/crates/host/src/developer_settings.rs,
/// read at the start of each job). "tools" is the tool loop with reviewer v2, the default; "plan" is
/// the earlier plan actor: one whole plan per round, reviewed by review v1. Only an explicit "plan"
/// selects it; a missing or damaged file means the default.
struct DeveloperEngineSetting {
    var url: URL = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/Earendel/developer-settings.json")

    var onePlanPerRound: Bool {
        guard let data = try? Data(contentsOf: url),
              let value = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return false }
        return value["engine"] as? String == "plan"
    }

    /// Writes only `engine`, keeping the file's other keys (skill_learning, subagents…).
    func save(onePlanPerRound on: Bool) -> Bool {
        var value: [String: Any] = [:]
        if let data = try? Data(contentsOf: url), let old = try? JSONSerialization.jsonObject(with: data) as? [String: Any] { value = old }
        value["engine"] = on ? "plan" : "tools"
        do {
            try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            try JSONSerialization.data(withJSONObject: value).write(to: url, options: .atomic)
            try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
            return true
        } catch {
            return false
        }
    }
}

/// Arc Heavy's state from `GET /earendel/models/heavy` (heavy_model.rs) in words.
func heavyStateText(_ state: String, embedded: Bool) -> String {
    switch state {
    case "absent": return embedded ? "Non ancora su questo Mac" : "Da scaricare"
    case "downloading": return "Download in corso in un’altra finestra"
    case "interrupted": return "Download interrotto"
    case "error": return "Download non riuscito"
    case "installed": return "Installato"
    case "ready": return "Pronto in memoria"
    default: return "Disponibilità non verificata"
    }
}

/// The three local models of Impostazioni › Modelli: what each is for and, when the host's
/// `/earendel/status` → `downloads` lists it, its state ("Arc Light · in memoria, pronto").
struct LocalModelRow: Equatable {
    var role: String
    var title: String
    var purpose: String
    var status: String
}

func localModelRows(_ downloads: DownloadsStatus?, heavy: String?) -> [LocalModelRow] {
    let rows = [("light", "Arc Light", "Risposte rapide in chat."),
                ("medium", "Arc Medium", "Ragiona di più: lavori lunghi e progetti."),
                ("heavy", "Arc Heavy", "Il più capace: scrive e rivede il codice. Va scaricato a parte.")]
    return rows.map { role, title, purpose in
        let listed = downloads?.models.first { $0.role == role }
        // The download line without its leading label: "in memoria, pronto".
        let state = listed.map { String($0.line.dropFirst($0.label.count + 3)) }
        let status = (role == "heavy" ? heavy ?? state : state) ?? "Stato non disponibile"
        return LocalModelRow(role: role, title: listed?.label ?? title, purpose: purpose, status: status)
    }
}

// MARK: - Breadcrumb and search

/// "Impostazioni › Modelli › Nel cloud"; a section with one subsection stops at the section.
func settingsBreadcrumb(_ section: SettingsSection, sub: Int) -> [String] {
    let subs = section.subsections
    return ["Impostazioni", section.title] + (subs.count > 1 && subs.indices.contains(sub) ? [subs[sub]] : [])
}

/// One row of Impostazioni, as search finds it. `id` names the row on its page.
struct SettingsItem: Equatable {
    var id: String
    var title: String
    var detail: String
    var keywords: String
    var section: SettingsSection
    var sub: Int

    var place: String {
        let subs = section.subsections
        return subs.count > 1 ? "\(section.title) › \(subs[sub])" : section.title
    }
}

/// Every row of the window, in page order. The pages take their titles and descriptions from here,
/// so search and window never disagree.
let settingsIndex: [SettingsItem] = [
    SettingsItem(id: "language", title: "Lingua della chat", detail: "La lingua dei menu e dei testi della chat, che si ricarica.", keywords: "italiano inglese english lingua locale", section: .general, sub: 0),
    SettingsItem(id: "notify", title: "Avvisa quando Arc finisce", detail: "Una notifica di macOS alla fine di un lavoro.", keywords: "notifiche avviso fine lavoro", section: .general, sub: 1),
    SettingsItem(id: "awake", title: "Tieni sveglio il Mac", detail: "Il Mac non va in stop mentre Arc lavora.", keywords: "stop sonno sleep energia caffeina", section: .general, sub: 1),
    SettingsItem(id: "personKind", title: "Tipo di avatar", detail: "Iniziali, immagine o simbolo accanto ai tuoi messaggi.", keywords: "avatar profilo foto", section: .general, sub: 2),
    SettingsItem(id: "name", title: "Nome", detail: "Come ti chiama Arc; le iniziali vengono da qui.", keywords: "nome profilo utente", section: .general, sub: 2),
    SettingsItem(id: "initials", title: "Iniziali", detail: "Al posto di quelle del nome.", keywords: "iniziali avatar", section: .general, sub: 2),
    SettingsItem(id: "image", title: "Immagine", detail: "Una foto per il tuo avatar.", keywords: "foto immagine avatar", section: .general, sub: 2),
    SettingsItem(id: "arcKind", title: "Avatar di Arc", detail: "Accanto alle risposte di Arc e alla voce Agenti.", keywords: "arc avatar simbolo", section: .general, sub: 3),
    SettingsItem(id: "quickEntry", title: "Scorciatoia della Quick Entry", detail: "Apre il pannello per scrivere ad Arc sopra qualunque app.", keywords: "quick entry scorciatoia tastiera pannello globale", section: .general, sub: 4),
    SettingsItem(id: "redoOnboarding", title: "Rifai la presentazione", detail: "Nome, colore, tema, lingua, di cosa ti occupi, cartella dei progetti e voce, con Arc. Salta non cambia niente.", keywords: "presentazione benvenuto inizio primo avvio onboarding configurazione rifai", section: .general, sub: 5),
    SettingsItem(id: "appearancePreview", title: "Anteprima dell’aspetto", detail: "Barra laterale, messaggio e codice con le scelte di questa pagina.", keywords: "anteprima esempio prova aspetto", section: .appearance, sub: 0),
    SettingsItem(id: "theme", title: "Tema", detail: "Sistema segue il Mac; Chiaro e Scuro restano fissi.", keywords: "tema chiaro scuro dark light sistema notte modalità", section: .appearance, sub: 1),
    SettingsItem(id: "accent", title: "Colore d’accento", detail: "Link, pulsanti, icone e intestazioni. Tutti leggibili in chiaro e in scuro.", keywords: "colore accento tinta blu indaco salvia verde prugna viola grafite grigio", section: .appearance, sub: 1),
    SettingsItem(id: "interfaceFont", title: "Carattere dell’interfaccia", detail: "Per la chat e la barra laterale.", keywords: "carattere font tipografia serif arrotondato avenir charter", section: .appearance, sub: 2),
    SettingsItem(id: "interfaceScale", title: "Scala dell’interfaccia", detail: "Tutta la chat e la barra laterale. ⌘+ ingrandisce, ⌘− rimpicciolisce, ⌘0 torna al 100\u{a0}%.", keywords: "scala zoom ingrandisci rimpicciolisci percentuale dimensione interfaccia grande piccolo", section: .appearance, sub: 2),
    SettingsItem(id: "chatText", title: "Testo della chat", detail: "Solo i messaggi, sopra la scala dell’interfaccia.", keywords: "dimensione testo messaggi chat grande piccolo leggibilità corpo percentuale", section: .appearance, sub: 2),
    SettingsItem(id: "lineSpacing", title: "Interlinea della chat", detail: "Lo spazio tra le righe dei messaggi.", keywords: "interlinea righe spazio altezza riga", section: .appearance, sub: 2),
    SettingsItem(id: "codeFont", title: "Carattere del codice", detail: "Monospaziato, per i blocchi di codice e i comandi.", keywords: "codice monospaziato mono font menlo monaco sf mono courier", section: .appearance, sub: 3),
    SettingsItem(id: "codeSize", title: "Dimensione del codice", detail: "In punti, solo per i blocchi di codice.", keywords: "codice dimensione grandezza punti", section: .appearance, sub: 3),
    SettingsItem(id: "density", title: "Densità", detail: "Compatta stringe righe, barra laterale e schede.", keywords: "densità compatta comoda spazio spaziature righe", section: .appearance, sub: 4),
    SettingsItem(id: "chatWidth", title: "Larghezza dei messaggi", detail: "Quanto si allargano i messaggi nella chat.", keywords: "larghezza messaggi colonna stretta media piena", section: .appearance, sub: 5),
    SettingsItem(id: "reasoningOpen", title: "Mostra il ragionamento aperto", detail: "Ragionamento e passi di Arc si aprono da soli; se spento restano chiusi, un clic li apre.", keywords: "ragionamento pensiero dettagli espandi apri chiudi", section: .appearance, sub: 5),
    SettingsItem(id: "toolView", title: "Chiamate degli strumenti", detail: "Prodotto mostra cosa ha usato Arc; Tecnica anche i dati passati e ricevuti.", keywords: "strumenti chiamate tool prodotto tecnica argomenti risultato dettagli json", section: .appearance, sub: 5),
    SettingsItem(id: "diffView", title: "Diff dei file", detail: "Le schede dei file cambiati da Arc: aperte, chiuse sul nome o nascoste.", keywords: "diff modifiche file cambiati schede righe codice nascondi mostra", section: .appearance, sub: 5),
    SettingsItem(id: "reduceMotion", title: "Riduci le animazioni", detail: "Anche quando è acceso Riduci movimento sul Mac.", keywords: "animazioni movimento riduci accessibilità transizioni", section: .appearance, sub: 6),
    SettingsItem(id: "layoutPreset", title: "Disposizione della finestra", detail: "Semplice, Sviluppo o Concentrato: sessioni, chat e pannello con file e terminale. Anche nella presentazione.", keywords: "disposizione layout finestra colonne pannello terminale sessioni barra laterale semplice sviluppo concentrato", section: .appearance, sub: 7),
    SettingsItem(id: "localModels", title: "Modelli sul Mac", detail: "Arc Light, Medium e Heavy rispondono senza internet.", keywords: "light medium heavy locale offline qwen modello", section: .models, sub: 0),
    SettingsItem(id: "heavy", title: "Arc Heavy", detail: "Il più capace: scrive e rivede il codice. Va scaricato a parte.", keywords: "heavy scarica download modello", section: .models, sub: 0),
    SettingsItem(id: "cloud", title: "Modelli cloud", detail: "Chiavi, budget giornaliero e registro di ciò che esce dal Mac.", keywords: "cloud anthropic openai xai grok claude gpt chiave budget", section: .models, sub: 1),
    SettingsItem(id: "projects", title: "Progetti locali", detail: "Stato, controlli e anteprima delle cartelle su cui lavora Arc.", keywords: "progetti cartelle anteprima", section: .projects, sub: 0),
    SettingsItem(id: "connectors", title: "Connettori", detail: "I servizi da cui Arc legge.", keywords: "connettori servizi github google calendario posta", section: .connections, sub: 0),
    SettingsItem(id: "apps", title: "App collegate", detail: "Le app e gli editor che possono usare Arc.", keywords: "mcp acp editor app collegate zed", section: .connections, sub: 1),
    SettingsItem(id: "memory", title: "Memoria", detail: "Cosa Arc ricorda di te: leggi, correggi, togli.", keywords: "memoria ricorda profilo personale", section: .memory, sub: 0),
    SettingsItem(id: "backup", title: "Copia di sicurezza", detail: "Chat, progetti e impostazioni in un archivio cifrato.", keywords: "backup copia sicurezza archivio", section: .memory, sub: 1),
    SettingsItem(id: "verify", title: "Verifica Earendel", detail: "Prova chat, modelli e servizi e scrive un rapporto.", keywords: "verifica test controllo rapporto", section: .diagnostics, sub: 0),
    SettingsItem(id: "export", title: "Diagnostica runtime", detail: "Le ultime 24 ore in un archivio, senza conversazioni.", keywords: "diagnostica log esporta errori", section: .diagnostics, sub: 1),
    SettingsItem(id: "onePlan", title: "Sviluppo con un piano per giro", detail: "Il motore precedente: tutto il progetto in un piano a ogni giro.", keywords: "motore piano revisione sviluppo", section: .advanced, sub: 0),
    SettingsItem(id: "settingsExport", title: "Esporta le impostazioni", detail: "Un file da usare su un altro Mac. Mai chiavi né password.", keywords: "esporta salva file", section: .general, sub: 0),
    SettingsItem(id: "settingsImport", title: "Importa le impostazioni", detail: "Da un file esportato da Earendel.", keywords: "importa carica file", section: .general, sub: 0),
    SettingsItem(id: "settingsReset", title: "Ripristina i predefiniti", detail: "Torna alle scelte iniziali di questa finestra.", keywords: "ripristina reset predefiniti azzera", section: .general, sub: 0),
]

func settingsItem(_ id: String) -> SettingsItem {
    settingsIndex.first { $0.id == id } ?? SettingsItem(id: id, title: id, detail: "", keywords: "", section: .general, sub: 0)
}

/// Lower case, no accents: "Attività" finds "attivita".
func settingsFold(_ text: String) -> String {
    text.folding(options: [.caseInsensitive, .diacriticInsensitive], locale: Locale(identifier: "it_IT"))
}

/// The rows whose words hold every word of `query`, best first: a title that starts with the
/// query, then titles that contain it, then titles with more of its words, each in page order.
func searchSettings(_ query: String) -> [SettingsItem] {
    let words = settingsFold(query).split(whereSeparator: { $0 == " " || $0 == "›" }).map(String.init)
    guard !words.isEmpty else { return [] }
    let whole = settingsFold(query.trimmingCharacters(in: .whitespaces))
    let found = settingsIndex.filter { item in
        let text = settingsFold([item.title, item.detail, item.keywords, item.section.title, item.section.subsections[item.sub]].joined(separator: " "))
        return words.allSatisfy(text.contains)
    }
    // The whole query at the start of a title, then inside it, then by how many words the title holds.
    func rank(_ item: SettingsItem) -> (Int, Int) {
        let title = settingsFold(item.title)
        return (title.hasPrefix(whole) ? 0 : title.contains(whole) ? 1 : 2, -words.filter(title.contains).count)
    }
    return found.enumerated().sorted { a, b in
        let (x, y) = (rank(a.element), rank(b.element))
        return (x.0, x.1, a.offset) < (y.0, y.1, b.offset)
    }.map(\.element)
}

// MARK: - Export, import, reset

/// The app's own preferences that Esporta writes and Importa reads, with their type. Never keys,
/// tokens or cloud secrets (those live in the Keychain), never the avatar's image file.
enum SettingsArchive {
    enum Kind { case string, bool, number }
    static let keys: [String: Kind] = [
        "EarendelArcAvatar": .string, "EarendelPersonAvatar": .string, "EarendelPersonName": .string, "EarendelPersonInitials": .string,
        "chatLocale": .string, "notifyWhenArcFinishes": .bool, "keepMacAwakeWhileArcWorks": .bool,
        "EarendelViewMode": .string, "EarendelAppearance": .string, "EarendelRightColumn": .bool, "EarendelWebSidebar": .bool,
        "EarendelSessionsHidden": .bool, "EarendelSidebarWidth": .number, "EarendelPanelWidth": .number,
        "EarendelSessionGrouping": .string, "EarendelSessionOrder": .string, "EarendelSessionState": .string, "EarendelSessionArchived": .bool,
        // Impostazioni › Aspetto (AppearanceSettings.archiveKeys; the theme is EarendelAppearance above).
        "EarendelAccent": .string, "EarendelInterfaceFont": .string, "EarendelInterfaceScale": .number, "EarendelChatTextSize": .number, "EarendelCodeFont": .string,
        "EarendelCodeSize": .number, "EarendelLineSpacing": .string, "EarendelDensity": .string, "EarendelChatWidth": .string,
        "EarendelReasoningOpen": .bool, "EarendelReduceMotion": .bool, "EarendelToolView": .string, "EarendelDiffView": .string,
        // La presentazione (OnboardingStore; name, language, accent and theme are above).
        "EarendelCallName": .string, "EarendelAbout": .string, "EarendelProjectsFolder": .string,
        "EarendelVoiceReadAloud": .bool, "EarendelVoiceDictation": .bool,
    ]
    static let format = "earendel-impostazioni"

    /// The JSON file: `{"format", "version": 1, "settings": {...}, "one_plan_per_round": Bool}`.
    static func export(_ defaults: UserDefaults, engine: DeveloperEngineSetting) -> Data {
        var settings: [String: Any] = [:]
        for key in keys.keys.sorted() { if let value = defaults.object(forKey: key) { settings[key] = value } }
        let value: [String: Any] = ["format": format, "version": 1, "settings": settings, "one_plan_per_round": engine.onePlanPerRound]
        return (try? JSONSerialization.data(withJSONObject: value, options: [.prettyPrinted, .sortedKeys])) ?? Data()
    }

    enum ImportResult: Equatable {
        case applied(Int)
        case refused(String)
    }

    /// Applies the listed keys with the right type; anything else in the file is left out.
    static func apply(_ data: Data, to defaults: UserDefaults, engine: DeveloperEngineSetting) -> ImportResult {
        guard let value = try? JSONSerialization.jsonObject(with: data) as? [String: Any], value["format"] as? String == format,
              let settings = value["settings"] as? [String: Any] else {
            return .refused("Questo file non è un’esportazione delle impostazioni di Earendel.")
        }
        var applied = 0
        for (key, raw) in settings {
            guard let kind = keys[key] else { continue }
            switch (kind, raw) {
            case (.string, let text as String) where text.count <= 200: defaults.set(text, forKey: key)
            case (.bool, let number as NSNumber) where CFGetTypeID(number) == CFBooleanGetTypeID(): defaults.set(number.boolValue, forKey: key)
            case (.number, let number as NSNumber) where CFGetTypeID(number) != CFBooleanGetTypeID() && number.doubleValue.isFinite: defaults.set(number.doubleValue, forKey: key)
            default: continue
            }
            applied += 1
        }
        if let plan = value["one_plan_per_round"] as? Bool, plan != engine.onePlanPerRound, engine.save(onePlanPerRound: plan) { applied += 1 }
        return .applied(applied)
    }

    /// Back to the first choices: the listed keys and the project engine.
    static func reset(_ defaults: UserDefaults, engine: DeveloperEngineSetting) {
        keys.keys.forEach(defaults.removeObject(forKey:))
        defaults.removeObject(forKey: SettingsSection.lastKey)
        if engine.onePlanPerRound { _ = engine.save(onePlanPerRound: false) }
    }
}
