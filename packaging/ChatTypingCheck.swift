import Cocoa
import WebKit

/// The chat's composer keeps what a person types (ChatTyping.swift). Keys are typed into a
/// textarea of a real WKWebView, as the composer gets them: `--help` and straight quotes must
/// arrive unchanged. Before the fix macOS's smart dashes and quotes made `—help “x” ‘y’`.
final class Typist: NSObject, WKNavigationDelegate {
    let view: WKWebView
    let window: NSWindow
    let text = "cargo run -- --help \"x\" 'y' end "
    init(_ view: WKWebView, _ window: NSWindow) { self.view = view; self.window = window }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        window.makeFirstResponder(view)
        view.evaluateJavaScript("document.getElementById('composer').focus()") { _, _ in
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { self.type(Array(self.text)) }
        }
    }

    func type(_ rest: [Character]) {
        guard let first = rest.first else {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.8) {
                self.view.evaluateJavaScript("document.getElementById('composer').value") { value, _ in
                    let typed = value as? String ?? ""
                    let want = String(self.text.dropLast())
                    if typed.trimmingCharacters(in: .whitespaces) == want {
                        print("PASS")
                        exit(0)
                    }
                    print("FAIL typed \(want) and the composer holds \(typed)")
                    exit(1)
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
        view.loadHTMLString("<textarea id=composer></textarea>", baseURL: nil)
        DispatchQueue.main.asyncAfter(deadline: .now() + 30) { print("FAIL timeout"); exit(1) }
        withExtendedLifetime(typist) { app.run() }
    }
}
