import Cocoa
import CommonCrypto
import SQLite3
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
        // work-swift-app-2: six reads 2 s apart, a slow or failed read spending one: a busy host lost the
        // page. Only an answer without the page counts; an unanswered read is tried again, backing off.
        expect(deliveredPageStep(answered: true, found: true, answersLeft: 1, failures: 0) == .open, "found: open it")
        expect(deliveredPageStep(answered: true, found: false, answersLeft: 6, failures: 0) == .again(after: 2, answersLeft: 5), "an answer without it: again in 2 s")
        expect(deliveredPageStep(answered: true, found: false, answersLeft: 1, failures: 0) == .stop, "the host said six times there is none: stop")
        expect(deliveredPageStep(answered: false, found: false, answersLeft: 1, failures: 1) == .again(after: 2, answersLeft: 1), "unanswered: again, not counted")
        expect(deliveredPageStep(answered: false, found: false, answersLeft: 1, failures: 3) == .again(after: 8, answersLeft: 1), "backing off")
        expect(deliveredPageStep(answered: false, found: false, answersLeft: 1, failures: 20) == .again(after: 30, answersLeft: 1), "up to 30 s")
        expect(deliveredPageAnswered(code: 401) && deliveredPageAnswered(code: 200) && !deliveredPageAnswered(code: 0),
               "any HTTP answer counts against the six (a refused login is not retried for ever); no answer does not")
        expect(deliveredWebPage(rows.filter { ($0["name"] as? String) != "index.html" }, chat: "c1", since: 150)?.id == id(2), "another page when there is no index.html")
        expect(deliveredWebPage(rows, chat: "c3", since: 0) == nil, "another chat's page never opens")

        // The address bar: a URL as typed, a host made https, words searched.
        expect(browserURL("http://127.0.0.1:8000/x")?.absoluteString == "http://127.0.0.1:8000/x", "a URL as typed")
        expect(browserURL("github.com")?.absoluteString == "https://github.com", "a host gets https")
        expect(browserURL("localhost:3000")?.absoluteString == "http://localhost:3000", "localhost stays http")
        expect(browserURL("web audio api")?.host == "duckduckgo.com", "words are a search")

        // Chromium's cookies: a database as Chrome writes it (version 24, value encrypted with the
        // Safe Storage key, the host's SHA-256 first), read back and filtered by site. No real cookie.
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("chat-browser-check-\(UUID().uuidString)")
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        let key = chromiumCookieKey(password: "test-safe-storage")
        expect(key.count == 16 && key != chromiumCookieKey(password: "other"), "a 16-byte key from the password")
        func sealed(_ value: String, host: String) -> Data {
            var digest = [UInt8](repeating: 0, count: 32)
            let bytes = Array(host.utf8)
            CC_SHA256(bytes, CC_LONG(bytes.count), &digest)
            return Data("v10".utf8) + chromiumAES(Data(digest) + Data(value.utf8), key: key, encrypt: true)!
        }
        let database = folder.appendingPathComponent("Cookies")
        var db: OpaquePointer?
        expect(sqlite3_open(database.path, &db) == SQLITE_OK, "fixture database")
        sqlite3_exec(db, "CREATE TABLE meta (key TEXT, value TEXT); INSERT INTO meta VALUES ('version', '24');" +
                     "CREATE TABLE cookies (host_key TEXT, name TEXT, value TEXT, encrypted_value BLOB, path TEXT, expires_utc INTEGER, is_secure INTEGER, is_httponly INTEGER);", nil, nil, nil)
        let future = Int64((Date().timeIntervalSince1970 + 86400 + 11_644_473_600) * 1_000_000)
        let past = Int64((Date().timeIntervalSince1970 - 86400 + 11_644_473_600) * 1_000_000)
        for (host, name, value, expires) in [("127.0.0.1", "session", "abc123", future), (".example.org", "id", "e1", future),
                                             ("127.0.0.1", "old", "gone", past), (".other.net", "x", "y", future)] {
            var row: OpaquePointer?
            sqlite3_prepare_v2(db, "INSERT INTO cookies VALUES (?, ?, '', ?, '/', ?, 0, 0)", -1, &row, nil)
            let transient = unsafeBitCast(-1, to: sqlite3_destructor_type.self)
            sqlite3_bind_text(row, 1, host, -1, transient)
            sqlite3_bind_text(row, 2, name, -1, transient)
            let blob = sealed(value, host: host)
            _ = blob.withUnsafeBytes { sqlite3_bind_blob(row, 3, $0.baseAddress, Int32(blob.count), transient) }
            sqlite3_bind_int64(row, 4, expires)
            expect(sqlite3_step(row) == SQLITE_DONE, "fixture row")
            sqlite3_finalize(row)
        }
        sqlite3_close(db)
        let all = chromiumCookies(database: database, key: key, domain: nil)
        expect(Set(all.map(\.name)) == ["session", "id", "x"], "every live cookie, decrypted: \(all.map(\.name))")
        expect(all.first { $0.name == "session" }?.value == "abc123", "the clear value")
        expect(chromiumCookies(database: database, key: key, domain: "example.org").map(\.name) == ["id"], "one site only")
        expect(chromiumCookies(database: database, key: chromiumCookieKey(password: "wrong"), domain: nil).isEmpty, "a wrong key opens nothing")

        // The view is a browser: a delivered page runs (script and Web Audio, no click), links and
        // back/forward work, the address shows where it is, imported cookies reach the page.
        _ = NSApplication.shared
        try! """
        <!doctype html><title>start</title><a id="next" href="second.html">next</a><script>
        const ctx = new AudioContext();
        const tone = ctx.createOscillator(); const quiet = ctx.createGain(); quiet.gain.value = 0;
        tone.connect(quiet); quiet.connect(ctx.destination); tone.start();
        function showState() { document.title = 'ran:' + ctx.state; }
        ctx.addEventListener('statechange', showState);
        showState();
        </script>
        """.write(to: folder.appendingPathComponent("index.html"), atomically: true, encoding: .utf8)
        try! "<!doctype html><title>second</title><script>setTimeout(() => { document.title = 'second:' + document.cookie; }, 100);</script>"
            .write(to: folder.appendingPathComponent("second.html"), atomically: true, encoding: .utf8)
        let server = Process()
        let ready = Pipe()
        server.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        server.arguments = ["-c", """
            import http.server, os, sys
            os.chdir(sys.argv[1])
            with http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler) as server:
                print(server.server_port, flush=True)
                server.timeout = 1
                while os.getppid() == int(sys.argv[2]):
                    server.handle_request()
            """, folder.path, String(getpid())]
        server.standardOutput = ready
        server.standardError = FileHandle.nullDevice
        try! server.run()
        defer { if server.isRunning { server.terminate() } }
        let announcement = String(decoding: ready.fileHandleForReading.availableData, as: UTF8.self)
        guard let port = UInt16(announcement.trimmingCharacters(in: .whitespacesAndNewlines)), port > 0 else {
            expect(false, "loopback fixture did not report its listening port")
            return
        }
        let window = NSWindow(contentRect: NSRect(x: -3000, y: -3000, width: 900, height: 600), styleMask: [.borderless], backing: .buffered, defer: false)
        let root = NSView(frame: window.contentRect(forFrameRect: window.frame))
        window.contentView = root
        let chat = NSView()
        chat.translatesAutoresizingMaskIntoConstraints = false
        root.addSubview(chat)
        NSLayoutConstraint.activate([chat.leadingAnchor.constraint(equalTo: root.leadingAnchor), chat.trailingAnchor.constraint(equalTo: root.trailingAnchor),
                                     chat.topAnchor.constraint(equalTo: root.topAnchor), chat.bottomAnchor.constraint(equalTo: root.bottomAnchor)])
        let browser = attachChatBrowser(root: root, over: chat, store: .nonPersistent())
        window.orderFrontRegardless()
        expect(browser.isHidden, "hidden until a page is delivered")
        var closed = false
        browser.onClose = { closed = true }
        func wait(_ prefix: String) -> String {
            let deadline = Date().addingTimeInterval(20)
            var seen = ""
            while Date() < deadline && !seen.hasPrefix(prefix) {
                RunLoop.main.run(until: Date().addingTimeInterval(0.1))
                seen = browser.page.title ?? ""
            }
            return seen
        }
        let start = "http://127.0.0.1:\(port)/index.html"
        browser.open(URL(string: start)!, name: "index.html")
        expect(!browser.isHidden, "shown")
        let audioTitle = wait("ran:running")
        expect(audioTitle == "ran:running", "the script ran and its sound started without a click; last page title: \(audioTitle)")
        RunLoop.main.run(until: Date().addingTimeInterval(0.3))
        expect(browser.address.stringValue == start, "the address bar shows the page: \(browser.address.stringValue)")
        var imported = false
        browser.loadCookies({
            expect(!Thread.isMainThread, "import reads the profile off the main thread")
            return all.filter { $0.name == "session" }
        }) { imported = Thread.isMainThread }
        let until = Date().addingTimeInterval(10)
        while !imported && Date() < until { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
        expect(imported && browser.lastImport == "1 cookie importato.", "imported: \(browser.lastImport)")
        browser.page.evaluateJavaScript("document.getElementById('next').click()")
        expect(wait("second:") == "second:session=abc123", "a link opens and the imported cookie reaches the page: \(browser.page.title ?? "")")
        expect(browser.back.isEnabled && !browser.forward.isEnabled, "back is possible after a link")
        browser.back.performClick(nil)
        expect(wait("ran:") .hasPrefix("ran:") && browser.forward.isEnabled, "back returns to the first page")
        root.layoutSubtreeIfNeeded()
        expect(abs(browser.frame.width - 450) < 1 && browser.frame.maxX == root.bounds.maxX, "the chat's right half: \(browser.frame)")
        let ids = Set(allButtons(browser).compactMap { $0.identifier?.rawValue })
        expect(ids == ["chat-browser-back", "chat-browser-forward", "chat-browser-reload", "chat-browser-more", "chat-browser-close"],
               "a browser's controls and no play or run button: \(ids)")
        browser.openAttachment(html: "<button id='play' onclick='document.title=42'>Play</button><script>document.getElementById('play').click()</script>", name: "game.html")
        expect(wait("42") == "42", "standalone HTML attachment runs interactively in the real browser")
        browser.close.performClick(nil)
        expect(browser.isHidden && closed, "the ✕ closes it and lets the server stop")
        print("ok")
    }

    static func allButtons(_ view: NSView) -> [NSButton] {
        view.subviews.flatMap { sub -> [NSButton] in
            if sub is WKWebView { return [] }
            return (sub as? NSButton).map { [$0] } ?? allButtons(sub)
        }
    }
}
