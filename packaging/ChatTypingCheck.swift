import Cocoa
import WebKit

/// The chat's composer keeps what a person types (ChatTyping.swift). Keys are typed into a real
/// WKWebView, into a textarea and into a contenteditable editor (Open WebUI's composer is TipTap):
/// `--help` and straight quotes must arrive unchanged. Before the fix macOS's smart dashes and
/// quotes made `—help “x” ‘y’` in both.
final class Typist: NSObject, WKNavigationDelegate {
    let view: WKWebView
    let window: NSWindow
    let text = "cargo run -- --help \"x\" 'y' end "
    /// Each field and how its text is read.
    var fields = [("plain", "value"), ("editor", "innerText")]
    var failed = false
    init(_ view: WKWebView, _ window: NSWindow) { self.view = view; self.window = window }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        window.makeFirstResponder(view)
        nextField()
    }

    func nextField() {
        guard let field = fields.first else {
            print(failed ? "FAIL" : "PASS")
            exit(failed ? 1 : 0)
        }
        view.evaluateJavaScript("document.getElementById('\(field.0)').focus()") { _, _ in
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { self.type(Array(self.text)) }
        }
    }

    func type(_ rest: [Character]) {
        guard let first = rest.first else {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.8) {
                let (id, property) = self.fields.removeFirst()
                self.view.evaluateJavaScript("document.getElementById('\(id)').\(property)") { value, _ in
                    let typed = (value as? String ?? "").replacingOccurrences(of: "\u{a0}", with: " ")
                    let want = String(self.text.dropLast())
                    if typed.trimmingCharacters(in: .whitespacesAndNewlines) != want {
                        print("\(id): typed \(want) and the field holds \(typed)")
                        self.failed = true
                    }
                    self.nextField()
                }
            }
            return
        }
        let key = String(first)
        for kind in [NSEvent.EventType.keyDown, .keyUp] {
            guard let event = NSEvent.keyEvent(with: kind, location: .zero, modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime,
                                               windowNumber: window.windowNumber, context: nil, characters: key,
                                               charactersIgnoringModifiers: key, isARepeat: false, keyCode: 0) else { continue }
            if kind == .keyDown { view.keyDown(with: event) } else { view.keyUp(with: event) }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.04) { self.type(Array(rest.dropFirst())) }
    }
}

@main
enum ChatTypingCheck {
    static func main() {
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)
        // What AppDelegate.main does before any web view exists.
        ChatTyping.typeAsWritten()
        let window = NSWindow(contentRect: NSRect(x: -4000, y: 0, width: 480, height: 200), styleMask: [.titled], backing: .buffered, defer: false)
        let view = WKWebView(frame: window.contentView!.bounds, configuration: WKWebViewConfiguration())
        window.contentView!.addSubview(view)
        window.orderFrontRegardless()
        let typist = Typist(view, window)
        view.navigationDelegate = typist
        view.loadHTMLString("<textarea id=plain></textarea><div id=editor contenteditable=true style='min-height:40px'></div>", baseURL: nil)
        DispatchQueue.main.asyncAfter(deadline: .now() + 30) { print("FAIL timeout"); exit(1) }
        withExtendedLifetime(typist) { app.run() }
    }
}
