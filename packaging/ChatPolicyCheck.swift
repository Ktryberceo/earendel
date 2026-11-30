import Foundation

@main
enum ChatPolicyCheck {
    static func main() {
        assert(isLocalChat(host: "127.0.0.1", port: 47321))
        assert(isLocalChat(host: "LocalHost", port: 47321))
        assert(!isLocalChat(host: "127.0.0.1", port: 80))
        assert(!isLocalChat(host: "evil.test", port: 47321))
        assert(isUndoLink(host: "127.0.0.1", port: 47321, path: "/earendel/open-undo"))
        assert(!isUndoLink(host: "evil.test", port: 47321, path: "/earendel/open-undo"))
        assert(!isUndoLink(host: "127.0.0.1", port: 47321, path: "/earendel/open-undo/x"))
        assert(!isUndoLink(host: "127.0.0.1", port: 47321, path: "/earendel/open-agents"))
        // A page job's «Open» (host answer.rs open_page): the delivered page's artifact id, nothing else.
        let page = "0123456789abcdef0123456789abcdef"
        assert(openPageID(host: "127.0.0.1", port: 47321, path: "/earendel/open-page", query: "id=\(page)") == page)
        assert(openPageID(host: "evil.test", port: 47321, path: "/earendel/open-page", query: "id=\(page)") == nil)
        assert(openPageID(host: "127.0.0.1", port: 47321, path: "/earendel/open-undo", query: "id=\(page)") == nil)
        assert(openPageID(host: "127.0.0.1", port: 47321, path: "/earendel/open-page", query: "id=../live") == nil)
        assert(openPageID(host: "127.0.0.1", port: 47321, path: "/earendel/open-page", query: "id=0123456789ABCDEF0123456789abcdef") == nil)
        assert(openPageID(host: "127.0.0.1", port: 47321, path: "/earendel/open-page", query: nil) == nil)

        assert(chatNavigationDecision(
            scheme: "http", host: "127.0.0.1", port: 47321,
            mainFrame: true, userActivated: false, wantsDownload: false
        ) == .allow)

        assert(chatNavigationDecision(
            scheme: "https", host: "evil.test", port: nil,
            mainFrame: true, userActivated: true, wantsDownload: false
        ) == .external)

        assert(chatNavigationDecision(
            scheme: "https", host: "evil.test", port: 443,
            mainFrame: true, userActivated: false, wantsDownload: false
        ) == .deny)

        assert(chatNavigationDecision(
            scheme: "https", host: "evil.test", port: 443,
            mainFrame: false, userActivated: true, wantsDownload: false
        ) == .deny)

        assert(chatNavigationDecision(
            scheme: "javascript", host: "127.0.0.1", port: 47321,
            mainFrame: true, userActivated: true, wantsDownload: false
        ) == .deny)

        assert(chatNavigationDecision(
            scheme: "http", host: "127.0.0.1", port: 47321,
            mainFrame: true, userActivated: true, wantsDownload: true
        ) == .download)

        assert(chatNavigationDecision(
            scheme: "http", host: "127.0.0.1", port: 47321,
            mainFrame: true, userActivated: true, wantsDownload: false,
            path: "/api/v1/files/abc/content", query: nil
        ) == .preview)

        assert(chatNavigationDecision(
            scheme: "http", host: "127.0.0.1", port: 47321,
            mainFrame: true, userActivated: true, wantsDownload: false,
            path: "/api/v1/files/abc/content", query: "attachment=true"
        ) == .download)

        let mic = { (scheme: String?, host: String?, port: Int?, path: String?, view: Bool, main: Bool, m: Bool, c: Bool) in
            chatMicrophoneDecision(scheme: scheme, host: host, port: port, path: path, chatView: view, mainFrame: main, microphone: m, camera: c)
        }
        assert(mic("http", "127.0.0.1", 47321, "/c/abc", true, true, true, false))
        assert(!mic("https", "evil.test", 443, "/", true, true, true, false))
        assert(!mic("http", "127.0.0.1", 8080, "/", true, true, true, false))
        assert(!mic("http", "127.0.0.1", 47321, "/", true, true, false, true))
        assert(!mic("http", "127.0.0.1", 47321, "/", true, true, true, true))
        assert(!mic("file", nil, nil, "/", true, true, true, false))
        // A file the chat serves from its own origin, a frame, or another view of the app: never.
        assert(!mic("http", "127.0.0.1", 47321, "/api/v1/files/abc/content", true, true, true, false))
        assert(!mic("http", "127.0.0.1", 47321, "/c/abc", true, false, true, false))
        assert(!mic("http", "127.0.0.1", 47321, "/c/abc", false, true, true, false))

        print("ok")
    }
}
