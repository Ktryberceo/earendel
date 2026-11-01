import Foundation

/// The cloud gate as the host reports it (`GET /earendel/status` → `cloud`, or
/// `GET /earendel/cloud`), and the texts the app shows for it. The engine decides everything;
/// nothing here guesses a state. Design: docs/design/cloud-models.md.

struct CloudChoice: Equatable {
    let name: String
    let label: String
    let provider: String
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
            return CloudChoice(name: name, label: m["label"] as? String ?? name, provider: m["provider"] as? String ?? "")
        }
        chats = (v["chats"] as? [String: Any] ?? [:]).compactMapValues { $0 as? String }
        let raw = v["providers"] as? [String: Any] ?? [:]
        providers = ["anthropic", "openai", "xai"].compactMap { id in
            guard let p = raw[id] as? [String: Any] else { return nil }
            let prices = (p["models"] as? [[String: Any]] ?? []).compactMap { m -> CloudPrice? in
                guard let mid = m["id"] as? String else { return nil }
                return CloudPrice(id: mid, label: m["label"] as? String ?? mid,
                                  input: (m["input_per_mtok"] as? NSNumber)?.doubleValue, output: (m["output_per_mtok"] as? NSNumber)?.doubleValue,
                                  longFrom: (m["long_from_tokens"] as? NSNumber)?.intValue, longFactor: (m["long_factor"] as? NSNumber)?.doubleValue)
            }
            return CloudProvider(id: id, label: p["label"] as? String ?? id, enabled: p["enabled"] as? Bool ?? false,
                                 hasKey: p["has_key"] as? Bool ?? false, models: prices)
        }
    }

    /// The cloud model the chat uses, if the person chose one (`nil` chat: the new chat).
    func choice(for chat: String?) -> CloudChoice? {
        guard let name = chats[chat ?? Self.newChat] else { return nil }
        return models.first { $0.name == name } ?? CloudChoice(name: name, label: name, provider: "")
    }

    /// Something can be chosen: the gate is on and at least one model is usable.
    var choosable: Bool { enabled && !models.isEmpty }
}

/// "0,12 $" (Italian decimal comma; the providers bill in dollars).
func dollarsText(_ value: Double) -> String {
    let format = NumberFormatter()
    format.locale = Locale(identifier: "it_IT")
    format.numberStyle = .decimal
    format.minimumFractionDigits = 2
    format.maximumFractionDigits = 2
    return "\(format.string(from: NSNumber(value: max(0, value))) ?? "0,00") $"
}

/// "Oggi 0,12 $ di 2,00 $".
func cloudBudgetText(_ s: CloudState) -> String {
    "Oggi \(dollarsText(s.spent)) di \(dollarsText(s.budget))"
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
    if s.active > 0 { return "Dati in uscita dal Mac" }
    guard s.choosable else { return nil }
    if let c = s.choice(for: chat) {
        return "Cloud: \(c.label) · \(cloudBudgetText(s))"
    }
    return "Sul Mac"
}

/// The chip's tooltip: what the choice means for the person's data.
func cloudChipHelp(_ s: CloudState?, chat: String?) -> String {
    guard let s else { return "" }
    if s.active > 0 { return "Una richiesta è in viaggio verso il fornitore cloud scelto." }
    if let c = s.choice(for: chat) {
        let who = c.provider.isEmpty ? "il fornitore" : c.provider
        return "Questa chat usa \(c.label): i messaggi escono dal Mac verso \(who). I progetti restano sempre sul Mac."
    }
    return "Questa chat resta sul Mac. Scegli un modello cloud solo se vuoi che i messaggi escano dal Mac."
}

/// The chip's menu: the local choice first, then each usable cloud model.
func cloudMenuItems(_ s: CloudState) -> [(title: String, name: String?)] {
    var items: [(title: String, name: String?)] = [("Sul Mac (Arc, niente esce dal Mac)", nil)]
    for m in s.models {
        items.append(("\(m.label) · \(m.provider) (cloud, esce dal Mac)", m.name))
    }
    return items
}

/// "2,00 $ / 10,00 $ per milione di token", or why the model cannot be used.
func cloudPriceText(_ p: CloudPrice) -> String {
    guard let i = p.input, let o = p.output else { return "prezzo mancante: non verrà usato" }
    let base = "\(dollarsText(i)) / \(dollarsText(o)) per milione di token"
    guard let f = p.longFrom, let x = p.longFactor else { return base }
    let factor = x == x.rounded() ? String(Int(x)) : String(format: "%.1f", x).replacingOccurrences(of: ".", with: ",")
    return "\(base); ×\(factor) da \(f.formatted(.number.locale(Locale(identifier: "it_IT")))) token di prompt"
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
        about = String((value["about"] as? String ?? "").prefix(200))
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
        let price = "\(dollarsText(input)) / \(dollarsText(output)) per milione di token (ingresso / uscita)"
        return [about, price + (priceKnown ? "" : ", prezzo prudente"), suggested ? "Consigliato dal fornitore." : ""].filter { !$0.isEmpty }.joined(separator: " ")
    }
}

/// The models to save after a choice: only id and name; the engine prices them from its table.
func cloudChoice(_ offers: [CloudOffer]) -> [[String: Any]] {
    offers.filter(\.chosen).map { ["id": $0.id, "label": $0.label] }
}

/// The budget's quick choices, in dollars a day; anything else is «Altro».
let cloudBudgetChoices: [Double] = [1, 5, 20]
