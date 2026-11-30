import Foundation
import WebKit

/// The voice call's numbers, from the chat page (loader.js "Voice conversation microphone") to
/// Application Support/Earendel/voice.log, one line each: which input a stream came from, its
/// level, the gate and the gain once a second, a retry without Apple's voice processing, a dead
/// stream. final28e: the call listened and sent nothing, and nothing outside the page could say
/// whether the microphone was silent, quiet or cut by the gate. Only the known keys are written,
/// as numbers, true/false or a short input name: never anything the person said.
final class VoiceLog: NSObject, WKScriptMessageHandler {
    static let name = "earendelVoice"
    static let events: Set<String> = ["open", "retry", "dead", "level", "stop", "out"]
    static let numbers = ["rms", "peak", "floor", "gain", "sent", "after", "channels", "rate", "context", "code", "volume", "ready"]
    static let flags = ["plain", "open", "dead", "speaking", "running", "refused", "muted", "paused"]
    /// `out`: what WebKit did with a sentence of Arc's voice (#audioElement, loader.js).
    static let outcomes: Set<String> = ["play", "playing", "ended", "pause", "error", "rejected", "stalled"]
    /// voice.log is moved to voice.log.1 past this size, so a long call never fills the disk.
    static let limit = 512 * 1024

    let url: URL
    private let queue = DispatchQueue(label: "earendel.voice-log")

    init(url: URL = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/Earendel/voice.log")) {
        self.url = url
    }

    /// One line for a message from the page, or nil when it is not one of ours.
    static func line(_ body: Any, at date: Date = Date()) -> String? {
        guard let body = body as? [String: Any], let event = body["event"] as? String, events.contains(event) else { return nil }
        var parts = [stamp(date), event]
        for key in numbers {
            guard let value = body[key] as? NSNumber, CFGetTypeID(value) != CFBooleanGetTypeID() else { continue }
            let number = value.doubleValue
            guard number.isFinite else { continue }
            parts.append("\(key)=\(String(format: number == number.rounded() ? "%.0f" : "%.1f", number))")
        }
        for key in flags {
            guard let value = body[key] as? NSNumber, CFGetTypeID(value) == CFBooleanGetTypeID() else { continue }
            parts.append("\(key)=\(value.boolValue ? 1 : 0)")
        }
        if let label = body["label"] as? String {
            let clean = String(label.unicodeScalars.filter { $0.value >= 0x20 && $0 != "\"" }.prefix(80).map(Character.init))
            parts.append("input=\"\(clean)\"")
        }
        if let what = body["what"] as? String, outcomes.contains(what) { parts.append("what=\(what)") }
        if let name = body["name"] as? String {
            let clean = String(name.unicodeScalars.filter { CharacterSet.alphanumerics.contains($0) && $0.isASCII }.prefix(40).map(Character.init))
            if !clean.isEmpty { parts.append("name=\(clean)") }
        }
        return parts.joined(separator: " ")
    }

    private static func stamp(_ date: Date) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyy-MM-dd HH:mm:ss.SSS"
        return formatter.string(from: date)
    }

    func append(_ line: String) {
        let url = self.url
        queue.async {
            let manager = FileManager.default
            try? manager.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            if let size = (try? manager.attributesOfItem(atPath: url.path))?[.size] as? Int, size > VoiceLog.limit {
                let old = url.appendingPathExtension("1")
                try? manager.removeItem(at: old)
                try? manager.moveItem(at: url, to: old)
            }
            let data = Data((line + "\n").utf8)
            if let handle = try? FileHandle(forWritingTo: url) {
                defer { try? handle.close() }
                do {
                    try handle.seekToEnd()
                    try handle.write(contentsOf: data)
                } catch {
                    NSLog("Earendel: voice log write failed: %@", error.localizedDescription)
                }
            } else {
                do { try data.write(to: url) }
                catch { NSLog("Earendel: voice log creation failed: %@", error.localizedDescription) }
            }
        }
    }

    /// Waits for the lines already handed over (the checks read the file right after).
    func flush() { queue.sync {} }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        if let line = VoiceLog.line(message.body) { append(line) }
    }
}
