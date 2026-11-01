import Cocoa

/// Checks of Annulla questo lavoro (UndoJob.swift), run by tests/test_undo_job.py: the host's review
/// parsed, what the person reads for each case (a job to undo, nothing to undo, a job that cannot be
/// undone), every refusal of the restore, the result, and the sheet's file list with its diff.
@main
enum UndoJobCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    /// The live case (final17): a routine rewrote main.py of progetto-10387a89a3cc.
    static let overwritten: [String: Any] = [
        "project_id": "progetto-10387a89a3cc", "job_id": "j-20261031-2304-ab12", "started": 1_793_574_240.0, "ended": 1_793_574_400.0,
        "outcome": "delivered", "request": "Ogni sera controlla le spese del giorno e aggiorna il riepilogo",
        "files": [
            ["path": "main.py", "op": "modified", "plus": 3, "minus": 41, "changed_outside": false, "diff_truncated": false,
             "diff": "--- a/main.py\n+++ b/main.py\n@@ -1,3 +1,2 @@\n-import csv\n-def riepilogo(righe):\n+print('ok')\n"],
            ["path": "note.txt", "op": "added", "plus": 1, "minus": 0, "changed_outside": false, "diff_truncated": false,
             "diff": "--- a/note.txt\n+++ b/note.txt\n@@ -0,0 +1 @@\n+fatto\n"],
            ["path": "vecchio.py", "op": "deleted", "plus": NSNull(), "minus": NSNull(), "changed_outside": false, "diff": NSNull()],
        ],
        "changed_outside": [String](), "open_intents": [String](), "restorable": true,
    ]

    static func main() {
        // The review the host gives, for the project asked about only.
        guard let review = UndoReview(overwritten, projectID: "progetto-10387a89a3cc") else { expect(false, "review parsed"); return }
        expect(UndoReview(overwritten, projectID: "progetto-altro") == nil, "a reply for another project is refused")
        expect(review.jobID == "j-20261031-2304-ab12" && review.files.count == 3 && review.restorable, "fields")

        guard case let .confirm(title, body) = undoPlan(review) else { expect(false, "a restorable job asks to confirm"); return }
        expect(title == "Annullare questo lavoro?", title)
        expect(body.contains("«Ogni sera controlla le spese del giorno e aggiorna il riepilogo»"), body)
        expect(body.contains("3 file torneranno come erano prima del lavoro"), body)
        expect(body.contains("Gli altri file del progetto restano come sono."), body)
        expect(undoFileLine(review.files[0]) == "main.py · modificato da Arc, torna com’era (+3 −41)", undoFileLine(review.files[0]))
        expect(undoFileLine(review.files[1]) == "note.txt · creato da Arc, verrà tolto", undoFileLine(review.files[1]))
        expect(undoFileLine(review.files[2]) == "vecchio.py · cancellato da Arc, verrà ricreato", undoFileLine(review.files[2]))

        // Nothing to undo.
        let none: [String: Any] = ["project_id": "progetto-10387a89a3cc", "job_id": NSNull(), "files": [[String: Any]](), "restorable": false,
                                   "changed_outside": [String](), "open_intents": [String]()]
        guard let empty = UndoReview(none, projectID: "progetto-10387a89a3cc"), case let .nothing(text) = undoPlan(empty) else {
            expect(false, "no job: nothing to undo"); return
        }
        expect(text.hasPrefix("Nessun lavoro da annullare"), text)

        // Files changed outside Arc after the job: nothing is touched, and the person reads which.
        var outside = overwritten
        outside["restorable"] = false
        outside["changed_outside"] = ["main.py"]
        guard let blocked = UndoReview(outside, projectID: "progetto-10387a89a3cc"), case let .blocked(btitle, bbody) = undoPlan(blocked) else {
            expect(false, "changed outside: blocked"); return
        }
        expect(btitle == "Questo lavoro non si può annullare da qui", btitle)
        expect(bbody.contains("main.py") && bbody.contains("fuori da Arc") && bbody.contains("non tocco niente"), bbody)
        var open = overwritten
        open["restorable"] = false
        open["open_intents"] = ["4.1"]
        if let review = UndoReview(open, projectID: "progetto-10387a89a3cc"), case let .blocked(_, text) = undoPlan(review) {
            expect(text.contains("si è interrotto mentre scriveva"), text)
        } else { expect(false, "open intent: blocked") }
        var missing = overwritten
        missing["restorable"] = false
        if let review = UndoReview(missing, projectID: "progetto-10387a89a3cc"), case let .blocked(_, text) = undoPlan(review) {
            expect(text.contains("copia di prima"), text)
        } else { expect(false, "missing copy: blocked") }

        // The restore's refusals (409 from the host, or no host), each in plain Italian.
        let refusals: [(Int, [String: Any], String)] = [
            (409, ["reason": "not_last_job", "paths": [String]()], "un altro lavoro"),
            (409, ["reason": "changed_outside_arc", "paths": ["main.py"]], "main.py"),
            (409, ["reason": "job_interrupted_during_write", "paths": ["main.py"]], "interrotto"),
            (409, ["reason": "snapshot_missing", "paths": ["main.py"]], "copia di prima"),
            (409, ["reason": "project_busy"], "sta lavorando"),
            (0, [:], "non raggiungibile"),
            (403, [:], "Accesso"),
            (500, [:], "HTTP 500"),
        ]
        for (code, value, needle) in refusals {
            let text = undoRefusal(code: code, value: value)
            expect(text.contains(needle), "\(value): \(text)")
            expect(code == 0 || code == 403 || code == 500 || text.hasSuffix("Nessun file è stato toccato.") || value["reason"] as? String == "project_busy", text)
        }

        // The result.
        let restored: [String: Any] = ["project_id": "progetto-10387a89a3cc", "job_id": "j-20261031-2304-ab12",
                                       "restored": [["path": "main.py", "op": "reverted"], ["path": "note.txt", "op": "removed"],
                                                    ["path": "vecchio.py", "op": "recreated"]]]
        expect(undoDone(restored, jobID: "j-20261031-2304-ab12", projectID: "progetto-10387a89a3cc")
               == "Lavoro annullato: 3 file sono di nuovo come prima (main.py, note.txt, vecchio.py).",
               undoDone(restored, jobID: "j-20261031-2304-ab12", projectID: "progetto-10387a89a3cc") ?? "nil")
        expect(undoDone(restored, jobID: "altro", projectID: "progetto-10387a89a3cc") == nil, "another job's result is not taken as done")

        // The sheet's list: every file, then its diff with added and removed lines coloured.
        let details = undoDetails(review)
        let shown = details.string
        expect(shown.contains("main.py · modificato da Arc") && shown.contains("-import csv") && shown.contains("+print('ok')"), shown)
        var red = false, green = false
        details.enumerateAttribute(.foregroundColor, in: NSRange(location: 0, length: details.length)) { value, range, _ in
            let line = (shown as NSString).substring(with: range)
            if line.hasPrefix("-import"), (value as? NSColor) == undoRemovedColor { red = true }
            if line.hasPrefix("+print"), (value as? NSColor) == undoAddedColor { green = true }
        }
        expect(red && green, "diff lines coloured")
        let view = undoDetailsView(review)
        expect(view.frame.width >= 520 && view.frame.height >= 200, "\(view.frame)")
        print("PASS")
    }
}
