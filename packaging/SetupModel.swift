import Foundation

/// The first-start screen's state (design EAR-131-UX01, docs/design/setup-screen.md), kept apart
/// from AppKit so SetupCheck.swift can run it. Events are the `EARENDEL_SETUP` bodies setup-runner
/// emits: `stage`, `phase`, `message`, `detail`, `percent`, and on a model download the engine's
/// `model`, `label`, `done_bytes`, `total_bytes`.

enum SetupStepState: Equatable { case waiting, active, done, warning, failed }

struct SetupStep: Equatable {
    let id: String
    let title: String
    var state: SetupStepState = .waiting
}

/// One model download. Bytes and the percentage are the engine's measurements; speed and time
/// remaining are measured here from successive byte counts, because the engine sends neither.
struct DownloadProgress: Equatable {
    var name: String
    var done: Double?
    var total: Double?
    var percent: Double?
    var rate: Double?
    var remaining: Double?

    /// "Arc Light · 3.200 di 6.550 MB"
    var amountText: String {
        guard let done else { return name }
        if let total, total > 0 { return L("\(name) · \(megabytes(done)) di \(megabytes(total)) MB") }
        return "\(name) · \(megabytes(done)) MB"
    }
    /// "48%", or empty when nothing was measured.
    var percentText: String { percent.map { "\(Int($0.rounded(.down)))%" } ?? "" }
    /// "21,3 MB/s · circa 3 min", or empty until two samples are apart.
    var paceText: String {
        var parts: [String] = []
        if let rate, rate > 0 { parts.append("\(decimal(rate / 1_000_000, digits: 1)) MB/s") }
        if let remaining { parts.append(remainingText(remaining)) }
        return parts.joined(separator: " · ")
    }
}

/// Setup stages onto the five steps a person sees. The native build reports "nessun Docker" under
/// `docker`: that is still the check of this Mac. `ready` closes every step.
let setupStageStep: [String: String] = [
    "check": "mac", "docker": "mac", "ollama": "engine", "engine": "engine", "models": "models",
    "chat": "chat", "search": "search",
]

struct SetupState {
    static let steps = [("mac", L("Questo Mac")), ("engine", L("Motore AI")), ("models", L("Modelli")),
                        ("chat", L("La tua chat")), ("search", L("Ricerca web"))]

    var steps = Self.steps.map { SetupStep(id: $0.0, title: $0.1) }
    var heading = "Prepariamo Earendel."
    var detail = L("Controllo questo Mac.")
    var download: DownloadProgress?
    var error: String?
    var ready = false
    private var samples: [(time: Double, bytes: Double)] = []

    var current: Int? { steps.firstIndex { $0.state == .active || $0.state == .failed } }

    mutating func apply(_ event: [String: Any], now: Double) {
        let stage = event["stage"] as? String ?? ""
        let phase = event["phase"] as? String ?? "active"
        let message = (event["message"] as? String ?? "").trimmingCharacters(in: .whitespaces)
        let detail = (event["detail"] as? String ?? "").trimmingCharacters(in: .whitespaces)
        if stage == "ready" {
            for index in steps.indices where steps[index].state != .warning { steps[index].state = .done }
            ready = true; download = nil; error = nil
            heading = message.isEmpty ? L("Earendel è pronto.") : message
            self.detail = L("Apro la finestra di lavoro.")
            return
        }
        if phase == "error" {
            // The engine's message is a heading ("Preparazione dei modelli interrotta."); its detail
            // says what happened and what to do. Setup's own failures carry only a message.
            fail(detail.isEmpty ? (message.isEmpty ? nil : message) : detail)
            return
        }
        guard let id = setupStageStep[stage], let index = steps.firstIndex(where: { $0.id == id }) else {
            if !message.isEmpty { self.detail = message }
            return
        }
        for earlier in steps.indices where earlier < index && steps[earlier].state != .warning {
            steps[earlier].state = .done
        }
        error = nil
        switch phase {
        case "done", "installed", "ready": steps[index].state = .done
        case "warning": steps[index].state = .warning
        default: steps[index].state = .active
        }
        if !message.isEmpty { heading = message }
        self.detail = detail
        if let progress = downloadProgress(event, message: message, now: now) {
            download = progress
        } else {
            download = nil
            samples = []
        }
    }

    mutating func fail(_ message: String? = nil) {
        let index = current ?? steps.firstIndex(where: { $0.state == .waiting }) ?? steps.firstIndex(where: { $0.id == "chat" }) ?? 0
        steps[index].state = .failed
        if let message { error = message }
        if error == nil {
            error = L("Non ho completato il passo «\(steps[index].title)». Puoi riprovare: quello che è già scaricato resta.")
        }
        heading = "Preparazione interrotta."
        detail = ""
        download = nil; ready = false; samples = []
    }

    /// A download with bytes. Older engines sent only `percent` with a detail such as
    /// "Parte corrente: 8,24 / 17,74 GB"; both come from measured bytes, so both still draw a bar.
    private mutating func downloadProgress(_ event: [String: Any], message: String, now: Double) -> DownloadProgress? {
        var done = number(event["done_bytes"])
        var total = number(event["total_bytes"])
        let percentField = number(event["percent"])
        if done == nil, let pair = gigabytePair(event["detail"] as? String ?? "") { (done, total) = pair }
        guard event["phase"] as? String == "downloading", done != nil || percentField != nil else { return nil }
        let name = (event["label"] as? String) ?? (event["model"] as? String)
            ?? (message.isEmpty ? download?.name : nil) ?? modelName(in: message)
        var progress = DownloadProgress(name: name, done: done, total: total)
        if let done, let total, total > 0 {
            progress.percent = min(100, max(0, 100 * done / total))
        } else if let percentField {
            progress.percent = min(100, max(0, percentField))
        }
        if let done {
            if download?.name != name || (samples.last?.bytes ?? 0) > done { samples = [] }
            samples.append((now, done))
            samples.removeAll { now - $0.time > 20 }
            progress.rate = measuredRate()
            if let rate = progress.rate, let total, total > done { progress.remaining = (total - done) / rate }
        }
        return progress
    }

    private func measuredRate() -> Double? {
        guard let first = samples.first, let last = samples.last, last.time - first.time >= 2 else { return nil }
        let rate = (last.bytes - first.bytes) / (last.time - first.time)
        return rate > 0 ? rate : nil
    }
}

private func number(_ value: Any?) -> Double? {
    if let value = value as? Double { return value }
    if let value = value as? Int { return Double(value) }
    if let value = value as? NSNumber { return value.doubleValue }
    return nil
}

/// "Scarico Arc Medium…" -> "Arc Medium"
private func modelName(in message: String) -> String {
    var name = message
    // The setup script's words, in either language: matched, not shown.
    for prefix in ["Scarico ", "Download di ", "Downloading "] where name.hasPrefix(prefix) { name.removeFirst(prefix.count) }  // i18n: keep
    name = name.trimmingCharacters(in: CharacterSet(charactersIn: ".… "))
    return name.isEmpty ? L("Modello") : name
}

/// "8,24 / 17,74 GB" -> (8.24e9, 17.74e9)
private func gigabytePair(_ text: String) -> (Double, Double)? {
    let pattern = #"([0-9]+(?:[.,][0-9]+)?)\s*/\s*([0-9]+(?:[.,][0-9]+)?)\s*GB"#
    guard let regex = try? NSRegularExpression(pattern: pattern),
          let match = regex.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)),
          let a = Range(match.range(at: 1), in: text), let b = Range(match.range(at: 2), in: text),
          let done = Double(text[a].replacingOccurrences(of: ",", with: ".")),
          let total = Double(text[b].replacingOccurrences(of: ",", with: ".")) else { return nil }
    return (done * 1e9, total * 1e9)
}

/// Whole megabytes (10^6 bytes) with Italian grouping: 17740000000 bytes -> "17.740".
func megabytes(_ bytes: Double) -> String {
    var digits = String(Int((bytes / 1_000_000).rounded(.down)))
    var groups: [String] = []
    while digits.count > 3 {
        groups.insert(String(digits.suffix(3)), at: 0)
        digits.removeLast(3)
    }
    groups.insert(digits, at: 0)
    return groups.joined(separator: ".")
}

func decimal(_ value: Double, digits: Int) -> String {
    String(format: "%.\(digits)f", value).replacingOccurrences(of: ".", with: ",")
}

func remainingText(_ seconds: Double) -> String {
    let s = max(0, Int(seconds.rounded()))
    if s < 60 { return L("meno di un minuto") }
    if s < 3600 { return L("circa \((s + 30) / 60) min") }
    let hours = s / 3600, minutes = (s % 3600 + 30) / 60
    return minutes == 0 ? L("circa \(hours) h") : L("circa \(hours) h \(minutes) min")
}

// MARK: - Background (decorative; it never reads or writes the state above)

enum SetupSky: String, CaseIterable {
    case nebulosa, polvere
    static let preferenceKey = "EarendelSetupSky"

    var title: String { self == .nebulosa ? L("Nebulosa") : L("Polvere stellare") }
    var caption: String { self == .nebulosa ? L("NEBULOSA ANALOGICA") : L("POLVERE STELLARE") }
    var mood: String {
        self == .nebulosa ? L("Una lenta deriva, come una pellicola cosmica.") : L("Una corrente di luce, in profondità.")
    }
    /// The variant number of the approved shader (Orbite, 1, is not an option).
    var variant: Float { self == .nebulosa ? 0 : 2 }

    /// Nebulosa unless a choice was saved.
    static func load(_ defaults: UserDefaults) -> SetupSky {
        SetupSky(rawValue: defaults.string(forKey: preferenceKey) ?? "") ?? .nebulosa
    }
    func save(_ defaults: UserDefaults) { defaults.set(rawValue, forKey: Self.preferenceKey) }
}

/// When the background moves. Reduced motion (the system's or the screen's own) and pause give a
/// static frame; a hidden window or a missing renderer stops it too.
struct BackdropMotion: Equatable {
    var systemReduced = false
    var manualReduced = false
    var paused = false
    var visible = true
    var renderer = true

    var reduced: Bool { systemReduced || manualReduced }
    var running: Bool { renderer && !paused && !reduced && visible }
    var pauseEnabled: Bool { renderer && !reduced }
    var pauseTitle: String { paused ? L("Riprendi sfondo") : L("Pausa sfondo") }
    /// The crossfade between backgrounds: about 0.9 s, immediate with reduced motion.
    func fadeDuration(changing: Bool) -> Double { changing && renderer && !reduced ? 0.9 : 0 }
    var status: String {
        if !renderer { return L("Sfondo statico di riserva · animazione non disponibile") }
        if reduced { return "Movimento ridotto · composizione statica" }
        if paused { return L("Sfondo in pausa") }
        if !visible { return L("Animazione sospesa mentre la finestra non è visibile") }
        return L("Sfondo animato")
    }
}
