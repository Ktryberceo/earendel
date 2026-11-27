import Cocoa
import WebKit

/// Checks of the chat's browser (ChatBrowser.swift; tests/test_chat_browser.py compiles and runs it):
/// which page a finished job's chat opens, and that the view runs a page's scripts and starts its
/// Web Audio with no click, from a real 127.0.0.1 server as the host's snapshot is served.
@main
enum ChatBrowserCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    static func main() {
        // A chat that was working and is now idle or unread finished; asking, or still working, not.
        expect(chatsThatFinished(before: nil, now: ["a": "idle"]).isEmpty, "the first read starts nothing")
        expect(chatsThatFinished(before: ["a": "working", "b": "working", "c": "idle", "d": "working", "e": "working"],
                                 now: ["a": "unread", "b": "needs_input", "c": "idle", "d": "working", "e": "done"]) == ["a", "e"], "only the finished jobs' chats")
        // Live on dist-fix-prova-a8d84faa: the chat on screen reads `done` when its job delivers (it is seen).
        let id = { (n: Int) in String(repeating: String(n), count: 32) }
        let rows: [[String: Any]] = [
            ["id": id(1), "name": "app.js", "relative": "app.js", "kind": "file", "chat_id": "c1", "delivered_at": 200],
            ["id": id(2), "name": "help.html", "relative": "docs/help.html", "kind": "web", "chat_id": "c1", "delivered_at": 200],
            ["id": id(3), "name": "index.html", "relative": "index.html", "kind": "web", "chat_id": "c1", "delivered_at": 200],
            ["id": id(4), "name": "index.html", "relative": "index.html", "kind": "web", "chat_id": "c1", "delivered_at": 90],
            ["id": id(5), "name": "index.html", "relative": "index.html", "kind": "web", "chat_id": "c2", "delivered_at": 300],
        ]
        expect(deliveredWebPage(rows, chat: "c1", since: 150)?.id == id(3), "the new delivery's index.html")
        expect(deliveredWebPage(rows, chat: "c1", since: 250) == nil, "nothing delivered since the job started")
        expect(deliveredWebPage(rows.filter { ($0["name"] as? String) != "index.html" }, chat: "c1", since: 150)?.id == id(2), "another page when there is no index.html")
        expect(deliveredWebPage(rows, chat: "c3", since: 0) == nil, "another chat's page never opens")

        // The view runs a page as a browser does: a script, and Web Audio started without a click.
        _ = NSApplication.shared
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("chat-browser-check-\(getpid())")
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try! """
        <!doctype html><title>start</title><script>
        const ctx = new AudioContext();
        const tone = ctx.createOscillator(); const quiet = ctx.createGain(); quiet.gain.value = 0;
        tone.connect(quiet); quiet.connect(ctx.destination); tone.start();
        setTimeout(() => { document.title = 'ran:' + ctx.state; }, 600);
        </script>
        """.write(to: folder.appendingPathComponent("index.html"), atomically: true, encoding: .utf8)
        let port = 47000 + Int(getpid() % 900)
        let server = Process()
        server.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        server.arguments = ["-m", "http.server", String(port), "--bind", "127.0.0.1", "--directory", folder.path]
        server.standardOutput = FileHandle.nullDevice
        server.standardError = FileHandle.nullDevice
        try! server.run()
        defer { server.terminate() }
        let window = NSWindow(contentRect: NSRect(x: -3000, y: -3000, width: 900, height: 600), styleMask: [.borderless], backing: .buffered, defer: false)
        let root = NSView(frame: window.contentRect(forFrameRect: window.frame))
        window.contentView = root
        let chat = NSView()
        chat.translatesAutoresizingMaskIntoConstraints = false
        root.addSubview(chat)
        NSLayoutConstraint.activate([chat.leadingAnchor.constraint(equalTo: root.leadingAnchor), chat.trailingAnchor.constraint(equalTo: root.trailingAnchor),
                                     chat.topAnchor.constraint(equalTo: root.topAnchor), chat.bottomAnchor.constraint(equalTo: root.bottomAnchor)])
        let browser = attachChatBrowser(root: root, over: chat)
        window.orderFrontRegardless()
        expect(browser.isHidden, "hidden until a page is delivered")
        var closed = false
        browser.onClose = { closed = true }
        Thread.sleep(forTimeInterval: 0.5)
        browser.open(URL(string: "http://127.0.0.1:\(port)/index.html")!, name: "index.html")
        expect(!browser.isHidden && browser.title.stringValue == "index.html", "shown with its name")
        let deadline = Date().addingTimeInterval(20)
        var seen = ""
        while Date() < deadline && !seen.hasPrefix("ran:") {
            RunLoop.main.run(until: Date().addingTimeInterval(0.1))
            seen = browser.page.title ?? ""
        }
        expect(seen == "ran:running", "the script ran and its sound started without a click: \(seen)")
        root.layoutSubtreeIfNeeded()
        expect(abs(browser.frame.width - 450) < 1 && browser.frame.maxX == root.bounds.maxX, "the chat's right half: \(browser.frame)")
        let buttons = browser.subviews.compactMap { $0 as? NSButton }
        expect(buttons.count == 1 && buttons[0].identifier?.rawValue == "chat-browser-close", "a ✕ and no play or run button: \(buttons)")
        browser.close.performClick(nil)
        expect(browser.isHidden && closed, "the ✕ closes it and lets the server stop")
        print("ok")
    }
}
