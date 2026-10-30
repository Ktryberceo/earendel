import Cocoa

/// Layout check of the first-start screen (tests/test_setup_screen.py compiles and runs it): at the
/// minimum, default and full-screen window sizes, and with a long error and the technical details
/// open, the logo, wordmark, tagline, steps, download and bottom bar never intersect and keep the
/// snapshot's spacing. Windows are laid out, never shown; the sky is the static fallback.
/// `SetupLayoutCheck <dir>` also writes a PNG of each case into <dir>.
@main
enum SetupLayoutCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    static func line(_ json: String) -> String { "EARENDEL_SETUP " + json }
    static let downloading = "EARENDEL_MODEL " + #"{"stage": "models", "phase": "downloading", "message": "Scarico Arc Light…", "detail": "", "percent": 48.9, "model": "qwen3.5:9b", "label": "Arc Light", "done_bytes": 3200000000, "total_bytes": 6550000000}"#
    static let longError = line(#"{"stage": "models", "phase": "error", "message": "Preparazione dei modelli interrotta.", "detail": "Download di Arc Light non riuscito: registry non raggiungibile (timeout). Controlla la connessione a internet e premi Riprova: i dati già scaricati vengono riutilizzati e il download riprende dal punto in cui si era fermato, senza ricominciare da capo.", "percent": null}"#)

    static func render(_ view: NSView, to url: URL) {
        guard let rep = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return }
        view.cacheDisplay(in: view.bounds, to: rep)
        try? rep.representation(using: .png, properties: [:])?.write(to: url)
    }

    static func main() {
        _ = NSApplication.shared
        let suite = "earendel-setup-layout-check-\(getpid())"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let output = CommandLine.arguments.dropFirst().first.map { URL(fileURLWithPath: $0) }

        let cases: [(String, NSSize, Bool)] = [
            ("minima", NSSize(width: 760, height: 650), false),
            ("predefinita", NSSize(width: 1100, height: 760), false),
            ("schermo-intero", NSSize(width: 1728, height: 1117), false),
            ("minima-errore-dettagli", NSSize(width: 760, height: 650), true),
            ("predefinita-errore-dettagli", NSSize(width: 1100, height: 760), true),
        ]
        for (name, size, failing) in cases {
            let view = SetupView(rendering: false, defaults: defaults)
            view.receive(line(#"{"stage": "ollama", "phase": "active", "message": "Preparo il motore."}"#))
            view.receive(downloading)
            if failing {
                view.receive(longError)
                view.appendDetail("EARENDEL_STAGE models Scarico Arc Light")
                let disclosure = view.descendants.compactMap { $0 as? NSButton }.first { $0.title == "Dettagli tecnici" }
                disclosure?.performClick(nil)
            }
            let window = NSWindow(contentRect: NSRect(origin: .zero, size: size),
                                  styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
            WindowChrome.apply(window)
            window.contentView = view
            view.layoutSubtreeIfNeeded()
            let page = view.scroll.documentView!
            func frame(_ v: NSView) -> NSRect { v.convert(v.bounds, to: page) }

            expect(view.bounds.size == window.frame.size, "\(name): the screen fills the window: \(view.bounds.size) in \(window.frame.size)")
            let ambiguous = view.descendants.filter { $0.hasAmbiguousLayout && !"\(type(of: $0))".hasPrefix("_") }
            expect(ambiguous.isEmpty, "\(name): ambiguous layout in \(ambiguous.map { "\(type(of: $0)) \($0.frame)" })")
            let identity: [(String, NSView)] = [("logo", view.symbol), ("wordmark", view.wordmark), ("tagline", view.tagline!)]
            let blocks: [(String, NSView)] = identity + view.stepRows.enumerated().map { ("step \($0.offset + 1)", $0.element) }
                + [("download", view.download!), ("bottom bar", view.bottomBar!)]
            for (i, a) in blocks.enumerated() {
                let fa = frame(a.1)
                expect(fa.width > 0 && fa.height > 0, "\(name): \(a.0) has a size")
                expect(page.bounds.contains(fa), "\(name): \(a.0) inside the page: \(fa) in \(page.bounds)")
                for b in blocks[(i + 1)...] where !(a.0 == "logo" && b.0 == "wordmark") {
                    expect(!fa.intersects(frame(b.1)), "\(name): \(a.0) \(fa) overlaps \(b.0) \(frame(b.1))")
                }
            }
            // The snapshot's column (page is flipped: y grows downwards).
            let tagline = frame(view.tagline), firstStep = frame(view.stepRows[0]), download = frame(view.download)
            let bottom = frame(view.bottomBar), logo = frame(view.symbol)
            expect(abs(tagline.minY - logo.maxY - 14) <= 3, "\(name): 14 pt between brand and tagline (\(tagline.minY - logo.maxY))")
            expect(firstStep.minY - tagline.maxY >= 60 - 1, "\(name): 60 pt between tagline and steps (\(firstStep.minY - tagline.maxY))")
            expect(abs(download.minY - firstStep.minY) <= 2, "\(name): steps and download start together")
            let mainBottom = max(frame(view.stepRows.last!).maxY, download.maxY)
            expect(bottom.minY - mainBottom >= 52 - 1, "\(name): 52 pt above the bottom bar (\(bottom.minY - mainBottom))")
            let rows = view.stepRows.map(frame)
            for (upper, lower) in zip(rows, rows.dropFirst()) {
                expect(abs(lower.minY - upper.maxY - 29) <= 1, "\(name): 29 pt between steps (\(lower.minY - upper.maxY))")
            }
            expect(abs(logo.minY - min(120, max(58, (view.bounds.height * 0.095).rounded()))) <= 1,
                   "\(name): top padding clamp(58, 9.5vh, 120): \(logo.minY)")
            let pageNeeded = bottom.maxY + 35
            expect(page.bounds.height >= pageNeeded - 0.5, "\(name): the page holds the whole column (\(page.bounds.height) < \(pageNeeded))")
            // Nothing slides under the title bar: the scroll area starts at the safe area.
            let clip = view.scroll.contentView.convert(view.scroll.contentView.bounds, to: nil)
            expect(abs(clip.maxY - window.contentLayoutRect.maxY) < 0.5, "\(name): the column scrolls below the title bar")
            if let output { render(view, to: output.appendingPathComponent("setup-\(name)-\(Int(size.width))x\(Int(size.height)).png")) }
        }
        print("PASS")
    }
}

extension NSView {
    var descendants: [NSView] { subviews + subviews.flatMap(\.descendants) }
}
