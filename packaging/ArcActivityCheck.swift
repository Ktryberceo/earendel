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
}
