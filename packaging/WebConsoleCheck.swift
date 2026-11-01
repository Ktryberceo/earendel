import Cocoa
import WebKit

/// Checks of the previews' console (WebConsoleView in DeveloperWindow.swift; tests/test_web_console.py
/// compiles and runs it): a page in a WKWebView that is never shown logs at every level, throws and
/// rejects a promise, and the console lists each line with its level. No network: the page is a string,
/// given an http origin as the previews have (with none, WebKit reports an uncaught error only as
/// "Script error.").
@main
enum WebConsoleCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    static func main() {
        _ = NSApplication.shared
        let console = WebConsoleView(frame: NSRect(x: 0, y: 0, width: 600, height: 160))
        expect(console.counts.stringValue == "nessun messaggio", "empty: \(console.counts.stringValue)")
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        configuration.userContentController = WKUserContentController()
        console.attach(to: configuration.userContentController)
        let page = WKWebView(frame: NSRect(x: 0, y: 0, width: 400, height: 300), configuration: configuration)
        page.loadHTMLString("""
        <!doctype html><title>t</title><script>
        console.log('uno', {n: 1});
        console.info('due');
        console.warn('tre');
        console.error(new TypeError('quattro'));
        Promise.reject('cinque');
        setTimeout(() => { throw new Error('sei'); }, 0);
        setTimeout(() => console.debug('fine'), 50);
        </script>
        """, baseURL: URL(string: "http://127.0.0.1:9/"))
        let deadline = Date().addingTimeInterval(20)
        while Date() < deadline && !console.entries.contains(where: { $0.text == "fine" }) {
            RunLoop.main.run(until: Date().addingTimeInterval(0.05))
        }
        let lines = console.entries.map { "\($0.prefix) \($0.text)" }
        for expected in ["log uno {\"n\":1}", "info due", "avviso tre", "errore TypeError: quattro", "errore promessa rifiutata: cinque", "debug fine"] {
            expect(lines.contains(expected), "\(expected) in \(lines)")
        }
        expect(lines.contains { $0.hasPrefix("errore") && $0.contains("sei") }, "an uncaught error: \(lines)")
        expect(console.counts.stringValue.hasPrefix("3 errori · 1 avvisi"), console.counts.stringValue)
        expect(console.text.string.contains("[avviso] tre"), console.text.string)

        // Bounded: the newest lines stay.
        for i in 0..<(WebConsoleView.limit + 20) { console.append(WebConsoleEntry(level: "log", text: "riga \(i)")) }
        expect(console.entries.count == WebConsoleView.limit && console.entries.last?.text == "riga \(WebConsoleView.limit + 19)", "bounded")
        expect(WebConsoleEntry(level: "<script>", text: "x").level == "log", "unknown levels are plain log lines")
        console.clear.performClick(nil)
        expect(console.entries.isEmpty && console.counts.stringValue == "nessun messaggio", "Pulisci")
        // Verifica Earendel refreshes once a second only while its window is open (final26).
        let verification = VerificationWindow()
        expect(!verification.ticking, "no refresh before the window opens")
        verification.show(token: "", windowID: "check")
        expect(verification.ticking, "the open window refreshes")
        verification.close()
        expect(!verification.ticking, "closing the window stops the refresh")
        verification.show(token: "", windowID: "check")
        expect(verification.ticking, "reopening starts it again")
        verification.close()
        print("PASS")
    }
}
