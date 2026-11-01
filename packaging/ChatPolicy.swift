import Foundation

enum ChatNavigation: String {
    case allow
    case download
    case preview
    case external
    case deny
}

func isLocalChat(host: String?, port: Int?) -> Bool {
    let name = host?.lowercased() ?? ""
    let local = name == "127.0.0.1" || name == "localhost" || name == "::1" || name == "[::1]"
    return local && (port ?? 80) == 47321
}

func chatNavigationDecision(
    scheme: String?,
    host: String?,
    port: Int?,
    mainFrame: Bool,
    userActivated: Bool,
    wantsDownload: Bool,
    path: String? = nil,
    query: String? = nil
) -> ChatNavigation {
    if wantsDownload {
        return .download
    }
    let normalized = scheme?.lowercased() ?? ""
    if normalized == "about" {
        return .allow
    }
    if normalized != "http" && normalized != "https" {
        return .deny
    }
    if isLocalChat(host: host, port: port) {
        if mainFrame && (path ?? "").contains("/api/v1/files/") && (path ?? "").contains("/content") {
            if (query ?? "").contains("attachment=true") {
                return .download
            }
            return .preview
        }
        return .allow
    }
    if mainFrame && userActivated {
        return .external
    }
    return .deny
}

/// The chat's microphone (dictation and voice conversation): granted to the local chat page and
/// its frames, never to another origin; the camera is not asked for here.
func chatMicrophoneDecision(scheme: String?, host: String?, port: Int?, microphone: Bool, camera: Bool) -> Bool {
    let normalized = scheme?.lowercased() ?? ""
    return microphone && !camera && (normalized == "http" || normalized == "https") && isLocalChat(host: host, port: port)
}
