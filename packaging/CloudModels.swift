import Foundation

/// The cloud gate as the host reports it (`GET /earendel/status` → `cloud`, or
/// `GET /earendel/cloud`), and the texts the app shows for it. The engine decides everything;
/// nothing here guesses a state. Design: docs/design/cloud-models.md.

struct CloudChoice: Equatable {
    let name: String
    let label: String
    let provider: String
    /// Answered with the person's ChatGPT plan (`cloud/chatgpt/…`), not a key and a dollar budget.
    var plan: Bool = false
}

/// «Continua con ChatGPT» as the engine reports it (`GET /earendel/cloud` → `chatgpt`). Never a token.
struct ChatGPTAccount: Equatable {
    /// `disconnected`, `connecting`, `connected`, `plan_disabled` or `needs_sign_in`.
    let state: String
    let email: String?
    let planUsage: Bool
    let error: String?
    let usageURL: URL
    let limitReached: Bool

    init?(_ value: Any?) {
        guard let v = value as? [String: Any], let state = v["state"] as? String else { return nil }
        self.state = state
        email = (v["email"] as? String).flatMap { $0.isEmpty ? nil : $0 }
        planUsage = v["plan_usage"] as? Bool ?? false
        error = v["error"] as? String
        usageURL = (v["usage_url"] as? String).flatMap(URL.init(string:)) ?? URL(string: "https://chatgpt.com/settings/usage")!
        limitReached = v["limit_reached_at"] is NSNumber
    }

    var connected: Bool { state == "connected" || state == "plan_disabled" }
}

struct CloudPrice: Equatable {
    let id: String
    let label: String
    let input: Double?
    let output: Double?
    /// The price tier: from a prompt of `longFrom` tokens on, both prices times `longFactor`.
    var longFrom: Int? = nil
    var longFactor: Double? = nil

    /// The model as `POST /earendel/cloud/config` takes it back, its tier kept.
    var json: [String: Any] {
        var v: [String: Any] = ["id": id, "label": label, "input_per_mtok": input.map { $0 as Any } ?? NSNull(), "output_per_mtok": output.map { $0 as Any } ?? NSNull()]
        if let f = longFrom, let x = longFactor {
            v["long_from_tokens"] = f
            v["long_factor"] = x
        }
        return v
    }
}

struct CloudProvider: Equatable {
    let id: String
    let label: String
    let enabled: Bool
    let hasKey: Bool
    let models: [CloudPrice]
    /// Its address (an endpoint of one's own has none until given).
    var baseURL: String = ""
}

struct CloudState: Equatable {
    /// The key the host keeps for the chat the app has not created yet.
    static let newChat = "new"

    let enabled: Bool
    let budget: Double
    let spent: Double
    let calls: Int
    let active: Int
    let models: [CloudChoice]
    let chats: [String: String]
    let providers: [CloudProvider]
    let chatgpt: ChatGPTAccount?

    init?(_ value: Any?) {
        guard let v = value as? [String: Any], v["providers"] != nil else { return nil }
        enabled = v["enabled"] as? Bool ?? false
        budget = (v["daily_budget_usd"] as? NSNumber)?.doubleValue ?? 0
        let today = v["today"] as? [String: Any] ?? [:]
        spent = (today["spent_usd"] as? NSNumber)?.doubleValue ?? 0
        calls = (today["calls"] as? NSNumber)?.intValue ?? 0
        active = (v["active"] as? NSNumber)?.intValue ?? 0
        models = (v["models"] as? [[String: Any]] ?? []).compactMap { m in
            guard let name = m["name"] as? String, name.hasPrefix("cloud/") else { return nil }
            return CloudChoice(name: name, label: m["label"] as? String ?? name, provider: m["provider"] as? String ?? "",
                               plan: m["plan"] as? Bool ?? name.hasPrefix("cloud/chatgpt/"))
        }
        chatgpt = ChatGPTAccount(v["chatgpt"])
        chats = (v["chats"] as? [String: Any] ?? [:]).compactMapValues { $0 as? String }
        let raw = v["providers"] as? [String: Any] ?? [:]
        providers = ["anthropic", "openai", "xai", "custom"].compactMap { id in
            guard let p = raw[id] as? [String: Any] else { return nil }
            let prices = (p["models"] as? [[String: Any]] ?? []).compactMap { m -> CloudPrice? in
                guard let mid = m["id"] as? String else { return nil }
                return CloudPrice(id: mid, label: m["label"] as? String ?? mid,
                                  input: (m["input_per_mtok"] as? NSNumber)?.doubleValue, output: (m["output_per_mtok"] as? NSNumber)?.doubleValue,
                                  longFrom: (m["long_from_tokens"] as? NSNumber)?.intValue, longFactor: (m["long_factor"] as? NSNumber)?.doubleValue)
            }
            return CloudProvider(id: id, label: p["label"] as? String ?? id, enabled: p["enabled"] as? Bool ?? false,
                                 hasKey: p["has_key"] as? Bool ?? false, models: prices, baseURL: p["base_url"] as? String ?? "")
        }
    }

    /// The cloud model the chat uses, if the person chose one (`nil` chat: the new chat).
    func choice(for chat: String?) -> CloudChoice? {
        guard let name = chats[chat ?? Self.newChat] else { return nil }
        return models.first { $0.name == name } ?? CloudChoice(name: name, label: name, provider: "", plan: name.hasPrefix("cloud/chatgpt/"))
    }

    /// Something can be chosen: the gate is on and at least one model is usable.
    var choosable: Bool { enabled && !models.isEmpty }
}

/// "0,12 $" (Italian decimal comma; the providers bill in dollars).
func dollarsText(_ value: Double) -> String {
    let format = NumberFormatter()
    format.locale = L10n.locale
    format.numberStyle = .decimal
    format.minimumFractionDigits = 2
    format.maximumFractionDigits = 2
    return "\(format.string(from: NSNumber(value: max(0, value))) ?? "0,00") $"
}

/// "Oggi 0,12 $ di 2,00 $".
func cloudBudgetText(_ s: CloudState) -> String {
    L("Oggi \(dollarsText(s.spent)) di \(dollarsText(s.budget))")
}

/// Share of today's budget spent, 0...1.
func cloudBudgetFraction(_ s: CloudState) -> Double {
    guard s.budget > 0 else { return 1 }
    return min(1, max(0, s.spent / s.budget))
}

/// The status bar's cloud chip: `nil` hides it (cloud off and no request out). While a request is
/// out it says that data is leaving the Mac, whatever else is true.
func cloudChipText(_ s: CloudState?, chat: String?) -> String? {
    guard let s else { return nil }
    if s.active > 0 { return L("Dati in uscita dal Mac") }
    guard s.choosable else { return nil }
    if let c = s.choice(for: chat) {
        // The plan has its own limit, not the dollar budget (OpenAI's guidelines: "Using ChatGPT plan").
        return c.plan ? L("ChatGPT: \(c.label) · Usa il tuo piano") : L("Cloud: \(c.label) · \(cloudBudgetText(s))")
    }
    return L("Sul Mac")
}

/// The chip's tooltip: what the choice means for the person's data.
func cloudChipHelp(_ s: CloudState?, chat: String?) -> String {
    guard let s else { return "" }
    if s.active > 0 { return L("Una richiesta è in viaggio verso il fornitore cloud scelto.") }
    if let c = s.choice(for: chat), c.plan {
        return L("Questa chat usa \(c.label) con il tuo piano ChatGPT: i messaggi escono dal Mac verso OpenAI. Conta nel limite del piano, che vedi e cambi in ChatGPT › Impostazioni › Utilizzo. Per un nuovo progetto vuoto, Invia autorizza anche i file che il modello produrrà per quel lavoro.")
    }
    if let c = s.choice(for: chat) {
        let who = c.provider.isEmpty ? L("il fornitore") : c.provider
        return L("Questa chat usa \(c.label): i messaggi escono dal Mac verso \(who). Per un nuovo progetto vuoto, Invia autorizza anche i file che il modello produrrà per quel lavoro.")
    }
    return L("Questa chat resta sul Mac. Scegli un modello cloud solo se vuoi che i messaggi escano dal Mac.")
}

/// One line of the chip's menu: a model to choose (`name` nil: the Mac), or a section's title.
typealias CloudMenuItem = (title: String, name: String?, header: Bool)

/// The chip's menu: the local choice first, then the models with an API key, then the ChatGPT
/// plan's models under «Nel cloud · ChatGPT».
func cloudMenuItems(_ s: CloudState) -> [CloudMenuItem] {
    var items: [CloudMenuItem] = [(L("Sul Mac (Arc, niente esce dal Mac)"), nil, false)]
    if !s.models.isEmpty {
        items.append((L("Nuovo progetto vuoto: con Invia autorizzi la richiesta e i file che il modello produrrà solo per quel lavoro."), nil, true))
    }
    for m in s.models where !m.plan {
        items.append((L("\(m.label) · \(m.provider) (cloud, esce dal Mac)"), m.name, false))
    }
    let plan = s.models.filter(\.plan)
    if !plan.isEmpty {
        items.append((L("Nel cloud · ChatGPT"), nil, true))
        for m in plan {
            items.append((L("\(m.label) (con il tuo piano, esce dal Mac)"), m.name, false))
        }
    }
    return items
}

// MARK: - Impostazioni › Fornitori › Account

/// The ChatGPT row's description.
func chatgptRowText(_ a: ChatGPTAccount?, cloudOn: Bool) -> String {
    guard let a else { return L("Non disponibile con questo motore dei modelli.") }
    let who = a.email.map { L(" come \($0)") } ?? ""
    switch a.state {
    case "connecting":
        return L("Accedi a ChatGPT nel browser che si è aperto, poi torna qui.")
    case "connected":
        var text = L("Collegato\(who). Le chat possono usare il tuo piano: conta nel limite del piano, non nel budget in dollari.")
        if !cloudOn { text += L(" Accendi «Usa i modelli cloud» per sceglierli nella chat.") }
        if a.limitReached { text = L("Limite di utilizzo raggiunto\(who): controllalo in ChatGPT › Impostazioni › Utilizzo.") }
        return text
    case "plan_disabled":
        return L("Collegato\(who), ma senza il permesso di usare il piano: le chat non possono usarlo. Ricollega e consenti «Usa il tuo piano ChatGPT».")
    case "needs_sign_in":
        return L("L’accesso\(who) è scaduto o è stato revocato: ricollega l’account.")
    default:
        let base = L("Usa il tuo abbonamento ChatGPT Plus o Pro nelle chat, senza chiave API.")
        return a.error.map { L("\(base) Ultimo tentativo: \($0).") } ?? base
    }
}

/// The ChatGPT row's sign-in button (hidden while fully connected; «Scollega» is a button of its own).
func chatgptButtonTitle(_ a: ChatGPTAccount?) -> String {
    guard let a else { return L("Continua con ChatGPT") }
    switch a.state {
    case "connected": return L("Ricollega")
    case "connecting": return L("Riprova")
    case "plan_disabled", "needs_sign_in": return L("Ricollega")
    default: return L("Continua con ChatGPT")
    }
}

/// "2,00 $ / 10,00 $ per milione di token", or why the model cannot be used.
func cloudPriceText(_ p: CloudPrice) -> String {
    guard let i = p.input, let o = p.output else { return L("prezzo mancante: non verrà usato") }
    let base = L("\(dollarsText(i)) / \(dollarsText(o)) per milione di token")
    guard let f = p.longFrom, let x = p.longFactor else { return base }
    let factor = L10n.number(x, digits: x == x.rounded() ? 0 : 1)
    return L("\(base); ×\(factor) da \(f.formatted(.number.locale(L10n.locale))) token di prompt")
}

/// An optional price tier typed in the Modelli cloud window: both empty is no tier; a threshold of
/// 1,000 tokens or more with a factor from 1 to 10 is one; anything else is refused (`ok` false).
func parseTier(_ from: String, _ factor: String) -> (ok: Bool, tier: (Int, Double)?) {
    let f = from.trimmingCharacters(in: .whitespaces).replacingOccurrences(of: ".", with: "").replacingOccurrences(of: "k", with: "000")
    let x = factor.trimmingCharacters(in: .whitespaces).replacingOccurrences(of: "×", with: "").replacingOccurrences(of: ",", with: ".")
    if f.isEmpty && x.isEmpty { return (true, nil) }
    guard let n = Int(f), n >= 1000, let m = Double(x), (1...10).contains(m) else { return (false, nil) }
    return (true, (n, m))
}

/// A budget typed by the person ("2", "2,5", "2.50"), 0...500 dollars.
func parseBudget(_ text: String) -> Double? {
    let t = text.trimmingCharacters(in: .whitespaces).replacingOccurrences(of: "$", with: "")
        .trimmingCharacters(in: .whitespaces).replacingOccurrences(of: ",", with: ".")
    guard let v = Double(t), v.isFinite, (0...500).contains(v) else { return nil }
    return v
}

/// A model id as providers write them (the engine checks again).
func cloudModelIDValid(_ id: String) -> Bool {
    (1...80).contains(id.count) && id.allSatisfy { $0.isASCII && ($0.isLetter || $0.isNumber || ".-_:".contains($0)) }
}

/// Each provider's official price page (checked 2026-11-01), where model names and prices are copied
/// from into the Modelli cloud window.
func cloudPricingURL(_ provider: String) -> URL? {
    switch provider {
    case "anthropic": return URL(string: "https://platform.claude.com/docs/en/about-claude/pricing")
    case "openai": return URL(string: "https://developers.openai.com/api/docs/pricing")
    case "xai": return URL(string: "https://docs.x.ai/docs/models")
    default: return nil
    }
}

// MARK: - «Collega» (final26 point 25)

/// One model a provider offers for the saved key (`POST /earendel/cloud/connect` → models): its
/// readable name, a line about it and its price from Earendel's verified table. The person never
/// types a name or a price.
struct CloudOffer: Equatable {
    let id: String
    let label: String
    let about: String
    let input: Double
    let output: Double
    let priceKnown: Bool
    let suggested: Bool
    var chosen: Bool

    init?(_ value: [String: Any]) {
        guard let id = value["id"] as? String, cloudModelIDValid(id),
              let input = (value["input_per_mtok"] as? NSNumber)?.doubleValue, let output = (value["output_per_mtok"] as? NSNumber)?.doubleValue else { return nil }
        self.id = id
        label = String((value["label"] as? String).flatMap { $0.isEmpty ? nil : $0 }?.prefix(80) ?? Substring(id))
        // The verified table's Italian line, in Earendel's language (Localizable.strings, like the models' catalog).
        about = String(catalogText(value["about"] as? String ?? "").prefix(200))
        self.input = input
        self.output = output
        priceKnown = value["price_known"] as? Bool ?? false
        suggested = value["default"] as? Bool ?? false
        chosen = value["chosen"] as? Bool ?? false
    }

    static func list(_ value: [String: Any]?) -> [CloudOffer]? {
        (value?["models"] as? [[String: Any]]).map { $0.compactMap(CloudOffer.init) }
    }

    /// "$4 / $20 per milione di token · consigliato"
    var priceLine: String {
        let price = L("\(dollarsText(input)) / \(dollarsText(output)) per milione di token (ingresso / uscita)") + (priceKnown ? "" : L(", prezzo prudente"))
        // Each part a sentence of its own, ending with its full stop.
        return [about, price, suggested ? L("Consigliato dal fornitore") : ""].map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
            .map { $0.hasSuffix(".") ? $0 : $0 + "." }.joined(separator: " ")
    }
}

/// The models to save after a choice: only id and name; the engine prices them from its table.
func cloudChoice(_ offers: [CloudOffer]) -> [[String: Any]] {
    offers.filter(\.chosen).map { ["id": $0.id, "label": $0.label] }
}

/// The budget's quick choices, in dollars a day; anything else is «Altro».
let cloudBudgetChoices: [Double] = [1, 5, 20]
