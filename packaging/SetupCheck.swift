import Foundation

/// Checks of SetupModel.swift (tests/test_setup_screen.py compiles and runs it). The download
/// lines are the embedded engine's, as `earendel-setup prepare-models` prints them.
@main
enum SetupCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    static func states(_ s: SetupState) -> [SetupStepState] { s.steps.map(\.state) }

    /// An `EARENDEL_MODEL` line as setup-runner forwards it (stage defaults to models).
    static func model(_ json: String) -> [String: Any] {
        var event = try! JSONSerialization.jsonObject(with: Data(json.utf8)) as! [String: Any]
        event["stage"] = event["stage"] ?? "models"
        return event
    }

    static func main() {
        expect(megabytes(1e100) == "—" && remainingText(1e100) == "—", "unavailable setup measurements are marked")
        let language = L10n.language
        L10n.language = "en"
        let grapheme = "Scarico \u{0301}abc…"
        expect(!setupText(grapheme).isEmpty, "a label may start with a combining mark")
        L10n.language = language
        steps(); download(); errors(); background()
        print("PASS")
    }

    static func steps() {
        var s = SetupState()
        expect(s.steps.map(\.title) == ["Questo Mac", "Motore AI", "Modelli", "La tua chat", "Ricerca web"], "the five steps")
        expect(states(s) == [.waiting, .waiting, .waiting, .waiting, .waiting], "all waiting at start")
        s.apply(["stage": "check", "phase": "active", "message": "Controllo questo Mac."], now: 0)
        s.apply(["stage": "docker", "phase": "active", "message": "Servizi locali nel pacchetto: nessun Docker."], now: 1)
        expect(states(s) == [.active, .waiting, .waiting, .waiting, .waiting], "docker is still the Mac check: \(states(s))")
        s.apply(["stage": "ollama", "phase": "active", "message": "Preparo il motore dei modelli."], now: 2)
        expect(states(s) == [.done, .active, .waiting, .waiting, .waiting], "engine active")
        s.apply(model(#"{"phase": "ready", "message": "Arc Heavy e Arc Light pronti.", "detail": "", "percent": 100}"#), now: 3)
        expect(states(s) == [.done, .done, .done, .waiting, .waiting], "models ready: \(states(s))")
        expect(s.download == nil, "ready is not a download")
        s.apply(["stage": "chat", "phase": "active", "message": "Avvio la chat."], now: 4)
        s.apply(["stage": "search", "phase": "warning", "message": "Ricerca web non disponibile adesso.",
                 "detail": "La chat funziona. Riprovo al prossimo avvio."], now: 5)
        expect(states(s) == [.done, .done, .done, .done, .warning], "search warning: \(states(s))")
        s.apply(["stage": "ready", "phase": "active", "message": "Earendel è pronto."], now: 6)
        expect(states(s) == [.done, .done, .done, .done, .warning], "ready keeps the warning")
        expect(s.ready && s.heading == "Earendel è pronto.", "ready")
    }

    static func download() {
        var s = SetupState()
        // The engine's exact line (prepare_models/tests.rs asserts it byte for byte).
        let first = #"{"phase": "downloading", "message": "Scarico Arc Light…", "detail": "Arc Light: 3200 / 6550 MB", "percent": 48.9, "model": "qwen3.5:9b", "label": "Arc Light", "done_bytes": 3200000000, "total_bytes": 6550000000}"#
        s.apply(model(first), now: 100)
        guard let a = s.download else { return expect(false, "a download") }
        expect(s.heading == "Scarico Arc Light…", "heading from the message")
        expect(a.amountText == "Arc Light · 3.200 di 6.550 MB", "amount: \(a.amountText)")
        expect(a.percentText == "48%", "percent from the bytes: \(a.percentText)")
        expect(a.paceText == "", "no speed from one sample")
        s.apply(model(#"{"phase": "downloading", "message": "Scarico Arc Light…", "detail": "", "percent": 49.5, "model": "qwen3.5:9b", "label": "Arc Light", "done_bytes": 3250000000, "total_bytes": 6550000000}"#), now: 102.5)
        guard let b = s.download else { return expect(false, "still downloading") }
        expect(b.rate == 20_000_000, "measured speed: \(String(describing: b.rate))")
        expect(b.paceText == "20,0 MB/s · circa 3 min", "pace: \(b.paceText)")
        // Verifying: a downloading line without bytes hides the bar.
        s.apply(model(#"{"phase": "downloading", "message": "Scarico Arc Light…", "detail": "Verifica e installazione dei file scaricati…", "percent": null}"#), now: 110)
        expect(s.download == nil, "no bar while verifying")
        expect(s.detail == "Verifica e installazione dei file scaricati…", "verifying detail shows")
        // The next model starts its own speed measurement.
        s.apply(model(#"{"phase": "downloading", "message": "Scarico Arc Heavy…", "detail": "", "percent": 1.0, "model": "qwen3.6:35b-coding", "label": "Arc Heavy", "done_bytes": 230000000, "total_bytes": 23000000000}"#), now: 120)
        expect(s.download?.name == "Arc Heavy" && s.download?.rate == nil, "new model, no speed yet")
        s.apply(model(#"{"phase": "loading", "message": "Carico Arc Heavy in memoria…", "detail": "Lo carico e controllo che risponda a una domanda breve.", "percent": null}"#), now: 130)
        expect(s.download == nil, "loading has no bar")
        // Older Python lines: percent and "x / y GB", both from bytes.
        s.apply(model(#"{"phase": "downloading", "message": "Scarico Arc Medium…", "detail": "Parte corrente: 8,24 / 17,74 GB", "percent": 46.4}"#), now: 140)
        expect(s.download?.amountText == "Arc Medium · 8.240 di 17.740 MB", "older line: \(s.download?.amountText ?? "-")")
        expect(remainingText(30) == "meno di un minuto" && remainingText(7200) == "circa 2 h"
               && remainingText(4000) == "circa 1 h 7 min", "time remaining words")
        expect(megabytes(999_999) == "0" && megabytes(17_740_000_000) == "17.740", "megabytes")
    }

    static func errors() {
        // The engine's error: the detail says what happened, the heading says it stopped.
        var e = SetupState()
        e.apply(model(#"{"phase": "downloading", "message": "Scarico Arc Light…", "detail": "", "percent": 10, "model": "qwen3.5:9b", "label": "Arc Light", "done_bytes": 655000000, "total_bytes": 6550000000}"#), now: 0)
        e.apply(model(#"{"phase": "error", "message": "Preparazione dei modelli interrotta.", "detail": "Download di Arc Light non riuscito: registry.ollama.ai non raggiungibile (timeout). Controlla la connessione a internet e premi Riprova: i dati già scaricati vengono riutilizzati.", "percent": null}"#), now: 1)
        expect(states(e) == [.done, .done, .failed, .waiting, .waiting], "models failed: \(states(e))")
        expect(e.error?.hasPrefix("Download di Arc Light non riuscito") == true, "the engine's detail is the error")
        expect(e.heading == "Preparazione interrotta." && e.download == nil, "failure heading, no bar")
        e.fail()
        expect(e.error?.hasPrefix("Download di Arc Light") == true, "the exit code keeps the first message")
        // Setup's own failure line carries only a message.
        var x = SetupState()
        x.apply(["stage": "ollama", "phase": "active", "message": "Preparo il motore dei modelli."], now: 0)
        x.apply(["stage": "ollama", "phase": "error", "message": "Il motore integrato non risponde. Il registro è in Application Support/Earendel/engine.log."], now: 1)
        expect(states(x) == [.done, .failed, .waiting, .waiting, .waiting], "engine failed: \(states(x))")
        expect(x.error == "Il motore integrato non risponde. Il registro è in Application Support/Earendel/engine.log.", "setup message")
        // A failure with no message names the step.
        var y = SetupState()
        y.apply(["stage": "chat", "phase": "active", "message": "Avvio la chat."], now: 0)
        y.fail()
        expect(y.error == "Non ho completato il passo «La tua chat». Puoi riprovare: quello che è già scaricato resta.", "default error")
    }

    static func background() {
        let defaults = UserDefaults(suiteName: "earendel-setup-check-\(getpid())")!
        defer { defaults.removePersistentDomain(forName: "earendel-setup-check-\(getpid())") }
        expect(SetupSky.load(defaults) == .nebulosa, "Nebulosa by default")
        SetupSky.polvere.save(defaults)
        expect(SetupSky.load(defaults) == .polvere, "the choice is remembered")
        defaults.set("orbite", forKey: SetupSky.preferenceKey)
        expect(SetupSky.load(defaults) == .nebulosa, "Orbite is not an option: back to Nebulosa")
        expect(SetupSky.allCases.map(\.title) == ["Nebulosa", "Polvere stellare"], "two choices")

        var m = BackdropMotion()
        expect(m.running && m.fadeDuration(changing: true) == 0.9 && m.status == "Sfondo animato", "animated, 0.9 s fade")
        expect(m.fadeDuration(changing: false) == 0, "no fade without a change")
        m.paused = true
        expect(!m.running && m.pauseTitle == "Riprendi sfondo" && m.status == "Sfondo in pausa", "paused")
        expect(m.fadeDuration(changing: true) == 0.9, "a switch during pause still fades, the pause stays")
        m.paused = false; m.manualReduced = true
        expect(!m.running && m.fadeDuration(changing: true) == 0 && !m.pauseEnabled, "reduced: static, immediate")
        expect(m.status == "Movimento ridotto · composizione statica", "reduced status")
        m = BackdropMotion(systemReduced: true)
        expect(m.reduced && !m.running && m.fadeDuration(changing: true) == 0, "system reduced motion")
        m = BackdropMotion(visible: false)
        expect(!m.running, "a hidden window stops the animation")
        m = BackdropMotion(renderer: false)
        expect(!m.running && !m.pauseEnabled && m.status.hasPrefix("Sfondo statico di riserva"), "fallback")
    }
}
