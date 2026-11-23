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

    /// The cards waiting, in the order of the host's lists.
    private(set) var pending: [Confirmation] = []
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
        for card in pending where !ids.contains(card.id) && !isClosed(card.id) {
            if let last = seen[card.id], let left = last.left, left - Int(now.timeIntervalSince(last.at)) <= Self.expiryMargin {
                let text = card.kind == .question ? L("Nessuna risposta in tempo: ha deciso Arc.") : L("Nessuna risposta in tempo: vale come Nega.")
                close(card, badge: L("Tempo scaduto"), tone: "warn", text: text, now: now)
            } else {
                close(card, badge: L("Chiusa"), tone: "warn", text: L("Risposta data altrove o lavoro fermato."), now: now)
            }
        }
        pending = cards.filter { !isClosed($0.id) }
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

    /// The host's reply to the answer: 200 closes the card with what was answered, 404 «Troppo
    /// tardi» (already closed: expired, withdrawn, answered); anything else keeps it to try again.
    mutating func sent(_ card: Confirmation, _ answer: CommandAnswer, status: Int, now: Date) {
        guard !isClosed(card.id) else { return }
        switch status {
        case 200:
            let line = Self.line(card, answer)
            close(card, badge: line.badge, tone: line.tone, text: line.text, now: now)
        case 404:
            close(card, badge: L("Troppo tardi"), tone: "warn", text: L("La richiesta era già chiusa: la tua risposta non è arrivata."), now: now)
        default:
            return
        }
        pending.removeAll { $0.id == card.id }
    }

    /// What the page draws: the cards waiting, the closed lines, chat titles and the page's words.
    func payload(titles: [String: String], now: Date) -> [String: Any] {
        let cards: [[String: Any]] = pending.map { card in
            var row: [String: Any] = ["id": card.id, "kind": card.kind.rawValue, "title": card.title, "body": card.body, "note": card.note,
                                      "buttons": card.buttons, "free": card.free, "left": left(card, now: now)]
            if let chat = card.chatID { row["chat"] = chat }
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
                     "elsewhereTitled": L("Arc aspetta una tua risposta in «{{title}}»"), "count": L("({{count}} in attesa)")]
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
        let minutes = max(1, (seconds - Int(now.timeIntervalSince(last.at)) + 59) / 60)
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
    /// Sends the answer (ArcActivity.send) and calls back with the host's status.
    var onAnswer: ((Confirmation, CommandAnswer, @escaping (Int) -> Void) -> Void)?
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
        push()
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
        guard let taken = board.take(body) else { return }
        onAnswer?(taken.card, taken.answer) { [weak self] status in
            guard let self else { return }
            self.board.sent(taken.card, taken.answer, status: status, now: Date())
            self.push()
        }
    }
}
