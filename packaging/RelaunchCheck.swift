import Cocoa

/// «Riavvia ora» (Relaunch.swift): the new copy is asked of LaunchServices as a new instance that
/// knows which pid to wait for; this copy quits only once it was accepted; the new copy waits for
/// the old pid to be gone. Nothing is launched: `open` and `quit` are stubs.
@main
enum RelaunchCheck {
    static var failed = false

    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            failed = true
            FileHandle.standardError.write(Data(("FAIL: " + message + "\n").utf8))
        }
    }

    static func main() {
        _ = NSApplication.shared
        expect(Relaunch.predecessor(["Earendel", Relaunch.argument, "4242"]) == 4242, "the old pid from the arguments")
        expect(Relaunch.predecessor(["Earendel"]) == nil && Relaunch.predecessor(["Earendel", Relaunch.argument]) == nil
               && Relaunch.predecessor(["Earendel", Relaunch.argument, "1"]) == nil, "an ordinary launch")

        // Accepted: one new instance, told this pid, and only then the quit.
        var opened: [(URL, NSWorkspace.OpenConfiguration)] = []
        var quits = 0
        var answer: ((Error?) -> Void)?
        Relaunch.start(bundle: URL(fileURLWithPath: "/Applications/Earendel.app"), me: 777,
                       open: { url, configuration, done in opened.append((url, configuration)); answer = done },
                       quit: { quits += 1 })
        expect(opened.count == 1 && quits == 0, "nothing quits before LaunchServices answers")
        let configuration = opened.first?.1
        expect(configuration?.createsNewApplicationInstance == true, "a new instance, not the running one")
        expect(configuration?.arguments == [Relaunch.argument, "777"], "the new copy knows whom to wait for")
        answer?(nil)
        RunLoop.main.run(until: Date().addingTimeInterval(0.1))
        expect(quits == 1, "accepted: this copy quits")

        // The quit must be able to finish (live final27g: the old copy hung in terminate). With
        // .terminateLater AppKit waits in a nested run loop for the reply. Even a reply sent the
        // plain way (DispatchQueue.main.async) must arrive: the quit may not start inside a
        // main-queue block, which would hold the serial main queue for the whole wait.
        var replied: Bool?
        Relaunch.start(open: { _, _, done in done(nil) }, quit: {
            var arrived = false
            DispatchQueue.main.async { arrived = true }
            let deadline = Date().addingTimeInterval(1)
            while !arrived && Date() < deadline {
                RunLoop.current.run(mode: .modalPanel, before: Date().addingTimeInterval(0.05))
            }
            replied = arrived
        })
        RunLoop.main.run(until: Date().addingTimeInterval(1.5))
        expect(replied == true, "the quit gets its reply: \(String(describing: replied))")

        // Refused: this copy stays and says so.
        var refused = false
        quits = 0
        Relaunch.start(open: { _, _, done in done(NSError(domain: "LS", code: 1)) }, quit: { quits += 1 }, failed: { _ in refused = true })
        RunLoop.main.run(until: Date().addingTimeInterval(0.1))
        expect(quits == 0 && refused, "refused: no quit")

        // The new copy waits for a real process to end, then opens.
        let sleeper = Process()
        sleeper.executableURL = URL(fileURLWithPath: "/bin/sleep")
        sleeper.arguments = ["30"]
        try? sleeper.run()
        let pid = sleeper.processIdentifier
        var gone: Bool?
        Relaunch.afterExit(of: pid, timeout: 10, every: 0.05) { gone = $0 }
        RunLoop.main.run(until: Date().addingTimeInterval(0.3))
        expect(gone == nil && Relaunch.alive(pid), "waits while the old copy runs")
        sleeper.terminate()
        sleeper.waitUntilExit()
        RunLoop.main.run(until: Date().addingTimeInterval(0.5))
        expect(gone == true, "opens once it has gone")

        var late: Bool?
        Relaunch.afterExit(of: 4242, timeout: 0.2, every: 0.05, alive: { _ in true }) { late = $0 }
        RunLoop.main.run(until: Date().addingTimeInterval(0.6))
        expect(late == false, "after the timeout it goes on (focusExistingCopy then decides)")

        if failed { exit(1) }
        print("PASS")
    }
}
