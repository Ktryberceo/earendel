import Foundation

/// Running Arc turns as `GET /earendel/task-loop` reports them; nil when the reply is not a
/// valid health payload (the host is restarting, or answers something else).
func runningArcTurns(_ data: Data?) -> Int? {
    guard let data,
          let value = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
          let turns = value["turns"] as? [Any] else { return nil }
    return turns.count
}

enum ArcActivityEvent: Equatable {
    /// Arc started working: keep the Mac awake.
    case started
    /// Some turns ended while others go on: a developer job may have finished.
    case fewer
    /// Arc finished every turn: let the Mac sleep.
    case finished
    /// The host stopped answering while Arc worked: let the Mac sleep without claiming a result.
    case lost
}

/// Turns host polls into start and finish events. Pure, so ArcActivityCheck runs it without the app.
struct ArcActivity {
    /// Polls that may fail in a row before running work counts as lost (about 15 s at 5 s each).
    static let lostAfterFailures = 3

    private(set) var running = 0
    private var failures = 0

    var busy: Bool { running > 0 }

    mutating func observe(running now: Int?) -> ArcActivityEvent? {
        guard let now else {
            guard busy else { return nil }
            failures += 1
            if failures < Self.lostAfterFailures { return nil }
            running = 0
            failures = 0
            return .lost
        }
        failures = 0
        let before = running
        running = now
        if before == 0 { return now > 0 ? .started : nil }
        if now == 0 { return .finished }
        return now < before ? .fewer : nil
    }
}

/// What changed in the services behind the chat, from the host's health line.
enum ServiceEvent: Equatable {
    /// The host answers 503: it lives, the chat behind it does not (the host restarts it).
    case chatDown
    /// Nothing listens on the host's port: it stopped, and starting it again is safe.
    case hostDown
    /// The host does not answer in time (or answers something else): it may be alive but busy, so it
    /// is never restarted for this, since the preparation would replace a live host.
    case hostSilent
    /// Both answer again after one of the above.
    case back
}

/// Turns `GET /earendel/task-loop` replies (status code, 0 for none; `refused` when the connection was
/// refused) into what the window shows (audit 2026-11-29: a host or chat that died mid-session went
/// unseen). Pure for ArcActivityCheck.
struct ServiceWatch {
    /// Polls that may miss in a row before it counts (about 15 s at 5 s each: a sleep, a busy Mac).
    static let downAfter = 3

    private var refusals = 0
    private var silences = 0
    private var chatMisses = 0
    /// The state last reported; nil while everything answers.
    private(set) var alarm: ServiceEvent?

    /// Set by `rearm()`: the next due streak reports its event again, though it is the current alarm.
    private var repeatDue = false

    /// After a restart that failed: count again from zero and report the same state again when it is
    /// due, so the window can try once more; an answer still reports `.back`.
    mutating func rearm() {
        (refusals, silences, chatMisses) = (0, 0, 0)
        repeatDue = true
    }

    /// The event when the state changes, nil otherwise.
    mutating func observe(code: Int, refused: Bool = false) -> ServiceEvent? {
        switch code {
        case 200:
            (refusals, silences, chatMisses) = (0, 0, 0)
            repeatDue = false
            guard alarm != nil else { return nil }
            alarm = nil
            return .back
        case 503:
            (refusals, silences) = (0, 0)
            chatMisses += 1
            return raise(.chatDown, when: chatMisses >= Self.downAfter)
        default:
            chatMisses = 0
            // Down only when every miss of the streak was a refusal: nothing listens at all. A host
            // already called silent that now refuses starts a fresh count of refusals.
            if refused, alarm == .hostSilent, silences > 0 { (refusals, silences) = (0, 0) }
            if refused, silences == 0 {
                refusals += 1
                return raise(.hostDown, when: refusals >= Self.downAfter)
            }
            silences += 1
            return raise(.hostSilent, when: refusals + silences >= Self.downAfter)
        }
    }

    private mutating func raise(_ event: ServiceEvent, when due: Bool) -> ServiceEvent? {
        guard due, alarm != event || repeatDue else { return nil }
        alarm = event
        repeatDue = false
        return event
    }
}

/// The model engine (`GET /api/version` at EngineAddress) at each poll. Only a refused connection
/// counts: an engine loading a model may answer late, and a late engine is never a dead one.
struct EngineWatch {
    private var refusals = 0
    private var repeatDue = false
    /// True once nothing listened on the engine's port three polls in a row.
    private(set) var down = false

    /// true when the engine went down (or is due again after `rearm()`), false when it answers again
    /// after that, nil otherwise.
    mutating func observe(answered: Bool, refused: Bool) -> Bool? {
        if answered {
            refusals = 0
            repeatDue = false
            guard down else { return nil }
            down = false
            return false
        }
        guard refused else { return nil }
        refusals += 1
        guard refusals >= ServiceWatch.downAfter, !down || repeatDue else { return nil }
        down = true
        repeatDue = false
        return true
    }

    mutating func rearm() {
        refusals = 0
        repeatDue = true
    }
}

/// What the window restarts: the whole preparation (only when nothing listens on the host's port,
/// since the preparation replaces a host whose revision it cannot read) or only the engine.
enum ServiceRestart: Equatable {
    case services
    case engine
}

/// The banner's button.
enum ServiceButton: Equatable {
    /// «Ricarica la chat»: the page again, nothing restarted (the host is alive).
    case reloadChat
    /// «Riavvia i servizi»: shown only while nothing listens on the host's port.
    case restartServices
    /// «Riprova» after a restart that failed.
    case retry(ServiceRestart)
}

/// What the window does.
enum ServiceAction: Equatable {
    case show(String, button: ServiceButton?, busy: Bool)
    case hide
    case restart(ServiceRestart)
    case reloadChat(after: TimeInterval)
}

/// The services behind the chat, decided outside AppKit so ArcActivityCheck runs every case (founder,
/// 2026-11-29: when the chat or the host stops answering mid-session the person is told in the window
/// and the app restarts what died by itself). The window feeds it the polls, the page's loads and the
/// restarts' ends, and performs what it returns.
struct ServiceRecovery {
    /// Restarts tried by themselves in one outage; then the banner keeps the reason and «Riprova».
    static let automaticRestarts = 3

    private(set) var watch = ServiceWatch()
    private(set) var engineWatch = EngineWatch()
    /// The restart running now; polls wait for its end.
    private(set) var restarting: ServiceRestart?
    /// The button on the banner now, nil without one.
    private(set) var button: ServiceButton?
    private(set) var pageFailures = 0
    private(set) var quitting = false
    private var servicesTried = 0
    private var engineTried = 0
    /// The engine's last line (its failure and Riprova), shown again when a host alarm clears over it.
    private var engineNote: ServiceAction?

    /// The quit goes ahead: the host and the engine stop on purpose, nothing restarts them.
    mutating func quit() { quitting = true }

    /// A restore stops the host and the chat on purpose: nothing restarts them until it ends.
    mutating func hold() { quitting = true }

    /// The restore ended with nothing changed. `stopped`: it had stopped the host and the chat, so
    /// they are started again now, as the banner's Riprova would.
    mutating func release(stopped: Bool) -> [ServiceAction] {
        quitting = false
        guard stopped, restarting == nil else { return [] }
        return begin(.services)
    }

    /// False while a service is reported down, silent or being restarted (Quick Entry waits for it).
    var answering: Bool { watch.alarm == nil && !engineWatch.down && restarting == nil }

    /// A poll of the host's health line: its status code (0 for none) and whether it was refused.
    mutating func health(code: Int, refused: Bool) -> [ServiceAction] {
        guard !quitting, restarting == nil else { return [] }
        let before = watch.alarm
        switch watch.observe(code: code, refused: refused) {
        case .chatDown?:
            return [show(L("La chat non risponde. Earendel la sta riavviando."), .reloadChat)]
        case .hostSilent?:
            return [show(L("Il servizio di Earendel non risponde: può essere solo occupato. Aspetto che risponda; intanto puoi ricaricare la chat."), .reloadChat)]
        case .hostDown?:
            guard servicesTried < Self.automaticRestarts else { return [] }
            servicesTried += 1
            return begin(.services)
        case .back?:
            servicesTried = 0
            var actions: [ServiceAction] = [hide()]
            if engineWatch.down, case .show(let text, let button, let busy)? = engineNote {
                actions = [show(text, button, busy: busy)]
            }
            // A host that was only slow left the page working: no reload under the person's work.
            if before == .chatDown || before == .hostDown || pageFailures > 0 { actions.append(.reloadChat(after: 0)) }
            return actions
        case nil:
            return []
        }
    }

    /// A poll of the engine's port. While the host is down the preparation starts the engine as well.
    mutating func engine(answered: Bool, refused: Bool) -> [ServiceAction] {
        guard !quitting, restarting == nil, watch.alarm != .hostDown else { return [] }
        switch engineWatch.observe(answered: answered, refused: refused) {
        case true?:
            guard engineTried < Self.automaticRestarts else { return [] }
            engineTried += 1
            return begin(.engine)
        case false?:
            engineTried = 0
            engineNote = nil
            return watch.alarm == nil && pageFailures == 0 ? [hide()] : []
        case nil:
            return []
        }
    }

    mutating func pageLoaded() -> [ServiceAction] {
        pageFailures = 0
        return watch.alarm == nil && restarting == nil && !engineWatch.down ? [hide()] : []
    }

    mutating func pageFailed(cancelled: Bool) -> [ServiceAction] {
        guard !cancelled, !quitting else { return [] }
        pageFailures += 1
        if pageFailures > 3 {
            return [show(L("La chat non risponde. Ricaricala, o esci e riapri Earendel."),
                         watch.alarm == .hostDown ? .restartServices : .reloadChat)]
        }
        let wait = ServiceAction.reloadChat(after: chatReloadDelay(afterFailures: pageFailures))
        return restarting == nil ? [show(L("La chat non risponde. Riprovo."), nil, busy: true), wait] : [wait]
    }

    /// The restart ended: `reason` is the preparation's own failure sentence when it gave one.
    mutating func restartEnded(ok: Bool, reason: String?) -> [ServiceAction] {
        guard let kind = restarting else { return [] }
        restarting = nil
        guard !quitting else { return [] }
        if ok {
            engineWatch = EngineWatch()
            engineTried = 0
            engineNote = nil
            guard kind == .services else { return watch.alarm == nil && pageFailures == 0 ? [hide()] : [] }
            watch = ServiceWatch()
            servicesTried = 0
            pageFailures = 0
            return [hide(), .reloadChat(after: 0)]
        }
        let tried = kind == .services ? servicesTried : engineTried
        let failed = kind == .services
            ? (reason.map { L("Non riesco a riavviare i servizi di Earendel: \($0)") } ?? L("Non riesco a riavviare i servizi di Earendel."))
            : (reason.map { L("Non riesco a riavviare il motore dei modelli: \($0)") } ?? L("Non riesco a riavviare il motore dei modelli."))
        let next: String
        if tried < Self.automaticRestarts {
            // Counted again from zero: still down at the next three polls, it is tried again.
            if kind == .services { watch.rearm() } else { engineWatch.rearm() }
            next = L("Riprovo da solo tra poco.")
        } else {
            next = L("Premi Riprova, o esci e riapri Earendel.")
        }
        let note = show(failed + " " + next, .retry(kind))
        if kind == .engine { engineNote = note }
        return [note]
    }

    /// The banner's button.
    mutating func pressed() -> [ServiceAction] {
        guard !quitting, restarting == nil, let button else { return [] }
        switch button {
        case .retry(let kind) where kind == .services ? watch.alarm == .hostDown : engineWatch.down:
            return begin(kind)
        case .restartServices where watch.alarm == .hostDown:
            return begin(.services)
        default:
            // The host is alive (maybe with a job): only the page loads again.
            pageFailures = 0
            return [show(L("La chat non risponde. Riprovo."), nil, busy: true), .reloadChat(after: 0)]
        }
    }

    private mutating func begin(_ kind: ServiceRestart) -> [ServiceAction] {
        restarting = kind
        let text = kind == .services ? L("Riavvio i servizi di Earendel…") : L("Il motore dei modelli si è fermato. Lo riavvio…")
        return [show(text, nil, busy: true), .restart(kind)]
    }

    private mutating func show(_ text: String, _ button: ServiceButton?, busy: Bool = false) -> ServiceAction {
        self.button = button
        return .show(text, button: button, busy: busy)
    }

    private mutating func hide() -> ServiceAction {
        button = nil
        return .hide
    }
}

/// One check of the chat after a preparation that succeeded.
enum ChatProbeStep: Equatable {
    case up
    case down
    case again
}

/// The chat after a preparation said it is up (work-swift-app-2: one 3 s answer decided, so a busy
/// host showed the setup's failure): 200 is up, a refused connection is down (nothing listens), and
/// anything else (503 while the host's chat supervisor restarts the chat, a slow answer) is asked
/// again for as long as two of that supervisor's longest waits (30 s each, chat_server.rs).
func chatProbeStep(code: Int, refused: Bool, elapsed: TimeInterval) -> ChatProbeStep {
    if code == 200 { return .up }
    if refused || elapsed > 60 { return .down }
    return .again
}

/// The reason a preparation failed, from setup-runner's `EARENDEL_SETUP` line with phase `error`:
/// its detail when it has one, else its message; nil for every other line.
func preparationFailure(_ line: String) -> String? {
    guard line.hasPrefix("EARENDEL_SETUP "),
          let value = try? JSONSerialization.jsonObject(with: Data(line.dropFirst("EARENDEL_SETUP ".count).utf8)) as? [String: Any],
          value["phase"] as? String == "error" else { return nil }
    let pick = { (key: String) in (value[key] as? String ?? "").trimmingCharacters(in: .whitespaces) }
    let text = pick("detail").isEmpty ? pick("message") : pick("detail")
    return text.isEmpty ? nil : text
}

/// Seconds before the chat page is loaded again after its `failures`-th failed load: doubling, up to
/// the 30 s the host's chat supervisor may take to bring the chat back.
func chatReloadDelay(afterFailures failures: Int) -> TimeInterval {
    min(30, pow(2, Double(max(1, failures))))
}

/// Whether quitting Earendel asks first. The host and the engine stop with the app, so every running
/// turn ends with it; «Riavvia ora» does not ask (its new copy already waits for this one to go).
func quitNeedsQuestion(runningTurns: Int, relaunching: Bool) -> Bool {
    runningTurns > 0 && !relaunching
}

/// One developer job as `GET /earendel/jobs` lists it.
struct FinishedArcJob: Equatable {
    let seq: Int
    let chatID: String
    let result: String
}

/// The listed jobs; nil when the reply is not that list (the Python rollback host has no such route).
func finishedArcJobs(_ data: Data?) -> [FinishedArcJob]? {
    guard let data,
          let value = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
          let rows = value["finished"] as? [[String: Any]] else { return nil }
    return rows.compactMap { row in
        guard let seq = row["seq"] as? Int, let chat = row["chat_id"] as? String,
              let result = row["result"] as? String else { return nil }
        return FinishedArcJob(seq: seq, chatID: chat, result: result)
    }
}

/// Jobs after `seen`, and the new `seen`. The host numbers jobs from 1 each time it starts, so a
/// list whose newest job is older than `seen` comes from a restarted host: all of it is new.
func newArcJobs(_ jobs: [FinishedArcJob], after seen: Int) -> ([FinishedArcJob], Int) {
    guard let newest = jobs.map(\.seq).max() else { return ([], seen) }
    let after = newest < seen ? 0 : seen
    return (jobs.filter { $0.seq > after }, max(newest, after))
}

/// An Open WebUI chat id (a UUID); anything else never reaches a URL.
func validChatID(_ id: String) -> Bool {
    !id.isEmpty && id.count <= 64 && id.allSatisfy { $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-") }
}

/// The notification for a job's result, in the person's language; nil when there is nothing to
/// tell (the person stopped it, or a result this app does not know).
func arcJobNotice(_ result: String, italian: Bool) -> (title: String, body: String)? {
    switch result {
    case "verified":
        return italian
            ? (L("Progetto verificato"), L("Arc ha finito e le prove indipendenti sono passate. Apri la chat per usarlo."))
            : ("Project verified", "Arc finished and the independent checks passed. Open the chat to use it.")
    case "reserved":
        return italian
            ? (L("Consegnato con riserve"), L("Arc ha consegnato, ma qualcosa non è stato confermato. Apri la chat per i dettagli."))
            : ("Delivered with reservations", "Arc delivered, but something was not confirmed. Open the chat for details.") // i18n: keep (the English half of this pair)
    case "delivered":
        return italian
            ? (L("Progetto consegnato"), L("Arc ha finito. Apri la chat per vedere cosa ha eseguito e provarlo."))
            : ("Project delivered", "Arc finished. Open the chat to see what it ran and try it.") // i18n: keep (the English half of this pair)
    case "failed":
        return italian
            ? (L("Lavoro non riuscito"), L("Arc si è fermato senza consegnare. Apri la chat per vedere perché."))
            : ("Job not completed", "Arc stopped without delivering. Open the chat to see why.") // i18n: keep (the English half of this pair)
    case "answered":
        return italian
            ? (L("Arc ha risposto"), L("Apri la chat per leggere la risposta."))
            : ("Arc answered", "Open the chat to read the answer.")
    default:
        return nil
    }
}

// MARK: - Notifications by kind (Impostazioni › Notifiche)

/// The kinds of notification, each with its own switch. All of them also need the main switch
/// (`notifyWhenArcFinishes`). The three Arc already sent before these switches existed start on;
/// the two new ones (approval, a question for you) start off, so nothing changes until you choose.
enum ArcNotice: String, CaseIterable {
    case approval, needsAnswer, replyReady, failed, background

    var key: String { "EarendelNotify." + rawValue }
    var standard: Bool { self == .replyReady || self == .failed || self == .background }

    var title: String {
        switch self {
        case .approval: return L("Approvazione richiesta")
        case .needsAnswer: return L("Arc ha bisogno di una risposta")
        case .replyReady: return L("Risposta pronta")
        case .failed: return L("Lavoro non riuscito")
        case .background: return L("Lavoro in background finito")
        }
    }

    /// The kind of a job's result in `GET /earendel/jobs`: a delivered project is background work,
    /// a job that only answered is a reply; nil when nothing is told (cancelled, unknown).
    static func of(result: String) -> ArcNotice? {
        switch result {
        case "verified", "reserved", "delivered": return .background
        case "answered": return .replyReady
        case "failed": return .failed
        default: return nil
        }
    }

    /// The new session states worth a notification (`GET /earendel/sessions` → state).
    static func of(sessionState: String) -> ArcNotice? {
        switch sessionState {
        case "needs_input": return .needsAnswer
        case "needs_approval": return .approval
        default: return nil
        }
    }

    static func register(_ defaults: UserDefaults) {
        defaults.register(defaults: Dictionary(uniqueKeysWithValues: allCases.map { ($0.key, $0.standard) }))
    }

    /// The main switch and this kind's own.
    func allowed(_ defaults: UserDefaults) -> Bool {
        Self.register(defaults)
        return defaults.bool(forKey: "notifyWhenArcFinishes") && defaults.bool(forKey: key)
    }
}

/// Chats whose state became one that asks for the person (a question, an approval) since the last
/// list: compared by chat, so a chat already waiting is told once. The first list tells nothing.
func sessionsAsking(before: [String: String]?, now: [String: String]) -> [(chat: String, kind: ArcNotice)] {
    guard let before else { return [] }
    return now.keys.sorted().compactMap { chat in
        guard let state = now[chat], let kind = ArcNotice.of(sessionState: state), before[chat] != state else { return nil }
        return (chat, kind)
    }
}

/// The text of a notification for a chat that asks for the person, and of «Prova notifica».
func askingNotice(_ kind: ArcNotice, title: String) -> (title: String, body: String) {
    switch kind {
    case .approval: return (L("Arc aspetta un’approvazione"), L("«\(title)»: apri la chat per approvare o rifiutare."))
    default: return (L("Arc ha una domanda per te"), L("«\(title)»: apri la chat per rispondere."))
    }
}

let testNotice = (title: L("Notifica di prova"), body: L("Le notifiche di Earendel arrivano così. Puoi scegliere quali in Impostazioni › Notifiche."))

/// Connector writes waiting for the person's yes (`GET /earendel/connectors` → pending ids) that
/// were not there at the last look; the first look tells nothing.
func newApprovals(before: Set<String>?, now: [String]) -> [String] {
    guard let before else { return [] }
    return now.filter { !before.contains($0) }
}

// MARK: - Approvazione dei comandi (host: command_approval.rs)

/// Round up without adding to a host-supplied count.
func countdownMinutes(_ seconds: Int) -> Int {
    1 + (max(1, seconds) - 1) / 60
}

/// A command of Arc waiting for the person (`GET /earendel/commands` → pending).
struct CommandRequest: Equatable {
    let id: String
    let command: String
    let reason: String
    let origin: String
    let canAlways: Bool
    let secondsLeft: Int

    init?(_ value: [String: Any]) {
        guard let id = value["id"] as? String, id.hasPrefix("cmd-"), id.count <= 40,
              let command = value["command"] as? String else { return nil }
        self.id = id
        self.command = command
        reason = value["reason"] as? String ?? ""
        origin = value["origin"] as? String ?? L("lavoro")
        canAlways = value["can_always"] as? Bool ?? false
        secondsLeft = value["seconds_left"] as? Int ?? 0
    }

    static func list(_ value: [String: Any]?) -> [CommandRequest]? {
        (value?["pending"] as? [[String: Any]]).map { $0.compactMap(CommandRequest.init) }
    }

    /// The longest command the card shows whole; a longer one can only be denied.
    static let shownLimit = 1500

    /// Measured on the text as shown: codes for control characters make it longer than it came.
    var tooLong: Bool { cardSafe(command).count > Self.shownLimit }

    /// The command as the card shows it: new lines as ⏎ and other control characters as their
    /// code, so a command can never draw text that looks like the card's own.
    var shownCommand: String { String(cardSafe(command).prefix(Self.shownLimit)) }

    /// The card: what Arc wants to run and why it asks.
    var card: (title: String, text: String) {
        let minutes = countdownMinutes(secondsLeft)
        let place = origin == "chat" ? "in chat" : L("nel lavoro")
        if tooLong {
            return (L("Arc vuole eseguire un comando troppo lungo da mostrare"),
                    L("\(shownCommand)…\n\nSono \(command.count) caratteri: si può solo negare. Arc è fermo \(place) finché rispondi."))
        }
        return (L("Arc vuole eseguire un comando"), L("\(shownCommand)\n\nPerché te lo chiedo: \(reason). Arc è fermo \(place) finché rispondi; tra \(minutes) min vale come Nega."))
    }
}

/// Text from the host as a card or a notification shows it: new lines as ⏎, tabs as ⇥, every other
/// control character, line or paragraph separator and bidi override as its code, so nothing a
/// command or a service sends can draw text that looks like the card's own.
func cardSafe(_ text: String) -> String {
    text.unicodeScalars.map { scalar -> String in
        if scalar == "\n" { return " ⏎ " }
        if scalar == "\t" { return "⇥" }
        let v = scalar.value
        if CharacterSet.controlCharacters.contains(scalar) || v == 0x2028 || v == 0x2029 || (0x202A...0x202E).contains(v) || (0x2066...0x2069).contains(v)
            || v == 0x200E || v == 0x200F || v == 0x061C {
            return String(format: "\\u{%04X}", v)
        }
        return String(scalar)
    }.joined()
}

/// The person's answer to a card, as `POST /earendel/commands/<id>` takes it.
enum CommandAnswer: Equatable {
    case allow, deny, allowAlways
    /// A job's question (`/earendel/questions`): the option chosen, nil for «Decidi tu».
    case choice(Int?)
    /// A job's question answered in the card's free field, in the person's own words.
    case text(String)

    var body: [String: Any] {
        switch self {
        case .allow: return ["allow": true]
        case .deny: return ["allow": false]
        case .allowAlways: return ["allow": true, "always": true]
        case .choice(let index): return ["choice": index.map { $0 as Any } ?? NSNull()]
        case .text(let words): return ["text": words]
        }
    }
}

/// The card's button, counted from the first (Nega, Consenti, Consenti sempre): anything else,
/// the card closed by the host's wait, is Nega.
func commandAnswer(_ button: Int) -> CommandAnswer {
    switch button {
    case 1: return .allow
    case 2: return .allowAlways
    default: return .deny
    }
}

// MARK: - Prova notifica

/// What «Prova notifica» found: macOS's permission for Earendel, how alerts show, and whether the
/// test reached the Notification Centre.
enum TestNoticeResult: Equatable {
    case shown
    /// The person said no (now or before): only System Settings can change it.
    case denied
    /// Allowed, but macOS shows nothing on screen (alert style «Nessuno» or alerts off).
    case silent
    /// Allowed, added, but not in the Notification Centre a moment later (Focus, or macOS dropped it).
    case notDelivered
    case failed(String)

    var text: String {
        switch self {
        case .shown: return L("Inviata: la vedi in alto a destra e nel Centro Notifiche.")
        case .denied: return L("macOS non permette le notifiche a Earendel. Accendile in Impostazioni di Sistema › Notifiche › Earendel.")
        case .silent: return L("Permesse, ma con lo stile «Nessuno»: in Impostazioni di Sistema › Notifiche › Earendel scegli «Avvisi» o «Banner».")
        case .notDelivered: return L("macOS non l’ha mostrata: controlla Full immersion (Non disturbare) e Impostazioni di Sistema › Notifiche › Earendel.")
        case .failed(let why): return L("Non inviata: \(why)")
        }
    }

    var problem: Bool { self != .shown }
}

/// The verdict from macOS's settings: `status` and `alertStyle` are UNAuthorizationStatus and
/// UNAlertStyle raw values (0 not determined, 1 denied, 2 authorized, 3 provisional; style 0 none).
/// Nil while the test may still be sent.
func testNoticeBlocker(status: Int, alertStyle: Int, alerts: Int) -> TestNoticeResult? {
    if status == 1 { return .denied }
    if status == 2 && (alertStyle == 0 || alerts == 1) { return .silent }
    return nil
}

// MARK: - One confirmation card for commands, connectors and questions (final26 points 33 and 40)

/// Something Arc waits on the person for: a command (`GET /earendel/commands`), a write to a
/// connected service (`GET /earendel/connectors` → pending) or a job's question
/// (`GET /earendel/questions`). One card for all, drawn inside the chat that asked (ChatCards.swift).
struct Confirmation: Equatable {
    enum Kind: String { case command, connector, question }
    let kind: Kind
    let id: String
    let chatID: String?
    /// The card's title and whole text, as the notification shows them.
    let title: String
    let text: String
    /// What is asked (the question, the command, the tool and its data) and why, apart, as the
    /// chat's card shows them; all already through cardSafe.
    var body: String = ""
    var note: String = ""
    /// The card in a few words, for the line it leaves in the chat once it is closed.
    var subject: String = ""
    /// Seconds before the host's own wait ends the request; nil when the host did not say.
    var secondsLeft: Int?
    let canAlways: Bool
    /// Too long to show whole: it can only be denied.
    let denyOnly: Bool

    init(command: CommandRequest, chatID: String?) {
        kind = .command
        id = command.id
        self.chatID = chatID.flatMap { validChatID($0) ? $0 : nil }
        title = command.card.title
        text = command.card.text
        body = command.shownCommand + (command.tooLong ? "…" : "")
        let place = command.origin == "chat" ? "in chat" : L("nel lavoro")
        note = command.tooLong
            ? L("Sono \(command.command.count) caratteri: si può solo negare. Arc è fermo \(place) finché rispondi.")
            : L("Perché te lo chiedo: \(cardSafe(command.reason)). Arc è fermo \(place) finché rispondi.")
        subject = String(command.shownCommand.prefix(120))
        secondsLeft = command.secondsLeft > 0 ? command.secondsLeft : nil
        canAlways = command.canAlways && !command.tooLong
        denyOnly = command.tooLong
    }

    /// A connector's pending write: `{id, tool, connector_title, arguments, chat_id?, seconds_left?}`.
    init?(connector value: [String: Any]) {
        guard let id = value["id"] as? String, !id.isEmpty, id.count <= 80, let rawTool = value["tool"] as? String else { return nil }
        kind = .connector
        self.id = id
        chatID = (value["chat_id"] as? String).flatMap { validChatID($0) ? $0 : nil }
        let service = String(cardSafe(value["connector_title"] as? String ?? value["connector"] as? String ?? L("un servizio collegato")).prefix(80))
        let tool = String(cardSafe(rawTool).prefix(120))
        let arguments = cardSafe(value["arguments"] as? String ?? "")
        title = L("Arc vuole modificare dati su \(service)")
        let shown = arguments.count > CommandRequest.shownLimit ? String(arguments.prefix(CommandRequest.shownLimit)) + "…" : arguments
        let minutes = (value["seconds_left"] as? Int).map { L(" Tra \(countdownMinutes($0)) min vale come Nega.") } ?? ""
        text = L("Strumento «\(tool)».") + (shown.isEmpty ? "" : L("\nDati: \(shown)")) + L("\n\nArc è fermo finché rispondi.") + minutes
        body = shown.isEmpty ? tool : "\(tool) · \(shown)"
        subject = L("\(tool) su \(service)")
        note = arguments.count > CommandRequest.shownLimit
            ? L("Dati troppo lunghi da mostrare: si può solo negare. Arc è fermo finché rispondi.")
            : L("Arc è fermo finché rispondi.")
        secondsLeft = value["seconds_left"] as? Int
        canAlways = false
        denyOnly = arguments.count > CommandRequest.shownLimit
    }

    /// A job's question (`ask_person`): `{id, question, options, chat_id?, seconds_left?}`; the
    /// buttons are «Decidi tu» (the default) and the options.
    init?(question value: [String: Any]) {
        guard let id = value["id"] as? String, id.hasPrefix("ask-"), id.count <= 40,
              let question = value["question"] as? String,
              let options = value["options"] as? [String], (2...3).contains(options.count) else { return nil }
        kind = .question
        self.id = id
        chatID = (value["chat_id"] as? String).flatMap { validChatID($0) ? $0 : nil }
        title = L("Arc ti chiede di scegliere")
        let minutes = (value["seconds_left"] as? Int).map { L(" Tra \(countdownMinutes($0)) min decide Arc.") } ?? ""
        text = String(cardSafe(question).prefix(CommandRequest.shownLimit)) + L("\n\nIl lavoro aspetta la tua risposta.") + minutes
        body = String(cardSafe(question).prefix(CommandRequest.shownLimit))
        subject = String(body.prefix(120))
        note = L("Il lavoro è fermo finché rispondi.")
        secondsLeft = value["seconds_left"] as? Int
        self.options = options.map { String(cardSafe($0).prefix(80)) }
        canAlways = false
        denyOnly = false
    }

    /// A question's options, in order (empty for commands and writes).
    var options: [String] = []

    /// Only a question takes the person's own words (the card's free field).
    var free: Bool { kind == .question }

    /// Where the answer goes, and its body.
    func answer(_ answer: CommandAnswer) -> (path: String, body: [String: Any]) {
        switch kind {
        case .command: return ("/earendel/commands/\(id)", answer.body)
        case .connector: return ("/earendel/connectors/pending/\(id)", ["allow": answer != .deny])
        case .question: return ("/earendel/questions/\(id)", answer.body)
        }
    }

    /// The answer of the card's button, counted from the first; anything else (the card closed by
    /// the host's wait) is the first: Nega, or «Decidi tu».
    func answerFor(_ button: Int) -> CommandAnswer {
        guard kind == .question else { return commandAnswer(button) }
        return .choice((1...options.count).contains(button) ? button - 1 : nil)
    }

    /// The card's buttons, Nega (or «Decidi tu») first: the default.
    var buttons: [String] {
        if kind == .question { return [L("Decidi tu")] + options }
        if denyOnly { return [L("Nega")] }
        return [L("Nega"), L("Consenti una volta")] + (canAlways ? [L("Consenti sempre questo comando")] : [])
    }

    /// Commands from `/earendel/commands`, writes from `/earendel/connectors`, a job's questions
    /// from `/earendel/questions`.
    static func list(commands: [String: Any]?, connectors: [String: Any]?, questions: [String: Any]? = nil) -> [Confirmation] {
        let rows = (commands?["pending"] as? [[String: Any]]) ?? []
        let fromCommands = rows.compactMap { row in CommandRequest(row).map { Confirmation(command: $0, chatID: row["chat_id"] as? String) } }
        let fromConnectors = ((connectors?["pending"] as? [[String: Any]]) ?? []).compactMap { Confirmation(connector: $0) }
        let fromQuestions = ((questions?["pending"] as? [[String: Any]]) ?? []).compactMap { Confirmation(question: $0) }
        return fromCommands + fromConnectors + fromQuestions
    }
}
