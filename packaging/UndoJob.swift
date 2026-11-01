import Cocoa

/// Annulla questo lavoro: the files Arc's last job in a project changed, shown with their
/// differences before anything changes, then put back as they were (live test on final17: a
/// routine rewrote a project's main.py and nothing in the app could undo it). The host decides
/// everything: `POST /earendel/projects/review` says which job and whether it can be undone,
/// `/review/restore` does it or refuses, touching nothing (docs/architecture.md, journal endpoints).
/// Used by the chat (the status bar's project) and by Progetti.

/// One file of the job, as `review` lists it.
struct UndoFile {
    let path: String
    let op: String
    let plus: Int?
    let minus: Int?
    let diff: String?

    init?(_ value: [String: Any]) {
        guard let path = value["path"] as? String, !path.isEmpty, let op = value["op"] as? String else { return nil }
        self.path = path; self.op = op
        plus = (value["plus"] as? NSNumber)?.intValue
        minus = (value["minus"] as? NSNumber)?.intValue
        diff = value["diff"] as? String
    }
}

/// The host's `review` of a project's last job.
struct UndoReview {
    let jobID: String?
    let request: String
    let files: [UndoFile]
    let changedOutside: [String]
    let openIntents: [String]
    let restorable: Bool

    /// Nil for a reply about another project or without a file list.
    init?(_ value: [String: Any], projectID: String) {
        guard value["project_id"] as? String == projectID, let files = value["files"] as? [[String: Any]] else { return nil }
        jobID = (value["job_id"] as? String).flatMap { $0.isEmpty ? nil : $0 }
        request = (value["request"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        self.files = files.compactMap(UndoFile.init)
        changedOutside = value["changed_outside"] as? [String] ?? []
        openIntents = (value["open_intents"] as? [Any] ?? []).map { "\($0)" }
        restorable = value["restorable"] as? Bool ?? false
    }
}

enum UndoPlan {
    case nothing(String)
    case blocked(String, String)
    case confirm(String, String)
}

private func listed(_ paths: [String]) -> String {
    let shown = paths.prefix(6).joined(separator: ", ")
    return paths.count > 6 ? "\(shown) e altri \(paths.count - 6)" : shown
}

/// What the person reads before anything changes.
func undoPlan(_ review: UndoReview) -> UndoPlan {
    guard review.jobID != nil, !review.files.isEmpty else {
        return .nothing("Nessun lavoro da annullare in questo progetto: Arc non ha ancora cambiato i suoi file, o li hai già riportati indietro.")
    }
    let title = "Questo lavoro non si può annullare da qui"
    if !review.changedOutside.isEmpty {
        return .blocked(title, "Dopo il lavoro di Arc questi file sono stati cambiati fuori da Arc: \(listed(review.changedOutside)). Annullare cancellerebbe quelle modifiche, quindi non tocco niente.")
    }
    if !review.openIntents.isEmpty {
        return .blocked(title, "Il lavoro si è interrotto mentre scriveva un file e non so in che stato l’ha lasciato, quindi non tocco niente.")
    }
    if !review.restorable {
        return .blocked(title, "Manca la copia di prima di uno dei file: non posso riportarlo indietro con certezza, quindi non tocco niente.")
    }
    let request = review.request.count > 160 ? String(review.request.prefix(160)) + "…" : review.request
    let named = request.isEmpty ? "" : "Lavoro: «\(request)»\n\n"
    return .confirm("Annullare questo lavoro?",
                    "\(named)\(review.files.count) file torneranno come erano prima del lavoro; qui sotto vedi cosa cambia. Gli altri file del progetto restano come sono.")
}

/// One file in the list: what Arc did and what undoing does.
func undoFileLine(_ file: UndoFile) -> String {
    switch file.op {
    case "added": return "\(file.path) · creato da Arc, verrà tolto"
    case "deleted": return "\(file.path) · cancellato da Arc, verrà ricreato"
    default:
        let counts = file.plus.flatMap { plus in file.minus.map { "(+\(plus) −\($0))" } }
        return "\(file.path) · modificato da Arc, torna com’era" + (counts.map { " " + $0 } ?? "")
    }
}

/// The restore's refusal, or a failed request, in plain words.
func undoRefusal(code: Int, value: [String: Any]) -> String {
    if code == 0 { return "Runtime locale non raggiungibile. Riprova quando Earendel è disponibile." }
    if code == 401 || code == 403 { return "Accesso nativo ai progetti non disponibile. Riapri Earendel e riprova." }
    let paths = listed(value["paths"] as? [String] ?? [])
    let untouched = " Nessun file è stato toccato."
    switch value["reason"] as? String ?? "" {
    case "not_last_job":
        return "Nel frattempo il progetto è cambiato con un altro lavoro: riapri Annulla per vedere quello giusto." + untouched
    case "changed_outside_arc":
        return "Dopo il lavoro di Arc alcuni file sono stati cambiati fuori da Arc: \(paths)." + untouched
    case "job_interrupted_during_write":
        return "Il lavoro si è interrotto mentre scriveva \(paths.isEmpty ? "un file" : paths)." + untouched
    case "snapshot_missing":
        return "Manca la copia di prima di \(paths.isEmpty ? "un file" : paths)." + untouched
    case "project_busy":
        return "Arc sta lavorando su questo progetto: aspetta che finisca, poi riprova."
    case "workspace_refused", "journal_unreadable":
        return "Il progetto non ha accettato il ripristino." + untouched
    default:
        return "Annullamento non riuscito (HTTP \(code)). Il runtime non ha confermato il risultato."
    }
}

/// The restore's result for exactly this job, or nil.
func undoDone(_ value: [String: Any], jobID: String, projectID: String) -> String? {
    guard value["project_id"] as? String == projectID, value["job_id"] as? String == jobID,
          let rows = value["restored"] as? [[String: Any]] else { return nil }
    let paths = rows.compactMap { $0["path"] as? String }
    return "Lavoro annullato: \(paths.count) file sono di nuovo come prima (\(listed(paths)))."
}

let undoAddedColor = NSColor.systemGreen
let undoRemovedColor = NSColor.systemRed

/// The files and their differences, as the sheet shows them.
func undoDetails(_ review: UndoReview) -> NSAttributedString {
    let mono = NSFont.monospacedSystemFont(ofSize: 11.5, weight: .regular)
    let out = NSMutableAttributedString()
    func add(_ text: String, _ color: NSColor, bold: Bool = false) {
        let font = bold ? NSFont.systemFont(ofSize: 12.5, weight: .semibold) : mono
        out.append(NSAttributedString(string: text + "\n", attributes: [.font: font, .foregroundColor: color]))
    }
    for file in review.files { add(undoFileLine(file), EarendelPalette.accent, bold: true) }
    for file in review.files {
        guard let diff = file.diff, !diff.isEmpty else { continue }
        add("", .labelColor)
        add(file.path, EarendelPalette.accent, bold: true)
        for line in diff.split(separator: "\n", omittingEmptySubsequences: false).map(String.init) {
            if line.hasPrefix("+++") || line.hasPrefix("---") || line.hasPrefix("@@") {
                add(line, .secondaryLabelColor)
            } else if line.hasPrefix("+") {
                add(line, undoAddedColor)
            } else if line.hasPrefix("-") {
                add(line, undoRemovedColor)
            } else if !line.isEmpty {
                add(line, .labelColor)
            }
        }
    }
    return out
}

func undoDetailsView(_ review: UndoReview) -> NSView {
    let frame = NSRect(x: 0, y: 0, width: 560, height: 300)
    let text = NSTextView(frame: frame)
    text.isEditable = false
    text.textStorage?.setAttributedString(undoDetails(review))
    text.backgroundColor = EarendelPalette.page
    text.textContainerInset = NSSize(width: 8, height: 8)
    text.setAccessibilityLabel("File che cambieranno e differenze")
    let scroll = NSScrollView(frame: frame)
    scroll.documentView = text
    scroll.hasVerticalScroller = true
    scroll.borderType = .bezelBorder
    return scroll
}

/// A request to `/earendel/projects<suffix>` from the app's own windows (bearer, window, native key).
func projectsRequest(_ suffix: String, body: [String: Any], token: String, windowID: String,
                     completion: @escaping (Int, [String: Any]) -> Void) {
    guard !token.isEmpty, let key = earendelNativeAccessKey() else {
        DispatchQueue.main.async { completion(403, [:]) }; return
    }
    var request = URLRequest(url: URL(string: "http://127.0.0.1:47321/earendel/projects" + suffix)!)
    request.httpMethod = "POST"; request.timeoutInterval = 60
    request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
    request.setValue(windowID, forHTTPHeaderField: "X-Earendel-Window")
    request.setValue(key, forHTTPHeaderField: "X-Earendel-Native")
    request.setValue("application/json", forHTTPHeaderField: "Content-Type")
    request.httpBody = try? JSONSerialization.data(withJSONObject: body)
    URLSession.shared.dataTask(with: request) { data, response, _ in
        let value = data.flatMap { bytes -> [String: Any]? in
            guard bytes.count <= 1_048_576 else { return nil }
            return try? JSONSerialization.jsonObject(with: bytes) as? [String: Any]
        } ?? [:]
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        DispatchQueue.main.async { completion(code, value) }
    }.resume()
}

/// The flow: review, then a sheet with the files and the diff, then the restore on confirmation.
/// `send` makes the request (each window has its own credentials); `report` gets the last word.
final class UndoJobFlow {
    typealias Send = (_ suffix: String, _ body: [String: Any], _ completion: @escaping (Int, [String: Any]) -> Void) -> Void
    private(set) var running = false

    func start(projectID: String, over window: NSWindow, send: @escaping Send, report: @escaping (String) -> Void) {
        guard !running else { return }
        running = true
        send("/review", ["project_id": projectID]) { [weak self] code, value in
            guard let self else { return }
            guard code == 200, let review = UndoReview(value, projectID: projectID) else {
                self.finish(code == 200 ? "Il runtime non ha restituito un elenco valido dei file." : undoRefusal(code: code, value: value),
                            over: window, report: report)
                return
            }
            switch undoPlan(review) {
            case .nothing(let text):
                self.finish(text, over: window, report: report)
            case .blocked(let title, let text):
                self.finish(text, title: title, details: review, over: window, report: report)
            case .confirm(let title, let text):
                self.confirm(review, projectID: projectID, title: title, text: text, over: window, send: send, report: report)
            }
        }
    }

    private func confirm(_ review: UndoReview, projectID: String, title: String, text: String, over window: NSWindow,
                         send: @escaping Send, report: @escaping (String) -> Void) {
        guard let jobID = review.jobID else { return }
        let alert = NSAlert()
        alert.alertStyle = .warning
        alert.messageText = title
        alert.informativeText = text
        alert.accessoryView = undoDetailsView(review)
        let undo = alert.addButton(withTitle: "Annulla questo lavoro")
        undo.hasDestructiveAction = true
        alert.addButton(withTitle: "Lascia così")
        alert.beginSheetModal(for: window) { [weak self] response in
            guard let self else { return }
            guard response == .alertFirstButtonReturn else {
                self.running = false
                report("Nessun file cambiato.")
                return
            }
            send("/review/restore", ["project_id": projectID, "job_id": jobID]) { [weak self] code, value in
                let done = code == 200 ? undoDone(value, jobID: jobID, projectID: projectID) : nil
                self?.finish(done ?? (code == 200 ? "Il runtime non ha confermato quali file ha ripristinato. Riapri Annulla per controllare."
                                                   : undoRefusal(code: code, value: value)),
                             over: window, report: report)
            }
        }
    }

    private func finish(_ text: String, title: String = "Annulla questo lavoro", details: UndoReview? = nil,
                        over window: NSWindow, report: @escaping (String) -> Void) {
        report(text)
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = text
        if let details { alert.accessoryView = undoDetailsView(details) }
        alert.addButton(withTitle: "OK")
        alert.beginSheetModal(for: window) { [weak self] _ in self?.running = false }
    }
}
