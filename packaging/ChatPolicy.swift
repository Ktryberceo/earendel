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

/// The card under a job's answer ("N file cambiati", host live.rs) links here: the chat window opens
/// Annulla questo lavoro on the chat's project (UndoJob.swift) and loads nothing.
func isUndoLink(host: String?, port: Int?, path: String?) -> Bool {
    isLocalChat(host: host, port: port) && path == "/earendel/open-undo"
}

/// A page job's answer links «Open» here with the delivered page's artifact id (host answer.rs
/// `open_page`): the chat window shows that page in the side panel's Browser tab and loads nothing.
/// The id goes into a host path, so only 32 lowercase hex digits are one.
func openPageID(host: String?, port: Int?, path: String?, query: String?) -> String? {
    guard isLocalChat(host: host, port: port), path == "/earendel/open-page" else { return nil }
    var parts = URLComponents()
    parts.percentEncodedQuery = query
    guard let id = parts.queryItems?.first(where: { $0.name == "id" })?.value, id.count == 32,
          id.allSatisfy({ ("0"..."9").contains($0) || ("a"..."f").contains($0) }) else { return nil }
    return id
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

/// The chat's microphone (dictation and voice conversation): granted only to the chat page itself,
/// in the app's chat view and its main frame. Never to another origin, a frame, or a file the chat
/// serves from the same origin (/api/v1/files/…); the camera is not asked for here.
func chatMicrophoneDecision(
    scheme: String?, host: String?, port: Int?, path: String?,
    chatView: Bool, mainFrame: Bool, microphone: Bool, camera: Bool
) -> Bool {
    let normalized = scheme?.lowercased() ?? ""
    return chatView && mainFrame && microphone && !camera
        && (normalized == "http" || normalized == "https") && isLocalChat(host: host, port: port)
        && !(path ?? "").contains("/api/v1/files/")
}
