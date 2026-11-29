import Foundation

/// Run by tests/test_chat_cards.py: swiftc L10n.swift ArcActivity.swift ChatCards.swift ChatCardsCheck.swift;
/// exits non-zero on failure. The in-chat cards' logic: what the page draws, which answers are
/// taken, and the line each card leaves when it closes (founder request 2026-11-05).
@main
enum ChatCardsCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    static func main() {
        let questions: [String: Any] = ["pending": [["id": "ask-1", "question": "In che verso?", "options": ["C a F", "F a C"], "chat_id": "c-1", "seconds_left": 1740]]]
        let commands: [String: Any] = ["pending": [["id": "cmd-1", "command": "rm -rf build", "reason": "cancella file", "can_always": true, "chat_id": "c-1", "seconds_left": 600]]]
        let connectors: [String: Any] = ["pending": [["id": "p1", "tool": "create_event", "connector_title": "Calendario", "arguments": "{\"title\": \"x\"}", "chat_id": "c-2", "seconds_left": 120]]]
        let cards = Confirmation.list(commands: commands, connectors: connectors, questions: questions)

        // The card's parts: what is asked, apart from why, and the buttons with their labels.
        let command = cards.first { $0.id == "cmd-1" }!
        expect(command.body == "rm -rf build" && command.note.contains("cancella file"), "command parts: \(command.body) | \(command.note)")
        expect(command.buttons == ["Nega", "Consenti una volta", "Consenti sempre questo comando"], "command buttons: \(command.buttons)")
        let write = cards.first { $0.id == "p1" }!
        expect(write.buttons == ["Nega", "Consenti una volta"] && write.body.contains("create_event") && write.body.contains("{\"title\": \"x\"}"), "write: \(write.buttons) \(write.body)")
        let question = cards.first { $0.id == "ask-1" }!
        expect(question.body == "In che verso?" && question.options == ["C a F", "F a C"] && question.free, "question parts")
        expect(!command.free && !write.free, "only questions have the free field")

        // The page's payload: every pending card with its chat, the time left in words.
        var board = ChatCardBoard()
        board.update(cards, now: Date(timeIntervalSince1970: 0))
        let payload = board.payload(titles: ["c-2": "Note riunione"], now: Date(timeIntervalSince1970: 0))
        let shown = payload["cards"] as? [[String: Any]] ?? []
        expect(shown.map { $0["id"] as? String } == ["cmd-1", "p1", "ask-1"], "cards in order of the lists: \(shown.map { $0["id"] ?? "" })")
        let q = shown.first { $0["id"] as? String == "ask-1" }!
        expect(q["chat"] as? String == "c-1" && (q["left"] as? String ?? "").contains("29 min") && q["free"] as? Bool == true, "question payload: \(q)")
        expect((q["buttons"] as? [String]) == ["Decidi tu", "C a F", "F a C"], "question buttons")
        let c = shown.first { $0["id"] as? String == "cmd-1" }!
        expect((c["left"] as? String ?? "").contains("Nega") && c["kind"] as? String == "command", "command payload: \(c)")
        expect((payload["titles"] as? [String: String])?["c-2"] == "Note riunione", "chat titles for the line that leads to another chat")

        // Answers from the page: a button within the card's buttons, or the question's own words.
        expect(board.take(["id": "ask-1", "button": 2]).map { $0.answer } == .choice(1), "option 2 is choice 1")
        expect(board.take(["id": "ask-1", "button": 0]).map { $0.answer } == .choice(nil), "Decidi tu")
        expect(board.take(["id": "ask-1", "text": "  Kelvin "]).map { $0.answer } == .text("Kelvin"), "free field, trimmed")
        expect(board.take(["id": "ask-1", "text": "   "]) == nil, "an empty answer is no answer")
        expect(board.take(["id": "ask-1", "text": String(repeating: "x", count: 501)]) == nil, "too long")
        expect(board.take(["id": "cmd-1", "text": "sì"]) == nil, "an approval takes no words")
        expect(board.take(["id": "cmd-1", "button": 1]).map { $0.answer } == .allow && board.take(["id": "cmd-1", "button": 2]).map { $0.answer } == .allowAlways
               && board.take(["id": "cmd-1", "button": 0]).map { $0.answer } == .deny, "command buttons")
        expect(board.take(["id": "cmd-1", "button": 3]) == nil && board.take(["id": "cmd-1", "button": -1]) == nil, "no such button: ignored, never a default")
        expect(board.take(["id": "p1", "button": 2]) == nil, "a write has no «sempre»")
        expect(board.take(["id": "cmd-unknown", "button": 0]) == nil && board.take(["button": 0]) == nil && board.take(["id": 5, "button": 0]) == nil, "only pending cards")
        expect(CommandAnswer.text("Kelvin").body["text"] as? String == "Kelvin", "the free field's body")

        // After the answer: one line, never a button again; the host's 404 is «Troppo tardi».
        let chosen = board.take(["id": "ask-1", "button": 2])!
        board.sent(chosen.card, chosen.answer, status: 200, now: Date(timeIntervalSince1970: 60))
        let refused = board.take(["id": "p1", "button": 0])!
        board.sent(refused.card, refused.answer, status: 404, now: Date(timeIntervalSince1970: 61))
        let allowed = board.take(["id": "cmd-1", "button": 1])!
        board.sent(allowed.card, allowed.answer, status: 200, now: Date(timeIntervalSince1970: 62))
        let after = board.payload(titles: [:], now: Date(timeIntervalSince1970: 62))
        expect((after["cards"] as? [[String: Any]] ?? []).isEmpty, "answered cards leave at once, before the next poll")
        let closed = after["closed"] as? [[String: Any]] ?? []
        let line = { (id: String) in closed.first { $0["id"] as? String == id } ?? [:] }
        expect(line("ask-1")["badge"] as? String == "Hai scelto" && line("ask-1")["text"] as? String == "F a C" && line("ask-1")["tone"] as? String == "ok", "chosen: \(line("ask-1"))")
        expect(line("p1")["badge"] as? String == "Troppo tardi" && line("p1")["tone"] as? String == "warn", "late: \(line("p1"))")
        expect(line("cmd-1")["badge"] as? String == "Consentito una volta" && line("cmd-1")["text"] as? String == "rm -rf build", "allowed: \(line("cmd-1"))")
        expect(line("ask-1")["chat"] as? String == "c-1", "the line stays in its chat")
        expect(board.take(["id": "ask-1", "button": 1]) == nil, "answered once")
        // A failed POST (host down) keeps the card, so the person can answer again.
        var retry = ChatCardBoard()
        retry.update(cards, now: Date(timeIntervalSince1970: 0))
        let tried = retry.take(["id": "cmd-1", "button": 0])!
        retry.sent(tried.card, tried.answer, status: 0, now: Date(timeIntervalSince1970: 1))
        expect(retry.take(["id": "cmd-1", "button": 0]) != nil, "kept after a failed send")

        // Audit 2026-11-29: a slow or failed answer never leaves a dead card or a false «non è arrivata».
        // The card shows it is sending, then what went wrong, with the click's number echoed back.
        var slow = ChatCardBoard()
        slow.update(cards, now: Date(timeIntervalSince1970: 0))
        let first = slow.take(["id": "cmd-1", "button": 1])!
        let key = slow.begin(first.card, first.answer, ack: 7)
        let row = { (board: ChatCardBoard, id: String) in (board.payload(titles: [:], now: Date(timeIntervalSince1970: 1))["cards"] as? [[String: Any]] ?? []).first { $0["id"] as? String == id } ?? [:] }
        expect(row(slow, "cmd-1")["state"] as? String == "sending" && row(slow, "cmd-1")["ack"] as? Int == 7, "sending: \(row(slow, "cmd-1"))")
        slow.sent(first.card, first.answer, status: 0, now: Date(timeIntervalSince1970: 21))
        let failedRow = row(slow, "cmd-1")
        expect(failedRow["state"] as? String == "failed" && (failedRow["error"] as? String ?? "").contains("forse non è arrivata"), "timeout said: \(failedRow)")
        // Answered again (another button): the same answer id, and the host's repeat reply wins.
        let second = slow.take(["id": "cmd-1", "button": 0])!
        expect(slow.begin(second.card, second.answer, ack: 8) == key, "one answer id per card")
        slow.sent(second.card, second.answer, status: 200, reply: ["id": "cmd-1", "allowed": true, "always": false, "repeat": true], now: Date(timeIntervalSince1970: 22))
        let settled = (slow.payload(titles: [:], now: Date(timeIntervalSince1970: 22))["closed"] as? [[String: Any]] ?? []).first { $0["id"] as? String == "cmd-1" } ?? [:]
        expect(settled["badge"] as? String == "Consentito una volta", "the answer the host took, not the second click: \(settled)")
        expect(ChatCardBoard.taken(question, ["choice": NSNull(), "repeat": true]) == .choice(nil) && ChatCardBoard.taken(question, ["text": "K", "repeat": true]) == .text("K")
               && ChatCardBoard.taken(question, ["choice": 1]) == nil && ChatCardBoard.taken(write, ["allowed": false, "repeat": true]) == .deny, "replies read")
        // The card leaves the host's list while our answer travels: not «risposta data altrove».
        var gone2 = ChatCardBoard()
        gone2.update(cards, now: Date(timeIntervalSince1970: 0))
        let travelling = gone2.take(["id": "ask-1", "button": 1])!
        let askKey = gone2.begin(travelling.card, travelling.answer, ack: 1)
        gone2.update(cards.filter { $0.id != "ask-1" }, now: Date(timeIntervalSince1970: 2))
        expect(row(gone2, "ask-1")["state"] as? String == "sending", "still shown while it travels")
        expect(((gone2.payload(titles: [:], now: Date(timeIntervalSince1970: 2))["closed"] as? [[String: Any]]) ?? []).isEmpty, "no line yet")
        gone2.sent(travelling.card, travelling.answer, status: 0, now: Date(timeIntervalSince1970: 22))
        let again = gone2.toConfirm()
        expect(again.count == 1 && again[0].key == askKey && again[0].answer == .choice(0), "asked again with the same id: \(again.map { $0.key })")
        expect(gone2.toConfirm().isEmpty, "never two in flight")
        gone2.sent(again[0].card, again[0].answer, status: 200, reply: ["id": "ask-1", "choice": 0, "repeat": true], now: Date(timeIntervalSince1970: 23))
        let askLine = (gone2.payload(titles: [:], now: Date(timeIntervalSince1970: 23))["closed"] as? [[String: Any]] ?? []).first { $0["id"] as? String == "ask-1" } ?? [:]
        expect(askLine["badge"] as? String == "Hai scelto" && askLine["text"] as? String == "C a F", "the truth once the host says it: \(askLine)")
        // Review 2026-11-29: a gone card whose resend gets no reply is never offered as answerable.
        // The app asks again on its own; a click on it could never be taken, so the controls stay off.
        var lostReply = ChatCardBoard()
        lostReply.update(cards, now: Date(timeIntervalSince1970: 0))
        let asked = lostReply.take(["id": "cmd-1", "button": 1])!
        let lostKey = lostReply.begin(asked.card, asked.answer, ack: 2)
        lostReply.update(cards.filter { $0.id != "cmd-1" }, now: Date(timeIntervalSince1970: 1))
        lostReply.sent(asked.card, asked.answer, status: 0, now: Date(timeIntervalSince1970: 21))
        let resend = lostReply.toConfirm()
        expect(resend.count == 1 && resend[0].key == lostKey, "first resend: \(resend.map { $0.key })")
        lostReply.sent(resend[0].card, resend[0].answer, status: 0, now: Date(timeIntervalSince1970: 41))
        let waiting = row(lostReply, "cmd-1")
        expect(waiting["state"] as? String == "confirming" && waiting["error"] == nil, "a gone card is confirming, never «failed» with live controls: \(waiting)")
        expect(lostReply.take(["id": "cmd-1", "button": 0]) == nil, "a click on it is not an answer")
        lostReply.refuse(["id": "cmd-1", "button": 0, "seq": 3])
        expect(row(lostReply, "cmd-1")["state"] as? String == "confirming", "and does not turn it into an answerable card")
        let third = lostReply.toConfirm()
        expect(third.count == 1 && third[0].key == lostKey && third[0].answer == .allow, "the app asks again with the same id and answer")
        expect((lostReply.payload(titles: [:], now: Date(timeIntervalSince1970: 41))["words"] as? [String: String])?["confirming"]?.isEmpty == false, "the page has the words for it")
        // A host that never answers again: after a few sends the line says the answer is not confirmed.
        var silent = ChatCardBoard()
        silent.update(cards, now: Date(timeIntervalSince1970: 0))
        let lost = silent.take(["id": "cmd-1", "button": 0])!
        _ = silent.begin(lost.card, lost.answer, ack: nil)
        silent.update([], now: Date(timeIntervalSince1970: 1))
        silent.sent(lost.card, lost.answer, status: 0, now: Date(timeIntervalSince1970: 2))
        for _ in 1..<ChatCardBoard.vanishedTries {
            guard let next = silent.toConfirm().first else { break }
            silent.sent(next.card, next.answer, status: 502, now: Date(timeIntervalSince1970: 3))
        }
        let unknown = (silent.payload(titles: [:], now: Date(timeIntervalSince1970: 3))["closed"] as? [[String: Any]] ?? []).first { $0["id"] as? String == "cmd-1" } ?? [:]
        expect(unknown["badge"] as? String == "Non confermata" && (unknown["text"] as? String ?? "").contains("non so se"), "unknown said as unknown: \(unknown)")
        expect((silent.payload(titles: [:], now: Date(timeIntervalSince1970: 3))["cards"] as? [[String: Any]] ?? []).isEmpty, "and the card is gone")
        // A click the app cannot take: the card says so and stays answerable.
        var odd = ChatCardBoard()
        odd.update(cards, now: Date(timeIntervalSince1970: 0))
        odd.refuse(["id": "cmd-1", "button": 9, "seq": 3])
        expect(row(odd, "cmd-1")["state"] as? String == "failed" && row(odd, "cmd-1")["ack"] as? Int == 3, "refused click: \(row(odd, "cmd-1"))")
        // A 400 is the host's no: a card that then goes is closed as any other, never sent again.
        let no = odd.take(["id": "cmd-1", "button": 1])!
        _ = odd.begin(no.card, no.answer, ack: 4)
        odd.sent(no.card, no.answer, status: 400, now: Date(timeIntervalSince1970: 1))
        expect((row(odd, "cmd-1")["error"] as? String ?? "").contains("400"), "400 said")
        odd.update(cards.filter { $0.id != "cmd-1" }, now: Date(timeIntervalSince1970: 2))
        expect(odd.toConfirm().isEmpty, "nothing to confirm after a 400")
        let closedAfter400 = (odd.payload(titles: [:], now: Date(timeIntervalSince1970: 2))["closed"] as? [[String: Any]] ?? []).first { $0["id"] as? String == "cmd-1" } ?? [:]
        expect(closedAfter400["badge"] as? String == "Chiusa", "closed as any other: \(closedAfter400)")

        // A card that goes without an answer from here: expired near its end, else closed elsewhere.
        var gone = ChatCardBoard()
        let near: [String: Any] = ["pending": [["id": "ask-9", "question": "q?", "options": ["a", "b"], "chat_id": "c-1", "seconds_left": 2]]]
        let far: [String: Any] = ["pending": [["id": "cmd-9", "command": "ls", "reason": "x", "chat_id": "c-1", "seconds_left": 900]]]
        gone.update(Confirmation.list(commands: far, connectors: nil, questions: near), now: Date(timeIntervalSince1970: 0))
        gone.update([], now: Date(timeIntervalSince1970: 3))
        let lines = gone.payload(titles: [:], now: Date(timeIntervalSince1970: 3))["closed"] as? [[String: Any]] ?? []
        let expired = lines.first { $0["id"] as? String == "ask-9" } ?? [:]
        let elsewhere = lines.first { $0["id"] as? String == "cmd-9" } ?? [:]
        expect(expired["badge"] as? String == "Tempo scaduto" && (expired["text"] as? String ?? "").contains("ha deciso Arc"), "expired question: \(expired)")
        expect(elsewhere["badge"] as? String == "Chiusa" && elsewhere["tone"] as? String == "warn", "closed elsewhere: \(elsewhere)")
        // Many closed lines: the newest 30 stay.
        var many = ChatCardBoard()
        for i in 0..<40 {
            let one: [String: Any] = ["pending": [["id": "cmd-\(i)", "command": "ls", "reason": "x", "chat_id": "c-1", "seconds_left": 900]]]
            many.update(Confirmation.list(commands: one, connectors: nil), now: Date(timeIntervalSince1970: Double(i)))
        }
        many.update([], now: Date(timeIntervalSince1970: 50))
        let kept = many.payload(titles: [:], now: Date(timeIntervalSince1970: 50))["closed"] as? [[String: Any]] ?? []
        expect(kept.count == 30 && kept.last?["id"] as? String == "cmd-39", "newest 30: \(kept.count)")

        // Opening another chat from the page's line: only a valid chat id.
        expect(ChatCardBoard.chatToOpen(["open": "c-2"]) == "c-2" && ChatCardBoard.chatToOpen(["open": "../x"]) == nil && ChatCardBoard.chatToOpen(["open": 3]) == nil, "open")
        print("ok")
    }
}
