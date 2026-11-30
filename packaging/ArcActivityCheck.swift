import Foundation

/// Run by tests/test_arc_activity.py: swiftc ArcActivity.swift ArcActivityCheck.swift; exits non-zero on failure.
@main
enum ArcActivityCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    static func main() {
        let longCountdown = CommandRequest(["id": "cmd-1", "command": "pwd", "seconds_left": Int.max])!
        expect(longCountdown.card.text.contains("153722867280912931"), "large countdown rounds up without overflow")
        let json = { (text: String) in Data(text.utf8) }
        expect(runningArcTurns(json(#"{"turns": [{"phase": "inoltro"}, {"phase": "sviluppo"}]}"#)) == 2, "two turns")
        expect(runningArcTurns(json(#"{"turns": []}"#)) == 0, "no turns")
        expect(runningArcTurns(json(#"{"upstream": true}"#)) == nil, "payload without turns")
        expect(runningArcTurns(json("not json")) == nil, "invalid json")
        expect(runningArcTurns(nil) == nil, "no reply")

        var a = ArcActivity()
        expect(a.observe(running: 0) == nil, "idle stays idle")
        expect(a.observe(running: 1) == .started, "first turn starts")
        expect(a.busy, "busy while running")
        expect(a.observe(running: 2) == nil, "more turns are not a new start")
        expect(a.observe(running: 1) == .fewer, "one of two ended")
        expect(a.observe(running: 0) == .finished, "all ended")
        expect(!a.busy, "idle after finish")

        // The host stops answering mid-job: release after the third failed poll.
        _ = a.observe(running: 1)
        expect(a.observe(running: nil) == nil, "one failure is tolerated")
        expect(a.observe(running: 1) == nil, "a good poll resets the count")
        expect(a.observe(running: nil) == nil, "failure 1")
        expect(a.observe(running: nil) == nil, "failure 2")
        expect(a.observe(running: nil) == .lost, "failure 3 releases")
        expect(!a.busy, "idle after lost")
        expect(a.observe(running: nil) == nil, "failures while idle are silent")
        expect(a.observe(running: 1) == .started, "a job after a lost host starts again")

        // Quitting ends every running turn (the host and the engine follow the app): ask first, except
        // on «Riavvia ora», whose new copy is already waiting for this one to go.
        // Audit 2026-11-29: the host or the chat dying mid-session went unseen (the messages went to
        // the hidden setup view). The window watches the host's health line at every poll.
        var link = ServiceWatch()
        expect(link.observe(code: 200) == nil, "healthy stays quiet")
        expect(link.observe(code: 0, refused: true) == nil && link.observe(code: 0, refused: true) == nil, "two missed polls are tolerated (sleep, a busy Mac)")
        expect(link.observe(code: 200) == nil, "an answer resets the count")
        _ = link.observe(code: 0, refused: true); _ = link.observe(code: 0, refused: true)
        expect(link.observe(code: 0, refused: true) == .hostDown && link.alarm == .hostDown, "nothing listening three times: the host is down")
        expect(link.observe(code: 0, refused: true) == nil, "said once, not at every poll")
        expect(link.observe(code: 200) == .back && link.alarm == nil, "the host answers again: back")
        // A host that is alive but slow (a model loading, memory pressure) is never called down: only
        // a refused connection proves nothing listens, and only then may the window restart it.
        expect(link.observe(code: 0) == nil && link.observe(code: 0) == nil && link.observe(code: 0) == .hostSilent, "timeouts: silent, not down")
        expect(link.observe(code: 0, refused: true) == nil && link.observe(code: 0, refused: true) == nil, "a refusal starts its own count")
        expect(link.observe(code: 0, refused: true) == .hostDown, "then it is down")
        expect(link.observe(code: 200) == .back, "back")
        _ = link.observe(code: 0, refused: true); _ = link.observe(code: 0)
        expect(link.observe(code: 0, refused: true) == .hostSilent, "a mixed streak is only silent")
        expect(link.observe(code: 200) == .back, "back")
        expect(link.observe(code: 503) == nil && link.observe(code: 503) == nil, "chat down: two polls tolerated")
        expect(link.observe(code: 503) == .chatDown, "503 three times: the host lives, the chat behind it does not")
        expect(link.observe(code: 200) == .back, "back")
        expect(link.observe(code: 404) == nil && link.observe(code: 500) == nil && link.observe(code: 0) == .hostSilent,
               "any answer that is not the health line counts as the host not answering")
        expect(chatReloadDelay(afterFailures: 1) == 2 && chatReloadDelay(afterFailures: 2) == 4 && chatReloadDelay(afterFailures: 3) == 8
               && chatReloadDelay(afterFailures: 9) == 30, "reloads back off, up to the chat supervisor's 30 s")
        recovery()

        expect(quitNeedsQuestion(runningTurns: 1, relaunching: false), "work running: the quit asks")
        expect(quitNeedsQuestion(runningTurns: 3, relaunching: false), "several turns: the quit asks")
        expect(!quitNeedsQuestion(runningTurns: 0, relaunching: false), "nothing running: no question")
        expect(!quitNeedsQuestion(runningTurns: 2, relaunching: true), "a relaunch does not ask")

        let listed = finishedArcJobs(json(#"{"finished": [{"seq": 1, "chat_id": "c1", "result": "failed"}, {"seq": 2, "chat_id": "c2", "result": "verified"}, {"seq": "x"}]}"#))
        expect(listed == [FinishedArcJob(seq: 1, chatID: "c1", result: "failed"), FinishedArcJob(seq: 2, chatID: "c2", result: "verified")], "jobs parsed, bad rows dropped")
        expect(finishedArcJobs(json(#"{"detail": "Not Found"}"#)) == nil, "rollback host: no list")
        expect(finishedArcJobs(nil) == nil, "no reply")

        let jobs = listed ?? []
        expect(newArcJobs(jobs, after: 0) == (jobs, 2), "all new at first")
        expect(newArcJobs(jobs, after: 1) == ([jobs[1]], 2), "only the newer one")
        expect(newArcJobs(jobs, after: 2) == ([], 2), "nothing new")
        expect(newArcJobs([], after: 5) == ([], 5), "empty list keeps the mark")
        expect(newArcJobs(jobs, after: 9) == (jobs, 2), "restarted host: its list is new")

        expect(validChatID("0f0e0d0c-0b0a-4908-8706-050403020100"), "uuid")
        expect(!validChatID(""), "empty")
        expect(!validChatID("../admin"), "path")
        expect(!validChatID("a?b=c"), "query")
        expect(!validChatID("città"), "non-ascii")

        expect(arcJobNotice("verified", italian: true)?.title == "Progetto verificato", "verified")
        expect(arcJobNotice("reserved", italian: true)?.title == "Consegnato con riserve", "reserved")
        expect(arcJobNotice("delivered", italian: true)?.title == "Progetto consegnato", "delivered")
        expect(arcJobNotice("failed", italian: true)?.title == "Lavoro non riuscito", "failed")
        expect(arcJobNotice("answered", italian: false)?.title == "Arc answered", "answered")
        expect(arcJobNotice("cancelled", italian: true) == nil, "a stop the person made is not announced")
        expect(arcJobNotice("unknown", italian: true) == nil, "unknown result")

        print("ok")
    }

    /// What the window does when the services behind the chat stop (work-swift-app-2: the decisions
    /// lived in AppKit code no test ran). `ServiceRecovery` decides; the window only performs.
    static func recovery() {
        func restarts(_ actions: [ServiceAction]) -> [ServiceRestart] {
            actions.compactMap { if case .restart(let kind) = $0 { return kind }; return nil }
        }
        func shown(_ actions: [ServiceAction]) -> (text: String, button: ServiceButton?, busy: Bool)? {
            for case .show(let text, let button, let busy) in actions { return (text, button, busy) }
            return nil
        }
        let refused = { (r: inout ServiceRecovery) -> [ServiceAction] in
            _ = r.health(code: 0, refused: true); _ = r.health(code: 0, refused: true)
            return r.health(code: 0, refused: true)
        }

        // The host stops: Earendel restarts it by itself, says so, and the chat loads again after.
        var r = ServiceRecovery()
        expect(r.health(code: 200, refused: false).isEmpty, "healthy: nothing to do")
        var acts = refused(&r)
        expect(restarts(acts) == [.services], "nothing listens three times: the services restart by themselves")
        expect(shown(acts)?.busy == true && shown(acts)?.button == nil, "the banner says it is restarting, with a spinner")
        expect(r.health(code: 0, refused: true).isEmpty && r.health(code: 200, refused: false).isEmpty,
               "polls during the restart change nothing (the preparation decides)")
        expect(r.pressed().isEmpty, "no button while it restarts")
        acts = r.restartEnded(ok: true, reason: nil)
        expect(acts.contains(.hide) && acts.contains(.reloadChat(after: 0)), "restarted: the banner goes and the chat loads again")
        expect(r.health(code: 200, refused: false).isEmpty, "then healthy and quiet")

        // It dies again later in the session: restarted by itself again.
        expect(restarts(refused(&r)) == [.services], "a second death restarts by itself too")
        // The restart fails: the reason is shown and Earendel tries again by itself, up to its limit.
        acts = r.restartEnded(ok: false, reason: "La porta 47321 è usata da un altro processo.")
        expect(shown(acts)?.text.contains("La porta 47321 è usata da un altro processo.") == true, "the failure says why: \(acts)")
        expect(shown(acts)?.button == .retry(.services) && shown(acts)?.busy == false, "with Riprova")
        expect(restarts(refused(&r)) == [.services], "the host still down: the second automatic restart")
        _ = r.restartEnded(ok: false, reason: nil)
        expect(restarts(refused(&r)) == [.services], "the third")
        acts = r.restartEnded(ok: false, reason: nil)
        expect(shown(acts)?.text.contains(L("Premi Riprova, o esci e riapri Earendel.")) == true, "after the last it says what to do: \(acts)")
        expect(refused(&r).isEmpty && r.health(code: 0, refused: true).isEmpty, "no endless loop of restarts")
        expect(restarts(r.pressed()) == [.services], "Riprova restarts once more")
        _ = r.restartEnded(ok: false, reason: nil)
        // The host comes back after all (started by hand): back, reloaded.
        acts = r.health(code: 200, refused: false)
        expect(acts.contains(.hide) && acts.contains(.reloadChat(after: 0)), "the host answers again: the banner goes")

        // A host that is alive is never replaced: silent (timeouts) or chat down (503) only reload.
        r = ServiceRecovery()
        _ = r.health(code: 0, refused: false); _ = r.health(code: 0, refused: false)
        acts = r.health(code: 0, refused: false)
        expect(restarts(acts).isEmpty && shown(acts)?.button == .reloadChat, "a silent host is told, never restarted")
        expect(r.pressed() == [.show(L("La chat non risponde. Riprovo."), button: nil, busy: true), .reloadChat(after: 0)],
               "its button only reloads the page")
        acts = r.health(code: 200, refused: false)
        expect(acts == [.hide], "a host that was only slow does not reload the page under the person's work: \(acts)")
        _ = r.health(code: 503, refused: false); _ = r.health(code: 503, refused: false)
        acts = r.health(code: 503, refused: false)
        expect(restarts(acts).isEmpty && shown(acts)?.text == L("La chat non risponde. Earendel la sta riavviando."),
               "a chat that is down is restarted by the host's own supervisor: the window says so")
        expect(r.health(code: 200, refused: false).contains(.reloadChat(after: 0)), "the chat back: reloaded")

        // The engine stops (nothing listens on 11434): only the engine is started again.
        r = ServiceRecovery()
        expect(r.engine(answered: false, refused: true).isEmpty && r.engine(answered: false, refused: true).isEmpty, "two misses tolerated")
        acts = r.engine(answered: false, refused: true)
        expect(restarts(acts) == [.engine] && shown(acts)?.text == L("Il motore dei modelli si è fermato. Lo riavvio…"), "the engine alone: \(acts)")
        acts = r.restartEnded(ok: true, reason: nil)
        expect(acts == [.hide], "engine back: no page reload is needed")
        // An engine busy loading a model answers late: never restarted for that.
        for _ in 0..<5 { expect(r.engine(answered: false, refused: false).isEmpty, "a late engine is not dead") }
        // With the host down, the preparation starts the engine too: no second restart.
        r = ServiceRecovery()
        _ = refused(&r)
        for _ in 0..<3 { expect(r.engine(answered: false, refused: true).isEmpty, "the services' restart covers the engine") }
        _ = r.restartEnded(ok: true, reason: nil)
        // A failed engine restart says why and offers Riprova.
        r = ServiceRecovery()
        for _ in 0..<3 { _ = r.engine(answered: false, refused: true) }
        acts = r.restartEnded(ok: false, reason: "Il motore integrato non risponde.")
        expect(shown(acts)?.text.contains("Il motore integrato non risponde.") == true && shown(acts)?.button == .retry(.engine), "\(acts)")
        expect(restarts(r.pressed()) == [.engine], "Riprova starts the engine again")
        _ = r.restartEnded(ok: true, reason: nil)
        expect(r.engine(answered: true, refused: false).isEmpty, "and it answers")

        // The host was silent while the engine's restart had failed: when the host answers again the
        // banner shows the engine's state again, with its Riprova, instead of nothing.
        r = ServiceRecovery()
        for _ in 0..<3 { _ = r.engine(answered: false, refused: true) }
        _ = r.restartEnded(ok: false, reason: "Il motore integrato non risponde.")
        for _ in 0..<3 { _ = r.health(code: 0, refused: false) }
        acts = r.health(code: 200, refused: false)
        expect(shown(acts)?.text.contains("Il motore integrato non risponde.") == true && shown(acts)?.button == .retry(.engine)
               && !acts.contains(.hide), "the engine's failure is shown again: \(acts)")

        // Failed page loads: reloaded with a back-off; after the fourth the person gets the button.
        r = ServiceRecovery()
        expect(r.pageFailed(cancelled: true).isEmpty, "a cancelled load is not a failure")
        expect(r.pageFailed(cancelled: false).contains(.reloadChat(after: 2)), "first: again in 2 s")
        expect(r.pageFailed(cancelled: false).contains(.reloadChat(after: 4)), "second: 4 s")
        expect(r.pageFailed(cancelled: false).contains(.reloadChat(after: 8)), "third: 8 s")
        acts = r.pageFailed(cancelled: false)
        expect(shown(acts)?.button == .reloadChat && !acts.contains { if case .reloadChat = $0 { return true }; return false }, "fourth: the button")
        expect(r.pageLoaded() == [.hide], "a page that loads clears it")

        // Quitting stops the host on purpose: nothing restarts it.
        r = ServiceRecovery()
        r.quit()
        expect(refused(&r).isEmpty && r.engine(answered: false, refused: true).isEmpty, "quitting: no restart")

        var q = ServiceRecovery()
        expect(q.answering, "healthy: Quick Entry may send")
        _ = q.health(code: 503, refused: false); _ = q.health(code: 503, refused: false); _ = q.health(code: 503, refused: false)
        expect(!q.answering, "chat down: Quick Entry waits and says why")
        q = ServiceRecovery()
        _ = q.health(code: 0, refused: true); _ = q.health(code: 0, refused: true); _ = q.health(code: 0, refused: true)
        expect(!q.answering && q.restarting == .services, "restarting: not answering")

        // After a preparation that succeeded, the chat is checked by its real state, not one 3 s answer.
        expect(chatProbeStep(code: 200, refused: false, elapsed: 0) == .up, "answers: up")
        expect(chatProbeStep(code: 0, refused: true, elapsed: 0) == .down, "nothing listens: down at once")
        expect(chatProbeStep(code: 503, refused: false, elapsed: 20) == .again, "the chat being restarted by the host: wait")
        expect(chatProbeStep(code: 0, refused: false, elapsed: 50) == .again, "a slow answer: wait")
        expect(chatProbeStep(code: 503, refused: false, elapsed: 61) == .down, "longer than two of the chat supervisor's restarts: down")

        // The preparation's failure line (setup-runner's EARENDEL_SETUP with phase error) is the reason.
        expect(preparationFailure(#"EARENDEL_SETUP {"stage": "chat", "phase": "error", "message": "La chat non si è aperta: premi Riprova.", "detail": ""}"#)
               == "La chat non si è aperta: premi Riprova.", "the failure's message")
        expect(preparationFailure(#"EARENDEL_SETUP {"stage": "models", "phase": "error", "message": "Preparazione interrotta.", "detail": "Spazio esaurito."}"#)
               == "Spazio esaurito.", "the detail when there is one")
        expect(preparationFailure(#"EARENDEL_SETUP {"stage": "chat", "phase": "active", "message": "Avvio la chat."}"#) == nil, "progress is not a failure")
        expect(preparationFailure("EARENDEL_HEARTBEAT {}") == nil && preparationFailure("not json") == nil, "other lines")
    }
}
