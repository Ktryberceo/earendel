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
            ? ("Progetto verificato", "Arc ha finito e le prove indipendenti sono passate. Apri la chat per usarlo.")
            : ("Project verified", "Arc finished and the independent checks passed. Open the chat to use it.")
    case "reserved":
        return italian
            ? ("Consegnato con riserve", "Arc ha consegnato, ma qualcosa non è stato confermato. Apri la chat per i dettagli.")
            : ("Delivered with reservations", "Arc delivered, but something was not confirmed. Open the chat for details.")
    case "failed":
        return italian
            ? ("Lavoro non riuscito", "Arc si è fermato senza consegnare. Apri la chat per vedere perché.")
            : ("Job not completed", "Arc stopped without delivering. Open the chat to see why.")
    case "answered":
        return italian
            ? ("Arc ha risposto", "Apri la chat per leggere la risposta.")
            : ("Arc answered", "Open the chat to read the answer.")
    default:
        return nil
    }
}
