import Cocoa

/// «Riavvia ora» (Impostazioni › Generale › Lingua): Earendel quits and opens again.
/// An app opened by LaunchServices runs as its own launchd job, and when its process exits launchd
/// ends what is left in that job: a waiter started as a child (`Process`) died with the app and the
/// new copy never opened (live final27f, 129 s without Earendel). So the new copy is asked of
/// LaunchServices first, as a job of its own, with this copy's pid in its arguments; this copy then
/// quits, and the new one waits for that pid to be gone before it opens its window, instead of
/// handing the focus back to it (focusExistingCopy).
enum Relaunch {
    static let argument = "--earendel-relaunched-from"
    /// True once «Riavvia ora» quits this copy: the quit then asks nothing (applicationShouldTerminate),
    /// because the new copy is already waiting for this one to go.
    static var underway = false

    /// The pid of the copy that asked for this one, nil for an ordinary launch.
    static func predecessor(_ arguments: [String] = CommandLine.arguments) -> pid_t? {
        guard let at = arguments.firstIndex(of: argument), at + 1 < arguments.count,
              let pid = Int32(arguments[at + 1]), pid > 1 else { return nil }
        return pid
    }

    static func alive(_ pid: pid_t) -> Bool {
        kill(pid, 0) == 0 || errno == EPERM
    }

    /// Runs `then` once `pid` has gone, or after `timeout` (the quit of the old copy waits up to 40 s
    /// for the host to stop its work); `then` gets whether it is gone.
    static func afterExit(of pid: pid_t, timeout: TimeInterval = 60, every: TimeInterval = 0.2,
                          alive: @escaping (pid_t) -> Bool = alive, then: @escaping (Bool) -> Void) {
        let deadline = Date().addingTimeInterval(timeout)
        func check() {
            if !alive(pid) { return then(true) }
            if Date() >= deadline { return then(false) }
            DispatchQueue.main.asyncAfter(deadline: .now() + every, execute: check)
        }
        check()
    }

    /// The configuration of the new copy: a new instance, told who it waits for.
    static func configuration(me: pid_t) -> NSWorkspace.OpenConfiguration {
        let configuration = NSWorkspace.OpenConfiguration()
        configuration.createsNewApplicationInstance = true
        configuration.activates = true
        configuration.arguments = [argument, String(me)]
        return configuration
    }

    /// Runs `work` on the main thread from the run loop, in the modes AppKit waits in during a quit
    /// (.terminateLater) or a modal, never inside a main-queue block: the main queue is serial, so a
    /// block that waits for another main-queue block waits forever (live final27g).
    static func onMain(_ work: @escaping () -> Void) {
        RunLoop.main.perform(inModes: [.default, .modalPanel, .eventTracking], block: work)
        CFRunLoopWakeUp(CFRunLoopGetMain())
    }

    /// Asks LaunchServices for the new copy, then quits this one; nothing quits when it refuses.
    static func start(bundle: URL = Bundle.main.bundleURL,
                      me: pid_t = ProcessInfo.processInfo.processIdentifier,
                      open: (URL, NSWorkspace.OpenConfiguration, @escaping (Error?) -> Void) -> Void = { url, configuration, done in
                          NSWorkspace.shared.openApplication(at: url, configuration: configuration) { _, error in done(error) }
                      },
                      quit: @escaping () -> Void = { NSApp.terminate(nil) },
                      failed: @escaping (Error) -> Void = { _ in }) {
        // The answer comes on another queue; the quit starts from the run loop (onMain), so the
        // reply applicationShouldTerminate sends later can still reach the main thread.
        open(bundle, configuration(me: me)) { error in
            onMain {
                if let error { failed(error) } else { underway = true; quit() }
            }
        }
    }
}
