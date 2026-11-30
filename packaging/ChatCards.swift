import Foundation
import WebKit

// Arc's questions and approvals as cards inside the chat (founder request 2026-11-05; design in
// output/chat-schede/proposta.md). The app reads the requests (ArcActivity.readConfirmations), this
// file keeps them and sends them to the chat page, where chat-cards.js draws each card under the
// turn that asked. The page script runs in its own JavaScript world, so the chat's own scripts can
// neither call it nor reach its handler; the answer is the app's POST with its token, as before,
// and the host's routes stay closed to web pages.

/// The cards waiting and the lines left by the closed ones; pure, checked by ChatCardsCheck.swift.
struct ChatCardBoard {
    struct Closed {
        let id: String
        let chat: String?
        let badge: String
        let tone: String
        let text: String
        let at: Date
    }

    /// An answer sent from here that the host has not settled yet (no 200, no 404). `key` is the
    /// card's answer id, the same on every send of that card: a repeat whose first reply was lost
    /// gets the answer the host took (`"repeat": true`), never «Troppo tardi» (audit 2026-11-29).
    struct Attempt {
        let key: String
        var answer: CommandAnswer
        var sending: Bool
        var error: String?
        /// The page's number for the click this attempt answers, sent back so the page knows its
        /// click was taken.
        var ack: Int?
        var tries: Int
        /// The host may have taken it (in flight, no reply, or a 5xx): asked again when the card goes.
        var unsure: Bool
    }

    /// The cards waiting, in the order of the host's lists.
    private(set) var pending: [Confirmation] = []
    /// Unsettled answers by card id.
    private(set) var attempts: [String: Attempt] = [:]
    /// Cards gone from the host's lists while an answer from here was unsettled: kept, and asked
    /// again with the same answer id, until the host says what it took.
    private(set) var vanished: [Confirmation] = []
    /// How many sends of one gone card's answer before its line says the answer is not confirmed.
    static let vanishedTries = 3
    /// When each pending card was last seen and how many seconds it had left then.
    private var seen: [String: (left: Int?, at: Date)] = [:]
    private var closed: [Closed] = []
    /// Closed lines kept (for this run of the app); the oldest go first.
    static let keepClosed = 30
    /// The longest answer the free field sends (the host's ANSWER_CHARS).
    static let answerChars = 500
    /// A card that goes this close to its end, without an answer from here, ran out of time.
    static let expiryMargin = 5

    /// The requests now pending. One that went without an answer from this app closes: «Tempo
    /// scaduto» near its end, otherwise «Chiusa» (answered elsewhere, or its job stopped).
    mutating func update(_ cards: [Confirmation], now: Date) {
        let ids = Set(cards.map(\.id))
        vanished.removeAll { ids.contains($0.id) }
        for card in pending where !ids.contains(card.id) && !isClosed(card.id) {
            // Our answer may be what closed it: asked again with its answer id, not called «elsewhere».
            if attempts[card.id]?.unsure == true {
                if !vanished.contains(where: { $0.id == card.id }) { vanished.append(card) }
                continue
            }
            if let last = seen[card.id], let left = last.left, Double(left) - max(0, now.timeIntervalSince(last.at)) <= Double(Self.expiryMargin) {
                let text = card.kind == .question ? L("Nessuna risposta in tempo: ha deciso Arc.") : L("Nessuna risposta in tempo: vale come Nega.")
                close(card, badge: L("Tempo scaduto"), tone: "warn", text: text, now: now)
            } else {
                close(card, badge: L("Chiusa"), tone: "warn", text: L("Risposta data altrove o lavoro fermato."), now: now)
            }
        }
        pending = cards.filter { !isClosed($0.id) }
        let kept = Set(pending.map(\.id) + vanished.map(\.id))
        attempts = attempts.filter { kept.contains($0.key) }
        seen = Dictionary(pending.map { ($0.id, (left: $0.secondsLeft, at: now)) }, uniquingKeysWith: { a, _ in a })
    }

    /// The page's message as an answer to a pending card: `{id, button}` with a button the card has,
    /// or `{id, text}` for a question's own words. Anything else is ignored, never taken as a default.
    func take(_ body: [String: Any]) -> (card: Confirmation, answer: CommandAnswer)? {
        guard let id = body["id"] as? String, let card = pending.first(where: { $0.id == id }) else { return nil }
        if let words = body["text"] {
            guard card.free, let words = words as? String else { return nil }
            let answer = words.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !answer.isEmpty, answer.count <= Self.answerChars else { return nil }
            return (card, .text(answer))
        }
        guard let button = body["button"] as? Int, card.buttons.indices.contains(button) else { return nil }
        return (card, card.answerFor(button))
    }

    /// An answer taken from the page is on its way: the card shows it is sending. Returns the
    /// card's answer id, made at its first answer and kept for every later one.
    mutating func begin(_ card: Confirmation, _ answer: CommandAnswer, ack: Int?) -> String {
        let key = attempts[card.id]?.key ?? UUID().uuidString
        attempts[card.id] = Attempt(key: key, answer: answer, sending: true, error: nil, ack: ack, tries: (attempts[card.id]?.tries ?? 0) + 1, unsure: true)
        return key
    }

    /// A click on a card whose answer is still travelling: taken as seen, nothing sent twice.
    mutating func acknowledge(_ id: String, ack: Int?) {
        if attempts[id]?.sending == true { attempts[id]?.ack = ack }
    }

    /// A click the app could not take as an answer (a button or words the card does not have): the
    /// card says so and stays answerable, never left disabled.
    mutating func refuse(_ body: [String: Any]) {
        guard let id = body["id"] as? String, pending.contains(where: { $0.id == id }) else { return }
        let error = L("Questa risposta non vale per la richiesta: scegli di nuovo.")
        if var attempt = attempts[id] {
            attempt.sending = false
            attempt.error = error
            attempt.ack = body["seq"] as? Int
            attempts[id] = attempt
        } else {
            attempts[id] = Attempt(key: UUID().uuidString, answer: .deny, sending: false, error: error, ack: body["seq"] as? Int, tries: 0, unsure: false)
        }
    }

    /// The host's reply to the answer: 200 closes the card with the answer the host took (its own
    /// on a repeat), 404 «Troppo tardi» (closed with nobody's answer from here: a repeat of ours
    /// would have been a 200); anything else keeps the card answerable and says what went wrong.
    mutating func sent(_ card: Confirmation, _ answer: CommandAnswer, status: Int, reply: [String: Any]? = nil, now: Date) {
        guard !isClosed(card.id) else { return }
        let gone = vanished.contains { $0.id == card.id }
        switch status {
        case 200:
            let line = Self.line(card, Self.taken(card, reply) ?? answer)
            close(card, badge: line.badge, tone: line.tone, text: line.text, now: now)
        case 404:
            close(card, badge: L("Troppo tardi"), tone: "warn", text: L("La richiesta era già chiusa: la tua risposta non è arrivata."), now: now)
        default:
            if gone && (attempts[card.id]?.tries ?? 0) >= Self.vanishedTries {
                close(card, badge: L("Non confermata"), tone: "warn", text: L("Earendel non ha risposto: non so se la tua risposta è arrivata."), now: now)
            } else {
                attempts[card.id]?.sending = false
                attempts[card.id]?.error = Self.failure(status)
                // A 400 is the host's no: nothing was taken, so a gone card closes as any other.
                attempts[card.id]?.unsure = status != 400
                if status == 400, gone, let lost = vanished.first(where: { $0.id == card.id }) {
                    vanished.removeAll { $0.id == card.id }
                    attempts[card.id] = nil
                    close(lost, badge: L("Chiusa"), tone: "warn", text: L("Risposta data altrove o lavoro fermato."), now: now)
                }
                return
            }
        }
        attempts[card.id] = nil
        vanished.removeAll { $0.id == card.id }
        pending.removeAll { $0.id == card.id }
    }

    /// The gone cards whose answer must be asked again (none in flight): card, answer, answer id.
    mutating func toConfirm() -> [(card: Confirmation, answer: CommandAnswer, key: String)] {
        vanished.compactMap { card in
            guard let attempt = attempts[card.id], attempt.unsure, !attempt.sending else { return nil }
            _ = begin(card, attempt.answer, ack: attempt.ack)
            return (card, attempt.answer, attempt.key)
        }
    }

    /// What the person reads when the host did not settle the answer.
    static func failure(_ status: Int) -> String {
        switch status {
        case 0: return L("Earendel non ha confermato la risposta: forse non è arrivata. Rispondi di nuovo: se era arrivata, resta quella.")
        case 400: return L("Earendel non ha accettato questa risposta (errore 400). Scegli di nuovo.")
        default: return L("Earendel non ha registrato la risposta (errore \(status)). Rispondi di nuovo: se era arrivata, resta quella.")
        }
    }

    /// The answer the host took, from its reply to a repeat (`"repeat": true`); nil otherwise.
    static func taken(_ card: Confirmation, _ reply: [String: Any]?) -> CommandAnswer? {
        guard let reply, reply["repeat"] as? Bool == true else { return nil }
        switch card.kind {
        case .command, .connector:
            guard let allowed = reply["allowed"] as? Bool else { return nil }
            if !allowed { return .deny }
            return reply["always"] as? Bool == true ? .allowAlways : .allow
        case .question:
            if let words = reply["text"] as? String { return .text(words) }
            if let index = reply["choice"] as? Int { return .choice(index) }
            return reply["choice"] is NSNull ? .choice(nil) : nil
        }
    }

    /// What the page draws: the cards waiting, the closed lines, chat titles and the page's words.
    func payload(titles: [String: String], now: Date) -> [String: Any] {
        let cards: [[String: Any]] = (pending + vanished).map { card in
            var row: [String: Any] = ["id": card.id, "kind": card.kind.rawValue, "title": card.title, "body": card.body, "note": card.note,
                                      "buttons": card.buttons, "free": card.free, "left": left(card, now: now)]
            if let chat = card.chatID { row["chat"] = chat }
            if let attempt = attempts[card.id] {
                // A gone card can no longer be answered from here (take() reads only `pending`): the
                // app asks again with its answer id on its own, so the page shows that, controls off,
                // never «failed» with a «rispondi di nuovo» no click could honour (review 2026-11-29).
                if attempt.sending { row["state"] = "sending" }
                else if vanished.contains(where: { $0.id == card.id }) { row["state"] = "confirming" }
                else if let error = attempt.error { row["state"] = "failed"; row["error"] = error }
                if let ack = attempt.ack { row["ack"] = ack }
            }
            return row
        }
        let clock = DateFormatter()
        clock.dateFormat = "HH:mm"
        let lines: [[String: Any]] = closed.map { line in
            var row: [String: Any] = ["id": line.id, "badge": line.badge, "tone": line.tone, "text": line.text, "time": clock.string(from: line.at)]
            if let chat = line.chat { row["chat"] = chat }
            return row
        }
        let words = ["placeholder": L("Oppure scrivi la tua risposta…"), "send": L("Invia"), "open": L("Apri"),
                     "elsewhere": L("Arc aspetta una tua risposta in un’altra chat"),
                     "elsewhereTitled": L("Arc aspetta una tua risposta in «{{title}}»"), "count": L("({{count}} in attesa)"),
                     "sending": L("Invio la risposta…"),
                     "confirming": L("Earendel non ha ancora confermato la risposta: la chiedo di nuovo da sola, non serve rispondere."),
                     "notTaken": L("La risposta non è arrivata all’app: rispondi di nuovo.")]
        return ["cards": cards, "closed": lines, "titles": titles, "words": words]
    }

    /// The chat the page's «Apri» line asks to open: `{open: chat}` with a valid chat id.
    static func chatToOpen(_ body: [String: Any]) -> String? {
        guard let chat = body["open"] as? String, validChatID(chat) else { return nil }
        return chat
    }

    private func isClosed(_ id: String) -> Bool { closed.contains { $0.id == id } }

    private mutating func close(_ card: Confirmation, badge: String, tone: String, text: String, now: Date) {
        closed.append(Closed(id: card.id, chat: card.chatID, badge: badge, tone: tone, text: text, at: now))
        if closed.count > Self.keepClosed { closed.removeFirst(closed.count - Self.keepClosed) }
    }

    /// The time left in words, counted from when the host last said it.
    private func left(_ card: Confirmation, now: Date) -> String {
        guard let last = seen[card.id], let seconds = last.left else { return "" }
        let elapsed = max(0, Int(now.timeIntervalSince(last.at)))
        let minutes = countdownMinutes(max(0, seconds) - elapsed)
        return card.kind == .question ? L("decide Arc tra \(minutes) min") : L("tra \(minutes) min vale come Nega")
    }

    /// The closed card's line for an answer the host took.
    static func line(_ card: Confirmation, _ answer: CommandAnswer) -> (badge: String, tone: String, text: String) {
        switch answer {
        case .choice(let index?) where card.options.indices.contains(index): return (L("Hai scelto"), "ok", card.options[index])
        case .choice: return (L("Decide Arc"), "ok", card.subject)
        case .text(let words): return (L("Hai risposto"), "ok", words)
        case .allow: return (L("Consentito una volta"), "ok", card.subject)
        case .allowAlways: return (L("Consentito sempre"), "ok", card.subject)
        case .deny: return (L("Negato"), "bad", card.subject)
        }
    }
}

/// The chat view's side of the cards: the page script in its own world, the handler that takes
/// the person's clicks, and the payload pushed after every read of the requests.
final class ChatCardsBridge: NSObject, WKScriptMessageHandler {
    static let worldName = "earendel-cards"
    static let handlerName = "earendelCard"

    private let world = WKContentWorld.world(name: ChatCardsBridge.worldName)
    private(set) var board = ChatCardBoard()
    /// Chat titles from the sidebar's rows, for the line that leads to another chat.
    var titles: [String: String] = [:]
    weak var webView: WKWebView?
    /// Sends the answer with the card's answer id (ArcActivity.send) and calls back with the host's
    /// status and reply.
    var onAnswer: ((Confirmation, CommandAnswer, String, @escaping (Int, [String: Any]?) -> Void) -> Void)?
    /// The page's «Apri»: show that chat.
    var onOpen: ((String) -> Void)?

    /// Adds the page script, in its world and the main frame only, and the handler, in that world only.
    func attach(to controller: WKUserContentController) {
        if let url = Bundle.main.url(forResource: "chat-cards", withExtension: "js"),
           let source = try? String(contentsOf: url, encoding: .utf8) {
            controller.addUserScript(WKUserScript(source: source, injectionTime: .atDocumentEnd, forMainFrameOnly: true, in: world))
        }
        controller.add(self, contentWorld: world, name: ChatCardsBridge.handlerName)
    }

    /// The requests just read: the board, then the page.
    func update(_ cards: [Confirmation]) {
        board.update(cards, now: Date())
        for again in board.toConfirm() { send(again.card, again.answer, key: again.key) }
        push()
    }

    private func send(_ card: Confirmation, _ answer: CommandAnswer, key: String) {
        onAnswer?(card, answer, key) { [weak self] status, reply in
            guard let self else { return }
            self.board.sent(card, answer, status: status, reply: reply, now: Date())
            self.push()
        }
    }

    /// The board to the page's script, in its world.
    func push() {
        guard let webView,
              let data = try? JSONSerialization.data(withJSONObject: board.payload(titles: titles, now: Date())),
              let json = String(data: data, encoding: .utf8) else { return }
        webView.evaluateJavaScript("window.__earendelCards && window.__earendelCards(\(json));", in: nil, in: world, completionHandler: nil)
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, message.world.name == Self.worldName, message.webView === webView,
              let body = message.body as? [String: Any] else { return }
        if let chat = ChatCardBoard.chatToOpen(body) {
            onOpen?(chat)
            return
        }
        guard let taken = board.take(body) else {
            board.refuse(body)
            push()
            return
        }
        // One answer in flight per card: a second click while it travels waits for the first reply.
        if board.attempts[taken.card.id]?.sending == true {
            board.acknowledge(taken.card.id, ack: body["seq"] as? Int)
            push()
            return
        }
        let key = board.begin(taken.card, taken.answer, ack: body["seq"] as? Int)
        push()
        send(taken.card, taken.answer, key: key)
    }
}
