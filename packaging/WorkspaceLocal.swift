import CryptoKit
import Foundation

/// What the app reads straight from the account's folder, without a host route: the project of a
/// chat (for the composer's @ references) and the commands Arc ran (the Terminale page). The host
/// writes these files; the app only reads them, and never follows a link out of the folder.
///
/// Layout (host/crates/host/src/task_loop/workspace.rs and host/crates/job/src/journal.rs):
/// `Projects/<sha256(user id)[:24]>/` holds `.earendel-jobs/<n>.json` receipts
/// (`chat_id`, `state`, `workspace_slug`) and one folder per project, whose
/// `.earendel/journal/<job_id>.jsonl` is the job's journal and `<job_id>/streams/<n>.log` the
/// output of its n-th command.
enum WorkspaceLocal {
    static var projectsRoot: URL {
        if let custom = ProcessInfo.processInfo.environment["EARENDEL_PROJECTS_DIR"], !custom.isEmpty {
            return URL(fileURLWithPath: custom, isDirectory: true)
        }
        return FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/Earendel/Projects", isDirectory: true)
    }

    /// The account's folder: the first 24 hex digits of the SHA-256 of the Open WebUI user id.
    static func accountFolder(userID: String, root: URL = projectsRoot) -> URL? {
        guard !userID.isEmpty else { return nil }
        let digest = SHA256.hash(data: Data(userID.utf8)).map { String(format: "%02x", $0) }.joined()
        return root.appendingPathComponent(String(digest.prefix(24)), isDirectory: true)
    }

    /// The project folder of a chat: its newest receipt's `workspace_slug`, if that folder exists.
    static func project(ofChat chat: String, account: URL) -> URL? {
        let records = account.appendingPathComponent(".earendel-jobs", isDirectory: true)
        let receipts = regularFiles(in: records).filter { $0.url.pathExtension == "json" && $0.size <= 1_048_576 }
        for receipt in receipts.sorted(by: { $0.modified > $1.modified }).prefix(400) {
            guard let data = try? Data(contentsOf: receipt.url),
                  let value = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  value["chat_id"] as? String == chat else { continue }
            guard let slug = value["workspace_slug"] as? String, safeName(slug) else { return nil }
            let folder = account.appendingPathComponent(slug, isDirectory: true)
            return isPlainDirectory(folder) ? folder : nil
        }
        return nil
    }

    /// Folders never offered as references: Earendel's own records, version control, dependencies
    /// and build output.
    static let skippedFolders: Set<String> = [".earendel", ".git", "node_modules", "target", "__pycache__", ".venv", "venv", "dist", "build"]

    /// The project's files, as relative paths, sorted, at most `limit`. Hidden entries and links are
    /// left out.
    static func files(in project: URL, limit: Int = 2000) -> [String] {
        var found: [String] = []
        var queue: [(URL, String)] = [(project, "")]
        while !queue.isEmpty, found.count < limit {
            let (folder, prefix) = queue.removeFirst()
            let entries = (try? FileManager.default.contentsOfDirectory(
                at: folder, includingPropertiesForKeys: [.isDirectoryKey, .isSymbolicLinkKey], options: [.skipsHiddenFiles])) ?? []
            for entry in entries.sorted(by: { $0.lastPathComponent < $1.lastPathComponent }) {
                let name = entry.lastPathComponent
                let values = try? entry.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey])
                if values?.isSymbolicLink == true || name.hasPrefix(".") { continue }
                if values?.isDirectory == true {
                    if !skippedFolders.contains(name) { queue.append((entry, prefix + name + "/")) }
                } else if found.count < limit {
                    found.append(prefix + name)
                }
            }
        }
        return found.sorted()
    }

    /// The account's newest job journals, newest first.
    static func journals(account: URL, limit: Int = 5) -> [URL] {
        var all: [(url: URL, modified: Date, size: Int)] = []
        for project in (try? FileManager.default.contentsOfDirectory(at: account, includingPropertiesForKeys: nil, options: [.skipsHiddenFiles])) ?? []
        where isPlainDirectory(project) {
            let folder = project.appendingPathComponent(".earendel/journal", isDirectory: true)
            all += regularFiles(in: folder).filter { $0.url.pathExtension == "jsonl" }
        }
        return all.sorted { $0.modified > $1.modified }.prefix(limit).map { $0.url }
    }

    private static func regularFiles(in folder: URL) -> [(url: URL, modified: Date, size: Int)] {
        let keys: [URLResourceKey] = [.isRegularFileKey, .isSymbolicLinkKey, .contentModificationDateKey, .fileSizeKey]
        let entries = (try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: keys, options: [.skipsHiddenFiles])) ?? []
        return entries.compactMap { url in
            guard let values = try? url.resourceValues(forKeys: Set(keys)),
                  values.isRegularFile == true, values.isSymbolicLink != true else { return nil }
            return (url, values.contentModificationDate ?? .distantPast, values.fileSize ?? 0)
        }
    }

    private static func isPlainDirectory(_ url: URL) -> Bool {
        let values = try? url.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey])
        return values?.isDirectory == true && values?.isSymbolicLink != true
    }

    private static func safeName(_ name: String) -> Bool {
        !name.isEmpty && name.count <= 128 && !name.hasPrefix(".") && !name.contains("/") && !name.contains("\\")
    }
}

/// One command of a job, from its journal: finished (`command` record) or still running (a process
/// tool's `intent` with no `result` yet, in a journal with no `end`).
struct TerminalCommand: Equatable {
    var jobID: String
    var callID: String
    var line: String
    var started: Date?
    var ended: Date?
    var exitCode: Int?
    var timedOut: Bool
    var cancelled: Bool
    var running: Bool
    /// `<project>/.earendel/journal/<job_id>/streams/<n>.log`, once the command has ended.
    var stream: URL?

    /// "In corso", "Uscita 0", "Scaduto", "Interrotto", "Uscita 2".
    var stateText: String {
        if running { return "In corso" }
        if timedOut { return "Tempo scaduto" }
        if cancelled { return "Interrotto" }
        if let exitCode { return "Uscita \(exitCode)" }
        return "Non avviato"
    }
}

/// One job's commands, oldest first.
struct TerminalJob: Equatable {
    var jobID: String
    var project: String
    var request: String
    var ended: Bool
    var commands: [TerminalCommand]
}

enum JournalReader {
    /// Journals larger than this are read from their last 4 MB.
    static let readLimit = 4 * 1_048_576

    static func job(at journal: URL) -> TerminalJob? {
        guard let handle = try? FileHandle(forReadingFrom: journal) else { return nil }
        defer { try? handle.close() }
        let size = (try? handle.seekToEnd()) ?? 0
        let start = size > UInt64(readLimit) ? size - UInt64(readLimit) : 0
        try? handle.seek(toOffset: start)
        guard let data = try? handle.readToEnd(), let text = String(data: data, encoding: .utf8) else { return nil }
        let jobID = journal.deletingPathExtension().lastPathComponent
        let folder = journal.deletingLastPathComponent()
        let project = folder.deletingLastPathComponent().deletingLastPathComponent().lastPathComponent
        return parse(text, jobID: jobID, project: project, streams: folder.appendingPathComponent(jobID).appendingPathComponent("streams"))
    }

    static func parse(_ text: String, jobID: String, project: String, streams: URL?) -> TerminalJob {
        var request = ""
        var ended = false
        var commands: [TerminalCommand] = []
        var open: [String: TerminalCommand] = [:]
        var order: [String] = []
        for raw in text.split(separator: "\n") {
            // A torn last line (a crash mid-write) is not JSON and is skipped, as the host does.
            guard let data = raw.data(using: .utf8),
                  let row = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let kind = row["kind"] as? String else { continue }
            let call = row["call_id"] as? String ?? ""
            switch kind {
            case "request":
                request = row["text"] as? String ?? request
            case "intent" where row["effect"] as? String == "process":
                let args = row["args"] as? [String: Any] ?? [:]
                let tool = row["tool"] as? String ?? ""
                open[call] = TerminalCommand(jobID: jobID, callID: call, line: shownLine(tool: tool, args: args),
                                             started: date(row["t"]), ended: nil, exitCode: nil, timedOut: false,
                                             cancelled: false, running: true, stream: nil)
                order.append(call)
            case "command":
                var line = row["line"] as? String ?? ""
                if line.isEmpty, let argv = row["argv"] as? [Any] { line = argv.map { "\($0)" }.joined(separator: " ") }
                if line.isEmpty, let profile = row["profile"] as? String { line = "verifica \(profile)" }
                let n = (row["stream"] as? NSNumber)?.intValue
                commands.append(TerminalCommand(
                    jobID: jobID, callID: call, line: line, started: date(row["started"]), ended: date(row["ended"]),
                    exitCode: (row["exit_code"] as? NSNumber)?.intValue, timedOut: row["timed_out"] as? Bool ?? false,
                    cancelled: row["cancelled"] as? Bool ?? false, running: false,
                    stream: (row["stream_saved"] as? Bool ?? false) ? n.flatMap { streams?.appendingPathComponent("\($0).log") } : nil))
                open[call] = nil
            case "result":
                // A process tool that ran no command (refused, or a web tool) ends here.
                open[call] = nil
            case "end":
                ended = true
            default:
                break
            }
        }
        if !ended {
            commands += order.compactMap { open[$0] }
        }
        return TerminalJob(jobID: jobID, project: project, request: request, ended: ended, commands: commands)
    }

    /// The last `limit` bytes of a command's output.
    static func output(_ stream: URL, limit: Int = 16_384) -> String {
        guard let handle = try? FileHandle(forReadingFrom: stream) else { return "" }
        defer { try? handle.close() }
        let size = (try? handle.seekToEnd()) ?? 0
        try? handle.seek(toOffset: size > UInt64(limit) ? size - UInt64(limit) : 0)
        let data = (try? handle.readToEnd()) ?? Data()
        return String(decoding: data, as: UTF8.self)
    }

    private static func shownLine(tool: String, args: [String: Any]) -> String {
        if let command = args["command"] as? String, !command.isEmpty { return command }
        if let argv = args["command"] as? [Any] { return argv.map { "\($0)" }.joined(separator: " ") }
        if let profile = args["profile"] as? String { return "verifica \(profile)" }
        if let name = args["name"] as? String, tool == "install_package" { return "installa \(name)" }
        return tool.replacingOccurrences(of: "_", with: " ")
    }

    private static func date(_ value: Any?) -> Date? {
        guard let text = value as? String else { return nil }
        let format = ISO8601DateFormatter()
        format.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return format.date(from: text)
    }
}
