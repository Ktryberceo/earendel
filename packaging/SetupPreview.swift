// Development-only executable; never included in the release application.
import Cocoa

@main final class Preview: NSObject, NSApplicationDelegate {
    var window: NSWindow!
    let view = SetupView(frame: .zero)
    var timer: Timer?
    static func main() {
        let app = NSApplication.shared
        let delegate = Preview(); app.delegate = delegate; app.run()
    }
    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1100, height: 760),
                          styleMask: [.titled, .closable, .resizable, .miniaturizable], backing: .buffered, defer: false)
        window.appearance = NSAppearance(named: .darkAqua)
        window.title = "Earendel · anteprima preparazione"
        window.minSize = NSSize(width: 760, height: 650)
        window.contentView = view; window.center(); window.makeKeyAndOrderFront(nil)
        view.onRetry = { [weak self] in self?.play() }
        if let fixture = Bundle.main.url(forResource: "PreviewScenario", withExtension: "sh") {
            view.onRetry = { [weak self] in self?.runFixture(fixture) }
            runFixture(fixture)
        } else { play() }
        NSApp.activate(ignoringOtherApps: true)
    }
    func runFixture(_ script: URL) {
        view.reset()
        guard let resources = Bundle.main.resourceURL else { return }
        DispatchQueue.global().async {
            let process = Process()
            process.executableURL = resources.appendingPathComponent("python3")
            process.arguments = ["-I", "-B", resources.appendingPathComponent("setup-runner.py").path, script.path]
            process.environment = ProcessInfo.processInfo.environment.merging([
                "PYTHONDONTWRITEBYTECODE": "1", "EARENDEL_APP_VERSION": "diagnostic-preview",
                "EARENDEL_DIAGNOSTIC_ROOT": resources.appendingPathComponent("diagnostics").path,
                "EARENDEL_DIAGNOSTIC_EXPORT_DIR": resources.appendingPathComponent("exports").path
            ]) { _, new in new }
            let pipe = Pipe(); process.standardOutput = pipe; process.standardError = pipe
            do {
                try process.run()
                var pending = Data()
                while true {
                    let data = pipe.fileHandleForReading.availableData
                    if data.isEmpty { break }
                    pending.append(data)
                    while let end = pending.firstIndex(of: 10) {
                        let line = String(decoding: pending[..<end], as: UTF8.self)
                        pending.removeSubrange(...end)
                        DispatchQueue.main.async { self.view.receive(line) }
                    }
                }
                process.waitUntilExit()
                if process.terminationStatus != 0 { DispatchQueue.main.async { self.view.fail() } }
            } catch { DispatchQueue.main.async { self.view.fail() } }
        }
    }
    func play() {
        view.reset(); timer?.invalidate()
        var count = 0
        timer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] timer in
            guard let self else { return }
            count += 1
            self.view.heartbeat(elapsed: count, quiet: 0)
            if count == 1 { self.view.apply(["stage": "docker", "message": "Preparo i servizi locali."]) }
            if count == 3 { self.view.apply(["stage": "ollama", "message": "Scarico il motore AI.", "detail": "Ollama · 320 MB / 680 MB · 12,4 MB/s", "percent": 47.0]) }
            if count == 15 {
                self.view.apply(["stage": "models", "message": "Scarico Arc Medium…", "detail": "Parte corrente: 8,24 / 17,74 GB · anteprima dei dati", "percent": 46.4])
            }
            if count == 40 {
                self.view.apply(["stage": "models", "message": "Carico Arc Light in memoria…", "detail": "Il download è terminato. Preparo il modello per la prima risposta."])
            }
            if count == 65 {
                self.view.appendDetail("Anteprima di un errore di installazione. Il rapporto reale viene creato da setup-runner.py.")
                self.view.fail(); timer.invalidate()
            }
        }
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}
