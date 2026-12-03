import Cocoa
import CommonCrypto
import SQLite3
import WebKit

/// The chat's browser (founder, prova guidata 2026-11-27): when a job of the chat on screen delivers
/// a web page, the page opens beside the chat and runs, scripts and sound included, with no click
/// and no play button. It is a real browser («come quello che hai tu integrato»): an address bar,
/// back, forward and reload, any site and link, its own data kept between launches (sign-ins stay),
/// and the cookies of Chrome or Brave imported on request. The delivered page comes from the host's
/// snapshot on a private 127.0.0.1 port (`POST /earendel/artifacts/{id}/live`).
/// The chats that stopped working since the last read: their job ended (delivered, or not). The
/// chat on screen reads `done` once it ended (it is seen), another chat `unread` (host
/// workspace.rs session_state); a chat waiting for an answer has not finished.
func chatsThatFinished(before: [String: String]?, now: [String: String]) -> [String] {
    guard let before else { return [] }
    return before.filter { $0.value == "working" && !["working", "needs_input"].contains(now[$0.key] ?? "idle") }.map(\.key).sorted()
}

/// The web page a job delivered in `chat` at or after `since` (seconds since 1970), from
/// `GET /earendel/artifacts` rows: of the newest delivery, `index.html` first, then the page
/// nearest the project's top.
func deliveredWebPage(_ rows: [[String: Any]], chat: String, since: Double) -> (id: String, name: String)? {
    let at = { (row: [String: Any]) in (row["delivered_at"] as? NSNumber)?.doubleValue ?? 0 }
    let pages = rows.filter { ($0["chat_id"] as? String) == chat && ($0["kind"] as? String) == "web" && at($0) >= since
        && ($0["id"] as? String)?.count == 32 }
    guard let newest = pages.map(at).max() else { return nil }
    let rank = { (row: [String: Any]) -> (Int, Int, String) in
        let relative = row["relative"] as? String ?? row["name"] as? String ?? ""
        let name = relative.split(separator: "/").last.map(String.init) ?? relative
        return (name.lowercased() == "index.html" ? 0 : 1, relative.split(separator: "/").count, relative)
    }
    let best = pages.filter { at($0) == newest }.min { rank($0) < rank($1) }
    guard let best, let id = best["id"] as? String else { return nil }
    return (id, best["name"] as? String ?? "")
}

/// What the window does after one read of the artifacts for a chat whose job just ended.
enum DeliveredPageStep: Equatable {
    case open
    case again(after: TimeInterval, answersLeft: Int)
    case stop
}

/// The delivery's receipt may be written a moment after the session stops working: the host is asked
/// again until it has answered `answersLeft` times without the page. A read it did not answer (busy,
/// restarting) is not one of them: it is asked again, backing off from 2 s to 30 s, while the chat
/// stays on screen (work-swift-app-2: six reads 2 s apart, a failed one spending one, lost the page).
func deliveredPageStep(answered: Bool, found: Bool, answersLeft: Int, failures: Int) -> DeliveredPageStep {
    if found { return .open }
    guard answered else { return .again(after: chatBrowserBackoff(failures), answersLeft: answersLeft) }
    return answersLeft > 1 ? .again(after: 2, answersLeft: answersLeft - 1) : .stop
}

/// A read of the artifacts the host answered: any HTTP status, a refused login included (only no
/// answer at all is retried without counting).
func deliveredPageAnswered(code: Int) -> Bool { code != 0 }

private func chatBrowserBackoff(_ failures: Int) -> TimeInterval {
    min(30, pow(2, Double(max(1, failures))))
}

/// The chat page's own room while the browser is shown: its layout ends where the browser begins,
/// so no message and no composer lies under it (the browser's width: half the chat, at least
/// 380 pt, leaving the chat 320 pt, as `attachChatBrowser` lays it).
func chatRoomScript(shown: Bool) -> String {
    let css = "body{margin-right:clamp(min(380px, calc(100vw - 320px)), 50vw, calc(100vw - 320px)) !important;width:auto !important}"
    return shown
        ? "(function(){var s=document.getElementById('earendel-browser-room');if(!s){s=document.createElement('style');s.id='earendel-browser-room';document.head.appendChild(s);}s.textContent='\(css)';})();"
        : "(function(){var s=document.getElementById('earendel-browser-room');if(s)s.remove();})();"
}

/// What the address bar turns into a URL: a URL as typed, a host with `https://` put first, else a
/// search on DuckDuckGo.
func browserURL(_ typed: String) -> URL? {
    let text = typed.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !text.isEmpty else { return nil }
    if let url = URL(string: text), let scheme = url.scheme?.lowercased(), ["http", "https", "file", "about"].contains(scheme) { return url }
    if !text.contains(" "), text.contains(".") || text.hasPrefix("localhost") {
        let local = text.hasPrefix("localhost") || text.hasPrefix("127.0.0.1")
        return URL(string: (local ? "http://" : "https://") + text)
    }
    var search = URLComponents(string: "https://duckduckgo.com/")!
    search.queryItems = [URLQueryItem(name: "q", value: text)]
    return search.url
}

// MARK: - Cookies from Chrome and Brave

/// A Chromium browser whose cookies can be imported: its profile folder and its Keychain item.
struct CookieSource: Equatable {
    let name: String
    let folder: String      // under ~/Library/Application Support
    let keychain: String    // the «… Safe Storage» item that holds the key

    static let all = [CookieSource(name: "Google Chrome", folder: "Google/Chrome", keychain: "Chrome Safe Storage"),
                      CookieSource(name: "Brave", folder: "BraveSoftware/Brave-Browser", keychain: "Brave Safe Storage")]

    /// The default profile's cookie database, when the browser is on this Mac.
    func database(home: URL = FileManager.default.homeDirectoryForCurrentUser) -> URL? {
        let base = home.appendingPathComponent("Library/Application Support").appendingPathComponent(folder).appendingPathComponent("Default")
        return ["Network/Cookies", "Cookies"].map { base.appendingPathComponent($0) }.first { FileManager.default.fileExists(atPath: $0.path) }
    }

    /// The «Safe Storage» password from the Keychain: macOS asks the person once.
    func password() -> String? {
        let query: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: keychain,
                                    kSecReturnData as String: true, kSecMatchLimit as String: kSecMatchLimitOne]
        var found: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &found) == errSecSuccess, let data = found as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }
}

/// Chromium's cookie key on macOS: PBKDF2-HMAC-SHA1 of the Safe Storage password, salt «saltysalt»,
/// 1003 rounds, 16 bytes.
func chromiumCookieKey(password: String) -> Data {
    var key = Data(count: 16)
    let salt = Array("saltysalt".utf8)
    let pass = Array(password.utf8)
    _ = key.withUnsafeMutableBytes { out in
        CCKeyDerivationPBKDF(CCPBKDFAlgorithm(kCCPBKDF2), pass.map { Int8(bitPattern: $0) }, pass.count, salt, salt.count,
                             CCPseudoRandomAlgorithm(kCCPRFHmacAlgSHA1), 1003, out.bindMemory(to: UInt8.self).baseAddress, 16)
    }
    return key
}

/// AES-128-CBC with Chromium's IV (16 spaces): `encrypt` true seals, false opens (PKCS7).
func chromiumAES(_ data: Data, key: Data, encrypt: Bool) -> Data? {
    let iv = Data(repeating: 0x20, count: 16)
    var out = Data(count: data.count + 16)
    var moved = 0
    let outCount = out.count
    let status = out.withUnsafeMutableBytes { o in data.withUnsafeBytes { d in key.withUnsafeBytes { k in iv.withUnsafeBytes { v in
        CCCrypt(CCOperation(encrypt ? kCCEncrypt : kCCDecrypt), CCAlgorithm(kCCAlgorithmAES128), CCOptions(kCCOptionPKCS7Padding),
                k.baseAddress, 16, v.baseAddress, d.baseAddress, data.count, o.baseAddress, outCount, &moved)
    } } } }
    guard status == kCCSuccess else { return nil }
    return out.prefix(moved)
}

/// A cookie's value from its `encrypted_value`: `v10` and AES; since database version 24 the clear
/// text begins with the SHA-256 of the cookie's host, which is checked and dropped.
func chromiumCookieValue(_ encrypted: Data, key: Data, host: String, version: Int) -> String? {
    guard encrypted.count > 3, encrypted.prefix(3) == Data("v10".utf8), let clear = chromiumAES(encrypted.dropFirst(3), key: key, encrypt: false) else { return nil }
    var value = clear
    if version >= 24 {
        guard value.count >= 32 else { return nil }
        var digest = [UInt8](repeating: 0, count: 32)
        let hostBytes = Array(host.utf8)
        CC_SHA256(hostBytes, CC_LONG(hostBytes.count), &digest)
        guard Array(value.prefix(32)) == digest else { return nil }
        value = value.dropFirst(32)
    }
    return String(data: Data(value), encoding: .utf8)
}

/// The cookies of a Chromium cookie database (a copy: the browser keeps it open), only those of
/// `domain` and its subdomains when one is given. Expired and undecryptable ones are left out.
func chromiumCookies(database: URL, key: Data, domain: String?, now: Date = Date()) -> [HTTPCookie] {
    let copy = FileManager.default.temporaryDirectory.appendingPathComponent("earendel-cookies-\(UUID().uuidString).db")
    defer { try? FileManager.default.removeItem(at: copy) }
    guard (try? FileManager.default.copyItem(at: database, to: copy)) != nil else { return [] }
    var db: OpaquePointer?
    guard sqlite3_open_v2(copy.path, &db, SQLITE_OPEN_READONLY, nil) == SQLITE_OK else { return [] }
    defer { sqlite3_close(db) }
    var version = 0
    var meta: OpaquePointer?
    if sqlite3_prepare_v2(db, "SELECT value FROM meta WHERE key = 'version'", -1, &meta, nil) == SQLITE_OK, sqlite3_step(meta) == SQLITE_ROW,
       let text = sqlite3_column_text(meta, 0) {
        version = Int(String(cString: text)) ?? 0
    }
    sqlite3_finalize(meta)
    var row: OpaquePointer?
    let sql = "SELECT host_key, name, value, encrypted_value, path, expires_utc, is_secure, is_httponly FROM cookies"
    guard sqlite3_prepare_v2(db, sql, -1, &row, nil) == SQLITE_OK else { return [] }
    defer { sqlite3_finalize(row) }
    let wanted = domain?.trimmingCharacters(in: CharacterSet(charactersIn: ". ")).lowercased()
    var cookies: [HTTPCookie] = []
    while sqlite3_step(row) == SQLITE_ROW {
        let text = { (i: Int32) in sqlite3_column_text(row, i).map { String(cString: $0) } ?? "" }
        let host = text(0)
        let bare = host.trimmingCharacters(in: CharacterSet(charactersIn: ".")).lowercased()
        if let wanted, !wanted.isEmpty, bare != wanted, !bare.hasSuffix("." + wanted) { continue }
        var value = text(2)
        if value.isEmpty, let bytes = sqlite3_column_blob(row, 3) {
            let blob = Data(bytes: bytes, count: Int(sqlite3_column_bytes(row, 3)))
            guard let opened = chromiumCookieValue(blob, key: key, host: host, version: version) else { continue }
            value = opened
        }
        let micro = sqlite3_column_int64(row, 5)
        var properties: [HTTPCookiePropertyKey: Any] = [.domain: host, .name: text(1), .value: value, .path: text(4).isEmpty ? "/" : text(4)]
        if micro > 0 {
            let expires = Date(timeIntervalSince1970: Double(micro) / 1_000_000 - 11_644_473_600)
            if expires < now { continue }
            properties[.expires] = expires
        }
        if sqlite3_column_int(row, 6) != 0 { properties[.secure] = "TRUE" }
        if sqlite3_column_int(row, 7) != 0 { properties[HTTPCookiePropertyKey("HttpOnly")] = "TRUE" }
        if let cookie = HTTPCookie(properties: properties) { cookies.append(cookie) }
    }
    return cookies
}

/// The browser's own data, kept between launches apart from the chat's.
func chatBrowserStore() -> WKWebsiteDataStore {
    if #available(macOS 14.0, *) {
        return WKWebsiteDataStore(forIdentifier: UUID(uuidString: "6B1C4E52-2F2A-4D5E-9B57-1E3A0C7D8F21")!)
    }
    return .default()
}

/// The browser beside the chat: ← → ↻, the address, the menu (import cookies), ✕, the page.
final class ChatBrowserView: NSView, WKNavigationDelegate, WKUIDelegate, NSTextFieldDelegate {
    let back = NSButton()
    let forward = NSButton()
    let reload = NSButton()
    let address = NSTextField()
    let more = NSButton()
    let close = NSButton()
    private(set) var page: WKWebView
    private var attachmentHTML: String?
    private let store: WKWebsiteDataStore
    private var watched: [NSKeyValueObservation] = []
    /// The ✕ was pressed: the host's server can stop.
    var onClose: (() -> Void)?
    /// What the import said (shown in the address bar's place for a moment; checks read it).
    private(set) var lastImport = ""

    init(frame: NSRect, store: WKWebsiteDataStore = chatBrowserStore()) {
        self.store = store
        page = ChatBrowserView.makePage(store: store)
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        wantsLayer = true
        let edge = NSBox()
        edge.boxType = .separator
        for (button, symbol, help, action, id) in [(back, "chevron.left", L("Indietro"), #selector(goBack(_:)), "chat-browser-back"),
                                                   (forward, "chevron.right", L("Avanti"), #selector(goForward(_:)), "chat-browser-forward"),
                                                   (reload, "arrow.clockwise", L("Ricarica la pagina"), #selector(reloadPage(_:)), "chat-browser-reload"),
                                                   (more, "ellipsis.circle", L("Altro"), #selector(showMore(_:)), "chat-browser-more"),
                                                   (close, "xmark", L("Chiudi la pagina"), #selector(closePressed(_:)), "chat-browser-close")] {
            button.image = NSImage(systemSymbolName: symbol, accessibilityDescription: help)
            button.isBordered = false
            button.imagePosition = .imageOnly
            button.toolTip = help
            button.target = self
            button.action = action
            button.identifier = NSUserInterfaceItemIdentifier(id)
        }
        address.font = .systemFont(ofSize: 12)
        address.lineBreakMode = .byTruncatingMiddle
        address.placeholderString = L("Indirizzo o ricerca")
        address.bezelStyle = .roundedBezel
        address.delegate = self
        address.identifier = NSUserInterfaceItemIdentifier("chat-browser-address")
        address.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        let bar = NSStackView(views: [back, forward, reload, address, more, close])
        bar.orientation = .horizontal
        bar.spacing = 8
        bar.edgeInsets = NSEdgeInsets(top: 0, left: 10, bottom: 0, right: 10)
        [edge, bar].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; addSubview($0) }
        NSLayoutConstraint.activate([
            edge.leadingAnchor.constraint(equalTo: leadingAnchor),
            edge.topAnchor.constraint(equalTo: topAnchor),
            edge.bottomAnchor.constraint(equalTo: bottomAnchor),
            edge.widthAnchor.constraint(equalToConstant: 1),
            bar.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 1),
            bar.trailingAnchor.constraint(equalTo: trailingAnchor),
            bar.topAnchor.constraint(equalTo: topAnchor, constant: 8),
            bar.heightAnchor.constraint(equalToConstant: 28),
        ])
        place(page)
        isHidden = true
    }

    override convenience init(frame: NSRect) { self.init(frame: frame, store: chatBrowserStore()) }
    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    // The background follows the appearance (a colour taken once stayed black in light mode).
    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() { layer?.backgroundColor = NSColor.windowBackgroundColor.cgColor }

    /// A page that runs everything and plays sound without a click, on the browser's own data.
    static func makePage(store: WKWebsiteDataStore) -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = store
        configuration.mediaTypesRequiringUserActionForPlayback = []
        configuration.defaultWebpagePreferences.allowsContentJavaScript = true
        configuration.preferences.javaScriptCanOpenWindowsAutomatically = true
        configuration.preferences.isElementFullscreenEnabled = true
        let view = WKWebView(frame: .zero, configuration: configuration)
        view.allowsBackForwardNavigationGestures = true
        view.allowsMagnification = true
        if #available(macOS 13.3, *) { view.isInspectable = true }
        return view
    }

    private func place(_ view: WKWebView) {
        view.navigationDelegate = self
        view.uiDelegate = self
        view.translatesAutoresizingMaskIntoConstraints = false
        addSubview(view)
        NSLayoutConstraint.activate([
            view.topAnchor.constraint(equalTo: topAnchor, constant: 44),
            view.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 1),
            view.trailingAnchor.constraint(equalTo: trailingAnchor),
            view.bottomAnchor.constraint(equalTo: bottomAnchor),
        ])
        watched = [view.observe(\.url, options: [.initial, .new]) { [weak self] view, _ in self?.showState(view) },
                   view.observe(\.canGoBack, options: [.initial, .new]) { [weak self] view, _ in self?.showState(view) },
                   view.observe(\.canGoForward, options: [.initial, .new]) { [weak self] view, _ in self?.showState(view) }]
    }

    private func showState(_ view: WKWebView) {
        DispatchQueue.main.async { [weak self] in
            guard let self, view === self.page else { return }
            if self.window?.firstResponder !== self.address.currentEditor() { self.address.stringValue = view.url?.absoluteString ?? "" }
            self.back.isEnabled = view.canGoBack
            self.forward.isEnabled = view.canGoForward
        }
    }

    /// Opens `url` (a delivered page, or any address) in the browser, shown.
    func open(_ url: URL, name: String) {
        page.setAccessibilityLabel(L("Pagina consegnata: \(name)"))
        isHidden = false
        attachmentHTML = nil
        close.keyEquivalent = ""
        page.load(URLRequest(url: url))
    }

    /// Play a standalone chat attachment in the browser's unprivileged WebView.
    func openAttachment(html: String, name: String) {
        page.setAccessibilityLabel(L("Pagina consegnata: \(name)"))
        close.keyEquivalent = "\u{1b}"
        close.keyEquivalentModifierMask = []
        isHidden = false
        attachmentHTML = html
        page.loadHTMLString(html, baseURL: nil)
        window?.makeFirstResponder(page)
    }

    @objc func goBack(_ sender: Any?) { page.goBack() }
    @objc func goForward(_ sender: Any?) { page.goForward() }
    @objc func reloadPage(_ sender: Any?) {
        if let html = attachmentHTML, page.url?.absoluteString == "about:blank" {
            page.loadHTMLString(html, baseURL: nil)
        } else { page.reload() }
    }

    /// Return in the address bar goes there.
    func control(_ control: NSControl, textView: NSTextView, doCommandBy selector: Selector) -> Bool {
        guard control === address, selector == #selector(NSResponder.insertNewline(_:)) else { return false }
        if let url = browserURL(address.stringValue) { page.load(URLRequest(url: url)) }
        window?.makeFirstResponder(page)
        return true
    }

    @objc func showMore(_ sender: Any?) {
        let menu = NSMenu()
        for source in CookieSource.all where source.database() != nil {
            let item = NSMenuItem(title: L("Importa i cookie da \(source.name)…"), action: #selector(importChosen(_:)), keyEquivalent: "")
            item.target = self
            item.representedObject = source.name
            menu.addItem(item)
        }
        if menu.items.isEmpty { menu.addItem(withTitle: L("Nessun Chrome o Brave su questo Mac"), action: nil, keyEquivalent: "") }
        menu.popUp(positioning: nil, at: NSPoint(x: 0, y: more.bounds.maxY + 4), in: more)
    }

    @objc private func importChosen(_ item: NSMenuItem) {
        guard let source = CookieSource.all.first(where: { $0.name == item.representedObject as? String }), let database = source.database() else { return }
        let ask = NSAlert()
        ask.messageText = L("Importa i cookie da \(source.name)")
        ask.informativeText = L("Solo un sito (per esempio github.com), o vuoto per tutti. macOS può chiedere il permesso del Portachiavi.")
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 280, height: 24))
        field.stringValue = page.url?.host ?? ""
        ask.accessoryView = field
        ask.addButton(withTitle: L("Importa"))
        ask.addButton(withTitle: L("Annulla"))
        guard ask.runModal() == .alertFirstButtonReturn else { return }
        let domain = field.stringValue
        loadCookies({
            guard let password = source.password() else { return nil }
            return chromiumCookies(database: database, key: chromiumCookieKey(password: password), domain: domain)
        }) { [weak self] in self?.page.reload() }
    }

    /// Keychain approval and profile I/O may take seconds. Only WebKit and the controls need the main thread.
    func loadCookies(_ read: @escaping () -> [HTTPCookie]?, done: @escaping () -> Void) {
        guard more.isEnabled else { return }
        more.isEnabled = false
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let cookies = read()
            DispatchQueue.main.async { [weak self] in
                guard let self else { return }
                guard let cookies else {
                    self.more.isEnabled = true
                    NSLog("Earendel: browser cookie import could not read the Keychain item")
                    return self.report(L("Portachiavi non disponibile: nessun cookie importato."))
                }
                self.importCookies(cookies) {
                    self.more.isEnabled = true
                    done()
                }
            }
        }
    }

    /// Puts `cookies` into the browser's own store.
    func importCookies(_ cookies: [HTTPCookie], done: @escaping () -> Void) {
        let group = DispatchGroup()
        for cookie in cookies {
            group.enter()
            store.httpCookieStore.setCookie(cookie) { group.leave() }
        }
        group.notify(queue: .main) { [weak self] in
            self?.report(cookies.count == 1 ? L("1 cookie importato.") : L("\(cookies.count) cookie importati."))
            done()
        }
    }

    private func report(_ text: String) {
        lastImport = text
        address.placeholderString = text
        let shown = address.stringValue
        address.stringValue = ""
        DispatchQueue.main.asyncAfter(deadline: .now() + 3) { [weak self] in
            guard let self else { return }
            self.address.placeholderString = L("Indirizzo o ricerca")
            if self.address.stringValue.isEmpty { self.address.stringValue = shown }
        }
    }

    /// The globe in the toolbar: shown on the last page (or an empty one, the address ready to type).
    func showEmpty() {
        isHidden = false
        if page.url == nil { window?.makeFirstResponder(address) }
    }

    @objc func closePressed(_ sender: Any?) {
        page.stopLoading()
        if attachmentHTML != nil {
            attachmentHTML = nil
            close.keyEquivalent = ""
            page.loadHTMLString("", baseURL: nil)
        }
        isHidden = true
        onClose?()
    }

    /// A link that asks for a new window opens here, as in one tab.
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if navigationAction.targetFrame == nil { webView.load(navigationAction.request) }
        return nil
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.runModal()
        completionHandler()
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: L("Annulla"))
        completionHandler(alert.runModal() == .alertFirstButtonReturn)
    }

    /// A file input opens the Mac's open panel.
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = parameters.allowsDirectories
        completionHandler(panel.runModal() == .OK ? panel.urls : nil)
    }
}

/// The browser over the chat's right half, under nothing else.
func attachChatBrowser(root: NSView, over chat: NSView, store: WKWebsiteDataStore = chatBrowserStore()) -> ChatBrowserView {
    let browser = ChatBrowserView(frame: .zero, store: store)
    root.addSubview(browser, positioned: .above, relativeTo: chat)
    let half = browser.widthAnchor.constraint(equalTo: chat.widthAnchor, multiplier: 0.5)
    half.priority = .defaultHigh
    // Half the chat, at least 380 pt, and the chat keeps 320 pt: a narrow window gives way in that order.
    let least = browser.widthAnchor.constraint(greaterThanOrEqualToConstant: 380)
    least.priority = NSLayoutConstraint.Priority(760)
    let room = browser.widthAnchor.constraint(lessThanOrEqualTo: chat.widthAnchor, constant: -320)
    room.priority = NSLayoutConstraint.Priority(770)
    NSLayoutConstraint.activate([
        browser.trailingAnchor.constraint(equalTo: chat.trailingAnchor),
        browser.topAnchor.constraint(equalTo: chat.topAnchor),
        browser.bottomAnchor.constraint(equalTo: chat.bottomAnchor),
        half, least, room,
    ])
    return browser
}
