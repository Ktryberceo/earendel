import Cocoa
import WebKit

/// The chat's browser (founder, prova guidata 2026-11-27): when a job of the chat on screen delivers
/// a web page, the page opens beside the chat and runs, scripts and sound included, with no click
/// and no play button. It is a browser: the delivered page, loaded and running, and a ✕ to close it.
/// The page comes from the host's snapshot on a private 127.0.0.1 port (`POST
/// /earendel/artifacts/{id}/live`, the server Artifacts' live preview uses); nothing outside that
/// origin loads, nothing is stored.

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

/// The chat page's own room while the browser is shown: its layout ends where the browser begins,
/// so no message and no composer lies under it (the browser's width: half the chat, at least
/// 380 pt, leaving the chat 320 pt, as `attachChatBrowser` lays it).
func chatRoomScript(shown: Bool) -> String {
    let css = "body{margin-right:clamp(min(380px, calc(100vw - 320px)), 50vw, calc(100vw - 320px)) !important;width:auto !important}"
    return shown
        ? "(function(){var s=document.getElementById('earendel-browser-room');if(!s){s=document.createElement('style');s.id='earendel-browser-room';document.head.appendChild(s);}s.textContent='\(css)';})();"
        : "(function(){var s=document.getElementById('earendel-browser-room');if(s)s.remove();})();"
}

/// Only the snapshot's origin (and data:, blob:, about:) loads, as in Artifacts' live preview.
func chatBrowserRules(origin: String) -> String {
    let escaped = NSRegularExpression.escapedPattern(for: origin + "/").replacingOccurrences(of: "\\", with: "\\\\")
    return """
    [{"trigger": {"url-filter": ".*"}, "action": {"type": "block"}},
     {"trigger": {"url-filter": "^\(escaped)"}, "action": {"type": "ignore-previous-rules"}},
     {"trigger": {"url-filter": "^data:"}, "action": {"type": "ignore-previous-rules"}},
     {"trigger": {"url-filter": "^blob:"}, "action": {"type": "ignore-previous-rules"}},
     {"trigger": {"url-filter": "^about:"}, "action": {"type": "ignore-previous-rules"}}]
    """
}

/// The browser beside the chat: a title, a ✕, the running page.
final class ChatBrowserView: NSView, WKNavigationDelegate, WKUIDelegate {
    let title = NSTextField(labelWithString: "")
    let close = NSButton()
    private(set) var page: WKWebView
    private(set) var origin = ""
    /// The ✕ was pressed: the host's server can stop.
    var onClose: (() -> Void)?

    override init(frame: NSRect) {
        page = ChatBrowserView.makePage()
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        wantsLayer = true
        layer?.backgroundColor = NSColor.windowBackgroundColor.cgColor
        let edge = NSBox()
        edge.boxType = .separator
        title.font = .systemFont(ofSize: 12, weight: .semibold)
        title.lineBreakMode = .byTruncatingMiddle
        title.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        close.image = NSImage(systemSymbolName: "xmark", accessibilityDescription: L("Chiudi la pagina"))
        close.isBordered = false
        close.imagePosition = .imageOnly
        close.toolTip = L("Chiudi la pagina")
        close.target = self
        close.action = #selector(closePressed(_:))
        close.identifier = NSUserInterfaceItemIdentifier("chat-browser-close")
        [edge, title, close].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; addSubview($0) }
        NSLayoutConstraint.activate([
            edge.leadingAnchor.constraint(equalTo: leadingAnchor),
            edge.topAnchor.constraint(equalTo: topAnchor),
            edge.bottomAnchor.constraint(equalTo: bottomAnchor),
            edge.widthAnchor.constraint(equalToConstant: 1),
            title.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 14),
            title.topAnchor.constraint(equalTo: topAnchor, constant: 10),
            title.trailingAnchor.constraint(lessThanOrEqualTo: close.leadingAnchor, constant: -8),
            close.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -10),
            close.centerYAnchor.constraint(equalTo: title.centerYAnchor),
        ])
        place(page)
        isHidden = true
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    /// A page that runs everything and plays sound without a click; nothing is stored.
    static func makePage() -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        configuration.userContentController = WKUserContentController()
        configuration.mediaTypesRequiringUserActionForPlayback = []
        configuration.defaultWebpagePreferences.allowsContentJavaScript = true
        configuration.preferences.javaScriptCanOpenWindowsAutomatically = false
        return WKWebView(frame: .zero, configuration: configuration)
    }

    private func place(_ view: WKWebView) {
        view.navigationDelegate = self
        view.uiDelegate = self
        view.translatesAutoresizingMaskIntoConstraints = false
        addSubview(view)
        NSLayoutConstraint.activate([
            view.topAnchor.constraint(equalTo: title.bottomAnchor, constant: 10),
            view.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 1),
            view.trailingAnchor.constraint(equalTo: trailingAnchor),
            view.bottomAnchor.constraint(equalTo: bottomAnchor),
        ])
    }

    /// Opens `url` (the host's snapshot) titled `name`, replacing any page shown.
    func open(_ url: URL, name: String) {
        origin = "\(url.scheme ?? "http")://\(url.host ?? "127.0.0.1"):\(url.port ?? 80)"
        page.removeFromSuperview()
        page = ChatBrowserView.makePage()
        place(page)
        title.stringValue = name
        page.setAccessibilityLabel(L("Pagina consegnata: \(name)"))
        isHidden = false
        let shown = page
        WKContentRuleListStore.default()?.compileContentRuleList(forIdentifier: "earendel-chat-browser", encodedContentRuleList: chatBrowserRules(origin: origin)) { list, _ in
            guard let list else { return }
            shown.configuration.userContentController.add(list)
            shown.load(URLRequest(url: url))
        }
    }

    @objc func closePressed(_ sender: Any?) {
        page.stopLoading()
        page.loadHTMLString("", baseURL: nil)
        isHidden = true
        onClose?()
    }

    /// The page's own origin only: a link elsewhere never starts.
    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url else { return decisionHandler(.cancel) }
        let same = url.absoluteString.hasPrefix(origin + "/") || url.absoluteString == "about:blank" || url.scheme == "data" || url.scheme == "blob"
        decisionHandler(same ? .allow : .cancel)
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        nil
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        completionHandler()
    }
}

/// The browser over the chat's right half, under nothing else.
func attachChatBrowser(root: NSView, over chat: NSView) -> ChatBrowserView {
    let browser = ChatBrowserView(frame: .zero)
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
