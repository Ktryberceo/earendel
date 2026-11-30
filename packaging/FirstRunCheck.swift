import Cocoa

/// The first start on a new Mac, scenario by scenario (tests/test_first_run.py runs it in Italian and
/// in English): no models, a slow download, a stalled one, no network, a disk too small, Arc Light
/// that does not fit in memory, a download interrupted and resumed, the app quit in the middle.
/// The lines are the ones setup-runner forwards (mac-setup.sh, earendel-setup prepare-models, the
/// engine's errors). The screen is laid out and never shown; the sky is the static fallback.
/// With EARENDEL_FIRST_RUN_RENDER=<dir> each scenario is also written as a PNG.
@main
enum FirstRunCheck {
    static var failures = 0
    static let english = L10n.isEnglish && !L10n.table.isEmpty
    static var output: URL?

    static func expect(_ condition: Bool, _ message: String) {
        if !condition { failures += 1; FileHandle.standardError.write(Data("FAIL (\(L10n.language)): \(message)\n".utf8)) }
    }

    /// Italian or English, as the process runs.
    static func say(_ italian: String, _ english: String) -> String { Self.english ? english : italian }

    static func setup(_ json: String) -> String { "EARENDEL_SETUP " + json }
    static func model(_ json: String) -> String { "EARENDEL_MODEL " + json }
    static func bytes(_ done: Int, _ total: Int = 6_550_000_000) -> String {
        model(#"{"stage": "models", "phase": "downloading", "message": "Scarico Arc Light…", "detail": "", "percent": 1, "model": "qwen3.5:9b", "label": "Arc Light", "done_bytes": \#(done), "total_bytes": \#(total)}"#)
    }
    static let engine = setup(#"{"stage": "ollama", "phase": "active", "message": "Preparo il motore dei modelli."}"#)
    static let models = setup(#"{"stage": "models", "phase": "active", "message": "Preparo i modelli di Arc."}"#)

    static func main() {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        output = ProcessInfo.processInfo.environment["EARENDEL_FIRST_RUN_RENDER"].map { URL(fileURLWithPath: $0) }
        if let output { try? FileManager.default.createDirectory(at: output, withIntermediateDirectories: true) }
        freshMac()
        slowDownload()
        stalledDownload()
        noNetwork()
        diskTooSmall()
        lightDoesNotFit()
        resumedDownload()
        quitInTheMiddle()
        numbersAndWords()
        print(failures == 0 ? "PASS" : "FAIL \(failures)")
        exit(failures == 0 ? 0 : 1)
    }

    static let suite = "earendel-first-run-check-\(getpid())"
    static func screen() -> SetupView {
        let defaults = UserDefaults(suiteName: suite)!
        defaults.removePersistentDomain(forName: suite)
        let view = SetupView(frame: NSRect(x: 0, y: 0, width: 1100, height: 760), rendering: false, defaults: defaults)
        return view
    }

    static func shot(_ view: SetupView, _ name: String) {
        guard let output else { return }
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1100, height: 760), styleMask: [.titled], backing: .buffered, defer: true)
        window.contentView = view
        view.layoutSubtreeIfNeeded()
        guard let rep = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return }
        view.cacheDisplay(in: view.bounds, to: rep)
        try? rep.representation(using: .png, properties: [:])?.write(to: output.appendingPathComponent("setup-\(L10n.language)-\(name).png"))
    }

    /// Everything a person reads in the column, for the language check.
    static func texts(_ v: SetupView) -> [String] {
        v.descendants.compactMap { $0 as? NSTextField }.filter { !$0.isHiddenOrHasHiddenAncestor }.map(\.stringValue)
            + v.descendants.compactMap { $0 as? NSButton }.filter { !$0.isHiddenOrHasHiddenAncestor }.map(\.title)
            + v.stepRows.compactMap { $0.accessibilityLabel() }
    }

    /// Italian words that never belong in an English screen (and the reverse).
    static func wrongLanguage(_ texts: [String]) -> [String] {
        let italian = ["Prepar", "Scaric", "Controllo", "Motore", "Modelli", "Ricerca web", "La tua chat", "Questo Mac", "Passo ",
                       " di ", "da fare", "in corso", "fatto", "interrott", "Riprova", "Misuro", "Tempo trascorso", "circa", "Fermo",
                       "Riprendo", "Spazio", "memoria", "Sfondo", "Movimento"]
        let englishWords = ["Download of", "Downloading", "Setting up", "Retry", "Elapsed", "about ", "Step ", "Measuring"]
        let words = english ? italian : englishWords
        return texts.filter { text in words.contains { text.contains($0) } }
    }

    static func checkLanguage(_ v: SetupView, _ scenario: String) {
        let wrong = wrongLanguage(texts(v))
        expect(wrong.isEmpty, "\(scenario): text in the other language: \(wrong)")
    }

    // MARK: - Scenarios

    /// No models yet: the first lines, the five steps, the hint about quitting.
    static func freshMac() {
        let v = screen()
        expect(v.eyebrow.stringValue == say("PREPARAZIONE · 1 DI 5", "SETUP · 1 OF 5"), "eyebrow at start: \(v.eyebrow.stringValue)")
        expect(v.headline.stringValue == say("Prepariamo Earendel.", "Let’s set up Earendel."), "heading at start: \(v.headline.stringValue)")
        v.receive(setup(#"{"stage": "check", "phase": "active", "message": "Controllo questo Mac."}"#))
        v.receive(engine)
        v.receive(models)
        expect(v.headline.stringValue == say("Preparo i modelli di Arc.", "Preparing Arc’s models."), "models heading: \(v.headline.stringValue)")
        // The engine's first answer to a pull names no size yet: nothing is being verified.
        v.receive(model(#"{"stage": "models", "phase": "downloading", "message": "Scarico Arc Light…", "detail": "Chiedo al registro l’elenco dei file…", "percent": null}"#))
        expect(v.amount.stringValue == say("Chiedo al registro l’elenco dei file…", "Asking the registry for the list of files…"), "before the sizes: \(v.amount.stringValue)")
        v.receive(bytes(0))
        expect(v.amount.stringValue == say("Arc Light · 0 di 6.550 MB", "Arc Light · 0 of 6,550 MB"), "amount: \(v.amount.stringValue)")
        expect(v.paceLabel.stringValue == say("Misuro la velocità…", "Measuring the speed…"), "pace before two samples: \(v.paceLabel.stringValue)")
        expect(v.hint.stringValue == say("Puoi chiudere l’app: alla prossima apertura il download riprende da dove era arrivato.",
                                         "You can quit the app: the next time it opens, the download resumes where it stopped."), "hint: \(v.hint.stringValue)")
        let steps = v.stepRows.compactMap { $0.accessibilityLabel() }
        expect(steps.first == say("Passo 1 di 5, Questo Mac: fatto", "Step 1 of 5, This Mac: done"), "step label: \(steps)")
        expect(steps[2] == say("Passo 3 di 5, Modelli: in corso", "Step 3 of 5, Models: running"), "active step label: \(steps)")
        checkLanguage(v, "fresh")
        shot(v, "1-inizio-download")
    }

    /// 40 KB/s: the speed in KB/s, never «0,0 MB/s», and an honest time left.
    static func slowDownload() {
        var s = SetupState()
        s.apply(["stage": "models", "phase": "downloading", "message": "Scarico Arc Light…", "label": "Arc Light", "done_bytes": 1_000_000, "total_bytes": 6_550_000_000], now: 0)
        s.apply(["stage": "models", "phase": "downloading", "message": "Scarico Arc Light…", "label": "Arc Light", "done_bytes": 1_400_000, "total_bytes": 6_550_000_000], now: 10)
        let pace = s.download?.paceText ?? ""
        expect(pace == say("40 KB/s · circa 45 h 29 min", "40 KB/s · about 45 h 29 min"), "slow pace: \(pace)")
        let v = screen()
        v.receive(engine); v.receive(models)
        v.receive(bytes(1_000_000))
        v.apply(["stage": "models", "phase": "downloading", "message": "Scarico Arc Light…", "label": "Arc Light", "done_bytes": 1_400_000, "total_bytes": 6_550_000_000])
        shot(v, "2-download-lento")
    }

    /// No byte for a while: the screen says the download is not moving and why it may be, never
    /// «Misuro la velocità…» or a macOS request.
    static func stalledDownload() {
        let v = screen()
        v.receive(engine); v.receive(models)
        v.receive(bytes(3_200_000_000))
        v.heartbeat(elapsed: 200, quiet: 45)
        expect(v.paceLabel.stringValue == say("Fermo da 45 s", "Stalled for 45 s"), "stalled pace: \(v.paceLabel.stringValue)")
        expect(v.hint.stringValue == say("Il download non avanza da 45 s. Controlla la connessione a internet: appena torna riprende da qui.",
                                         "The download has not moved for 45 s. Check the internet connection: it resumes from here once it is back."),
               "stalled hint: \(v.hint.stringValue)")
        checkLanguage(v, "stalled")
        shot(v, "3-download-fermo")
        // Bytes again: the hint goes back.
        v.receive(bytes(3_250_000_000))
        expect(!v.hint.stringValue.contains(say("non avanza", "has not moved")), "moving again: \(v.hint.stringValue)")
        // Outside a download the old words stay: a macOS request may be waiting.
        let quiet = screen()
        quiet.receive(engine)
        quiet.heartbeat(elapsed: 90, quiet: 40)
        expect(quiet.hint.stringValue == say("Sto ancora lavorando. Se macOS mostra una richiesta, completala per proseguire.",
                                             "Still working. If macOS shows a request, complete it to continue."), "quiet hint: \(quiet.hint.stringValue)")
    }

    /// A text that says which button to press names it by the button's own label («Try again»,
    /// not «Retry», in English).
    static func namesTheButton(_ v: SetupView, _ scenario: String) {
        expect(!v.retry.title.isEmpty && v.amount.stringValue.contains(v.retry.title), "\(scenario): the text names «\(v.retry.title)»: \(v.amount.stringValue)")
    }

    /// The engine cannot reach the registry: the error says so, in the person's language.
    static func noNetwork() {
        let v = screen()
        v.receive(engine); v.receive(models)
        v.receive(bytes(655_000_000))
        v.receive(model(#"{"stage": "models", "phase": "error", "message": "Preparazione dei modelli interrotta.", "detail": "Download di Arc Light non riuscito: registry.ollama.ai non raggiungibile (timed out). Controlla la connessione a internet e premi Riprova: i dati già scaricati vengono riutilizzati.", "percent": null}"#))
        v.fail()
        expect(v.headline.stringValue == say("Preparazione interrotta.", "Setup stopped."), "failure heading: \(v.headline.stringValue)")
        expect(v.amount.stringValue == say("Download di Arc Light non riuscito: registry.ollama.ai non raggiungibile (timed out). Controlla la connessione a internet e premi Riprova: i dati già scaricati vengono riutilizzati.",
                                           "Arc Light download failed: registry.ollama.ai unreachable (timed out). Check the internet connection and click Try again: the data already downloaded is reused."),
               "no network: \(v.amount.stringValue)")
        expect(v.eyebrow.stringValue == say("SERVE UN NUOVO TENTATIVO", "ANOTHER ATTEMPT IS NEEDED") && !v.retry.isHidden, "retry shown")
        checkLanguage(v, "no network")
        namesTheButton(v, "no network")
        shot(v, "4-senza-rete")
    }

    /// The disk check before a download: how much is needed and how much is left.
    static func diskTooSmall() {
        let v = screen()
        v.receive(engine); v.receive(models)
        v.receive(model(#"{"stage": "models", "phase": "error", "message": "Preparazione dei modelli interrotta.", "detail": "Spazio insufficiente per Arc Light: servono circa 12 GB liberi, sul disco ne restano 4. Libera spazio e premi Riprova: i dati già scaricati vengono riutilizzati.", "percent": null}"#))
        v.fail()
        expect(v.amount.stringValue == say("Spazio insufficiente per Arc Light: servono circa 12 GB liberi, sul disco ne restano 4. Libera spazio e premi Riprova: i dati già scaricati vengono riutilizzati.",
                                           "Not enough space for Arc Light: about 12 GB must be free, the disk has 4 left. Free some space and click Try again: the data already downloaded is reused."),
               "disk: \(v.amount.stringValue)")
        checkLanguage(v, "disk")
        namesTheButton(v, "disk")
        shot(v, "5-disco-pieno")
    }

    /// Arc Light downloaded but the memory left by the open apps is not enough: no contradiction
    /// («si carica da solo» and «Premi Riprova» at once), one thing to do.
    static func lightDoesNotFit() {
        let v = screen()
        v.receive(engine); v.receive(models)
        v.receive(model(#"{"stage": "models", "phase": "error", "message": "Preparazione dei modelli interrotta.", "detail": "Arc Light non entra in memoria con quello che il Mac ha aperto adesso (servono 9,4 GB compreso il margine, macOS ne ha liberi 5,1). Chiudi le app che usano più memoria e premi Riprova.", "percent": null}"#))
        v.fail()
        expect(v.amount.stringValue == say("Arc Light non entra in memoria con quello che il Mac ha aperto adesso (servono 9,4 GB compreso il margine, macOS ne ha liberi 5,1). Chiudi le app che usano più memoria e premi Riprova.",
                                           "Arc Light does not fit in memory with what the Mac has open now (it needs 9.4 GB including the margin, macOS has 5.1 free). Quit the apps using the most memory and click Try again."),
               "light: \(v.amount.stringValue)")
        checkLanguage(v, "light")
        namesTheButton(v, "light")
        shot(v, "6-light-non-entra")
    }

    /// The app reopened after a quit mid-download: the bytes already on the Mac are not counted as
    /// speed, and the screen says it resumes.
    static func resumedDownload() {
        var s = SetupState()
        // The layer announcements (only complete files count), then the partial file read back.
        s.apply(["stage": "models", "phase": "downloading", "message": "Scarico Arc Light…", "label": "Arc Light", "done_bytes": 0, "total_bytes": 6_550_000_000], now: 0)
        s.apply(["stage": "models", "phase": "downloading", "message": "Scarico Arc Light…", "label": "Arc Light", "done_bytes": 3_200_000_000, "total_bytes": 6_550_000_000], now: 0.6)
        s.apply(["stage": "models", "phase": "downloading", "message": "Scarico Arc Light…", "label": "Arc Light", "done_bytes": 3_240_000_000, "total_bytes": 6_550_000_000], now: 2.6)
        expect(s.download?.rate == 20_000_000, "the bytes read back from the disk are not a speed: \(String(describing: s.download?.rate))")
        expect(s.download?.resumedFrom == 3_200_000_000, "the resume is known: \(String(describing: s.download?.resumedFrom))")
        let v = screen()
        v.receive(engine); v.receive(models)
        v.receive(bytes(0))
        v.receive(bytes(3_200_000_000))
        expect(v.paceLabel.stringValue == say("Riprendo da 3.200 MB già scaricati…", "Resuming from 3,200 MB already downloaded…"), "resume pace: \(v.paceLabel.stringValue)")
        checkLanguage(v, "resume")
        shot(v, "7-download-ripreso")
        // A model already on the Mac: said, not downloaded again.
        var done = SetupState()
        done.apply(["stage": "models", "phase": "downloaded", "message": "Download già completato: Arc Light."], now: 0)
        expect(done.heading == say("Download già completato: Arc Light.", "Download already complete: Arc Light."), "already: \(done.heading)")
    }

    /// Quit during the download: setup-runner is stopped (exit 130) and the window closes; the next
    /// start begins again with a fresh screen and Riprova is never shown for a stop the person asked for.
    static func quitInTheMiddle() {
        let v = screen()
        v.receive(engine); v.receive(models)
        v.receive(bytes(3_200_000_000))
        v.reset()
        expect(v.headline.stringValue == say("Prepariamo Earendel.", "Let’s set up Earendel.") && v.retry.isHidden && v.progressHidden,
               "a fresh screen after Riprova or a new start")
    }

    /// Sizes, speeds and words of the steps and the background in the process's language.
    static func numbersAndWords() {
        expect(megabytes(17_740_000_000) == say("17.740", "17,740"), "grouping: \(megabytes(17_740_000_000))")
        expect(decimal(21.34, digits: 1) == say("21,3", "21.3"), "decimal: \(decimal(21.34, digits: 1))")
        expect(SetupState().steps.map(\.title) == (english ? ["This Mac", "AI engine", "Models", "Your chat", "Web search"]
                                                           : ["Questo Mac", "Motore AI", "Modelli", "La tua chat", "Ricerca web"]), "step titles")
        var m = BackdropMotion(); m.manualReduced = true
        expect(m.status == say("Movimento ridotto · composizione statica", "Reduced motion · still composition"), "reduced: \(m.status)")
        var e = SetupState()
        e.apply(["stage": "chat", "phase": "active", "message": "Avvio la chat."], now: 0)
        e.fail()
        expect(e.heading == say("Preparazione interrotta.", "Setup stopped."), "fail heading: \(e.heading)")
        expect(e.error == say("Non ho completato il passo «La tua chat». Puoi riprovare: quello che è già scaricato resta.",
                              "I did not complete the step “Your chat”. You can try again: what is already downloaded stays."), "default error: \(e.error ?? "-")")
        expect(setupText("LM Studio usa 38 GB di memoria: chiudi LM Studio e premi Riprova.") ==
               say("LM Studio usa 38 GB di memoria: chiudi LM Studio e premi Riprova.",
                   "LM Studio is using 38 GB of memory: quit LM Studio and click Try again."), "memory holder and action")
        expect(setupText("Per liberare la porta 47321 di Earendel, chiudi nginx (pid 42) e premi Riprova.") ==
               say("Per liberare la porta 47321 di Earendel, chiudi nginx (pid 42) e premi Riprova.",
                   "To free Earendel’s port 47321, quit nginx (pid 42) and click Try again."), "listener and action")
        // Every line mac-setup.sh and prepare-models can show has its English.
        let lines = ["Controllo questo Mac.", "Preparo il motore dei modelli.", "Preparo i modelli di Arc.", "Avvio la chat.",
                     "Configuro la chat e verifico i collegamenti.", "Preparo la ricerca web.", "Earendel è pronto.", "Ricerca web pronta.",
                     "Arc Light pronto.", "Carico Arc Light in memoria…", "Download completato: Arc Light.", "Preparazione dei modelli interrotta.",
                     "Il motore integrato non risponde. Il registro è in Application Support/Earendel/engine.log. Premi Riprova.",
                     "La chat non si è aperta: premi Riprova.", "Qualcosa è andato storto: premi Riprova, riprende da dove era arrivato.",
                     "Carico il livello più grande che entra adesso nella memoria libera…", "Arc Medium (Gemma 4 26B-A4B) pronto.",
                     "Arc Heavy (Qwen3.6 35B-A3B) non entra adesso nella memoria libera del Mac: rispondo con Arc Medium (Gemma 4 26B-A4B), il livello più grande che entra. Arc Heavy prende il suo posto da solo appena c'è spazio.",
                     "Nessun livello di Arc entra adesso nella memoria libera del Mac: servono 11,5 GB. Chiudi le app che usano più memoria e premi Riprova.",
                     "Arc Heavy (Qwen3.6 35B-A3B) non entra nella memoria di questo Mac e non lo scarico: rispondo con Arc Light (Qwen3.5 4B).",
                     "Rispondo con Arc Medium (Gemma 4 26B-A4B), il livello che entra nella memoria di questo Mac. Arc Heavy (Qwen3.6 35B-A3B) è per i Mac con più memoria: lo uso quando lo scegli.",
                     "Rispondo con Arc Light (Qwen3.5 4B), il livello che entra nella memoria di questo Mac.",
                     "Arc Medium (Gemma 4 26B-A4B) non è pronto in questo avvio: bad file. Intanto rispondo con Arc Light (Qwen3.5 4B).",
                     "Arc Medium (Gemma 4 26B-A4B) si scarica in background: intanto rispondo con Arc Light (Qwen3.5 4B), poi Arc Medium prende il suo posto da solo.",
                     "Arc Light ha bisogno di 11.0 GB liberi per caricarsi; macOS ne ha liberi 6.4 adesso.",
                     "Nel Terminale esegui «sudo lsof -nP -iTCP:47321 -sTCP:LISTEN» per identificare il programma che occupa la porta, poi chiudilo e riapri Earendel.",
                     "LM Studio usa 38 GB di memoria: chiudi LM Studio per fare spazio ad Arc.",
                     "Chiudi le app che non ti servono prima che il modello si carichi: intanto il download va avanti.",
                     "Arc Light ha bisogno di 14,2 GB, più dei 9,2 che questo Mac dà ai modelli di Arc: chiudere le app non basta. In Impostazioni › Modelli scegli per Arc Light un modello più piccolo, poi premi Riprova.",
                     "Arc Light does not fit in memory with what the Mac has open now (it needs 9.4 GB including the margin, macOS has 5.1 free). Chiudi le app che usano più memoria e premi Riprova.",
                     "Da 3 min: il motore lo sta ancora caricando. Aspetto finché il motore lavora, senza limite di tempo.",
                     "Da 40 s: il motore ci sta lavorando. Aspetto la sua risposta, senza limite di tempo.",
                     "Da 2 min: il motore non risponde adesso. Aspetto la sua risposta.",
                     "Arc Light non si è caricato: il motore dei modelli si è fermato mentre caricava Arc Light (il registro è in Application Support/Earendel/engine.log). Premi Riprova.",
                     "Questa copia non si apre con la chiave di questo Mac: è stata fatta su un altro Mac, o è danneggiata. Scegli il file backup.key del Mac che l'ha fatta.",
                     "Questo file non è una copia di Earendel: scegli un file .earendel-backup.",
                     "La porta 47321 è usata da un altro programma (nginx, pid 42): chiudilo e riprova il ripristino.",
                     "La copia è danneggiata: open-webui/webui.db non corrisponde al suo elenco dei file.",
                     "La chat non accetta la password del primo accesso: la configuro con la sessione di questo Mac.",
                     "Le conversazioni della versione precedente non sono ancora qui.",
                     "Ho portato nella chat 12 conversazioni della versione precedente.",
                     "Gli allegati e i documenti caricati là restano in Application Support/Earendel/data.",
                     "Sono in Application Support/Earendel/data/postgres. Appena si apre la chat ti dico come portarle qui.",
                     "Non sono riuscito a portarle nella chat: la chat non ha preso le conversazioni (busy). Riprovo al prossimo avvio; intanto la vecchia chat resta ferma e non si perde niente."]
        for line in lines {
            let shown = setupText(line)
            expect(english ? shown != line : shown == line, "runner line \(english ? "translated" : "kept"): \(line) -> \(shown)")
        }
        expect(setupText("Something the engine says in English.") == "Something the engine says in English.", "an unknown line stays as it is")
    }
}

extension NSView {
    var descendants: [NSView] { subviews + subviews.flatMap(\.descendants) }
}
