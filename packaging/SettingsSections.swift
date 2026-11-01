import Foundation

/// Impostazioni: the sections of the one settings window (SettingsWindow.swift) and the app menu's
/// entries, each of which opens its section. Pure logic, checked by SettingsCheck.swift.
enum SettingsSection: String, CaseIterable {
    case general, models, projects, connections, memory, diagnostics, advanced

    var title: String {
        switch self {
        case .general: return "Generale"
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
        case .models: return "cpu"
        case .projects: return "folder"
        case .connections: return "link"
        case .memory: return "brain.head.profile"
        case .diagnostics: return "stethoscope"
        case .advanced: return "slider.horizontal.3"
        }
    }

    /// The last section shown opens again next time (⌘, from anywhere).
    static let lastKey = "settingsLastSection"
    static func last(_ defaults: UserDefaults = .standard) -> SettingsSection {
        defaults.string(forKey: lastKey).flatMap(SettingsSection.init(rawValue:)) ?? .general
    }
}

/// One entry of the app menu (Earendel › …). `section` is where it lands; `pane` picks the tab
/// inside a section with two (Connessioni, Memoria e copia).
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
    SettingsMenuEntry(italian: "Esporta diagnostica runtime (24 ore)…", english: "Export runtime diagnostics (24 hours)…", section: .diagnostics),
    SettingsMenuEntry(italian: "Verifica Earendel…", english: "Verify Earendel…", section: .diagnostics),
    SettingsMenuEntry(italian: "Modelli cloud…", english: "Cloud models…", section: .models),
    SettingsMenuEntry(italian: "Progetti locali…", english: "Local projects…", section: .projects),
    SettingsMenuEntry(italian: "App collegate…", english: "Connected apps…", section: .connections, pane: 1),
    SettingsMenuEntry(italian: "Sviluppo con un piano per giro…", english: "One-plan-per-round development…", section: .advanced),
    SettingsMenuEntry(italian: "Avvisa quando Arc finisce un lavoro…", english: "Notify when Arc finishes a job…", section: .general),
    SettingsMenuEntry(italian: "Tieni sveglio il Mac mentre Arc lavora…", english: "Keep the Mac awake while Arc works…", section: .general),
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
