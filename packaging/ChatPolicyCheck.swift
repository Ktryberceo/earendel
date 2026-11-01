import Foundation

@main
enum ChatPolicyCheck {
    static func main() {
        assert(isLocalChat(host: "127.0.0.1", port: 47321))
        assert(isLocalChat(host: "LocalHost", port: 47321))
        assert(!isLocalChat(host: "127.0.0.1", port: 80))
        assert(!isLocalChat(host: "evil.test", port: 47321))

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

        assert(chatMicrophoneDecision(scheme: "http", host: "127.0.0.1", port: 47321, microphone: true, camera: false))
        assert(!chatMicrophoneDecision(scheme: "https", host: "evil.test", port: 443, microphone: true, camera: false))
        assert(!chatMicrophoneDecision(scheme: "http", host: "127.0.0.1", port: 8080, microphone: true, camera: false))
        assert(!chatMicrophoneDecision(scheme: "http", host: "127.0.0.1", port: 47321, microphone: false, camera: true))
        assert(!chatMicrophoneDecision(scheme: "http", host: "127.0.0.1", port: 47321, microphone: true, camera: true))
        assert(!chatMicrophoneDecision(scheme: "file", host: nil, port: nil, microphone: true, camera: false))

        print("ok")
    }
}
