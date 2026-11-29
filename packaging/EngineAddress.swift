import Foundation

/// The model engine's address: one setting with one default (host/crates/address). The engine
/// serves Ollama's API on 127.0.0.1 at 11434 unless another program (Ollama) holds that port; then it
/// binds the next free port and records it in Application Support/Earendel/engine-port. Read here:
/// EARENDEL_ENGINE_PORT, else the recorded port, else 11434. Read again at each use: the engine may
/// have moved since the app started.
enum EngineAddress {
    static let defaultPort = 11434
    static let file = "engine-port"

    /// EARENDEL_SUPPORT_DIR when set (tests), else ~/Library/Application Support/Earendel.
    static var supportDirectory: URL {
        let env = ProcessInfo.processInfo.environment
        if let dir = env["EARENDEL_SUPPORT_DIR"], !dir.isEmpty { return URL(fileURLWithPath: dir) }
        let home = env["HOME"].flatMap { $0.isEmpty ? nil : $0 } ?? NSHomeDirectory()
        return URL(fileURLWithPath: home).appendingPathComponent("Library/Application Support/Earendel")
    }

    static func parse(_ text: String?) -> Int? {
        guard let text = text?.trimmingCharacters(in: .whitespacesAndNewlines), let port = Int(text),
              (1...65535).contains(port) else { return nil }
        return port
    }

    static var port: Int {
        if let given = parse(ProcessInfo.processInfo.environment["EARENDEL_ENGINE_PORT"]) { return given }
        let recorded = try? String(contentsOf: supportDirectory.appendingPathComponent(file), encoding: .utf8)
        return parse(recorded) ?? defaultPort
    }

    /// http://127.0.0.1:<port>
    static var base: URL { URL(string: "http://127.0.0.1:\(port)")! }

    /// The engine's base URL with `path` (which starts with «/»).
    static func url(_ path: String) -> URL { URL(string: "http://127.0.0.1:\(port)\(path)")! }
}
