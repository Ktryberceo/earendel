import Foundation

/// Checks of CloudModels.swift's pure logic (tests/test_cloud_swift.py compiles and runs it).
@main
enum CloudCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    static func main() {
        let price = CloudPrice(id: "test", label: "test", input: 1, output: 1, longFrom: 1000, longFactor: 1e100)
        expect(cloudPriceText(price).contains("×"), "a large reported price factor can be shown")
        expect(CloudState(nil) == nil && CloudState(["enabled": true]) == nil, "no gate without providers (Ollama, old engine)")
        let off: [String: Any] = ["enabled": false, "providers": [:], "models": [], "daily_budget_usd": 2.0, "active": 0]
        let offState = CloudState(off)!
        expect(!offState.choosable, "off: nothing to choose")
        expect(cloudChipText(offState, chat: "a") == nil, "off and quiet: no chip")
        expect(cloudChipText(nil, chat: "a") == nil, "no gate: no chip")

        let on: [String: Any] = [
            "enabled": true, "daily_budget_usd": 2.0, "active": 0,
            "today": ["spent_usd": 0.1234, "calls": 3],
            "models": [["name": "cloud/anthropic/claude-sonnet-5-5", "label": "Claude Sonnet 5.5", "provider": "Anthropic"]],
            "chats": ["a": "cloud/anthropic/claude-sonnet-5-5", "new": "cloud/anthropic/claude-sonnet-5-5"],
            "providers": ["anthropic": ["label": "Anthropic", "enabled": true, "has_key": true,
                                        "models": [["id": "claude-sonnet-5-5", "label": "Claude Sonnet 5.5", "input_per_mtok": 2, "output_per_mtok": 10]]],
                          "openai": ["label": "OpenAI", "enabled": false, "has_key": false, "models": [["id": "gpt-x", "label": "gpt-x"]]],
                          "xai": ["label": "xAI", "enabled": false, "has_key": false,
                                  "models": [["id": "grok-4.3", "label": "Grok 4.3", "input_per_mtok": 1.25, "output_per_mtok": 2.5]]]],
        ]
        let s = CloudState(on)!
        expect(s.choosable && s.calls == 3, "on")
        expect(s.choice(for: "a")?.label == "Claude Sonnet 5.5", "chat a chose Sonnet")
        expect(s.choice(for: "b") == nil, "chat b stays on the Mac")
        expect(s.choice(for: nil)?.name == "cloud/anthropic/claude-sonnet-5-5", "the new chat's choice")
        expect(dollarsText(0.1234) == "0,12 $", "dollars: \(dollarsText(0.1234))")
        expect(cloudBudgetText(s) == "Oggi 0,12 $ di 2,00 $", "budget: \(cloudBudgetText(s))")
        expect(abs(cloudBudgetFraction(s) - 0.0617) < 0.001, "fraction")
        expect(cloudChipText(s, chat: "a") == "Cloud: Claude Sonnet 5.5 · Oggi 0,12 $ di 2,00 $", "chip: \(cloudChipText(s, chat: "a") ?? "nil")")
        expect(cloudChipText(s, chat: "b") == "Sul Mac", "chip on a local chat")
        expect(cloudChipHelp(s, chat: "a").contains("escono dal Mac verso Anthropic"), "help says where data goes")
        var leaving = on
        leaving["active"] = 1
        expect(cloudChipText(CloudState(leaving)!, chat: "b") == "Dati in uscita dal Mac", "leaving wins over everything")
        var leavingOff = off
        leavingOff["active"] = 1
        expect(cloudChipText(CloudState(leavingOff)!, chat: nil) == "Dati in uscita dal Mac", "even with the gate just turned off")

        let menu = cloudMenuItems(s)
        expect(menu.count == 3 && menu[0].name == nil && menu[0].title.hasPrefix("Sul Mac"), "local first")
        expect(menu[1].header && menu[1].title.contains("solo per quel lavoro") && menu[2].name == "cloud/anthropic/claude-sonnet-5-5" && menu[2].title.contains("esce dal Mac"), "cloud items say so")

        expect(s.providers.map(\.id) == ["anthropic", "openai", "xai"], "providers in order")
        expect(cloudPriceText(s.providers[2].models[0]) == "1,25 $ / 2,50 $ per milione di token", "xAI price")
        expect(cloudPriceText(s.providers[0].models[0]) == "2,00 $ / 10,00 $ per milione di token", "price")
        expect(cloudPriceText(s.providers[1].models[0]).contains("non verrà usato"), "no price, not used")

        expect(parseBudget("2") == 2 && parseBudget("2,5") == 2.5 && parseBudget(" 3.25 $") == 3.25, "budget parsing")
        expect(parseBudget("-1") == nil && parseBudget("501") == nil && parseBudget("due") == nil, "bad budgets")
        expect(cloudModelIDValid("gpt-4.1-mini") && !cloudModelIDValid("a/b") && !cloudModelIDValid(""), "model ids")
        for id in ["anthropic", "openai", "xai"] {
            expect(cloudPricingURL(id)?.scheme == "https", "\(id) has its official price page")
        }
        expect(cloudPricingURL("other") == nil, "no page for an unknown provider")
        let haiku = CloudPrice(id: "claude-haiku-5-5", label: "Claude Haiku 5.5", input: 0.10, output: 0.50, longFrom: 100_001, longFactor: 5)
        expect(cloudPriceText(haiku) == "0,10 $ / 0,50 $ per milione di token; ×5 da 100.001 token di prompt", "tier: \(cloudPriceText(haiku))")
        expect(haiku.json["long_from_tokens"] as? Int == 100_001 && haiku.json["long_factor"] as? Double == 5, "the tier is sent back with the list")
        expect(s.providers[2].models[0].json["long_factor"] == nil, "no tier, none sent")
        let none = parseTier("", "")
        expect(none.ok && none.tier == nil, "no tier")
        let k = parseTier("200k", "2")
        expect(k.ok && k.tier?.0 == 200_000 && k.tier?.1 == 2, "200k ×2")
        let dotted = parseTier("272.000", "1,5")
        expect(dotted.ok && dotted.tier?.0 == 272_000 && dotted.tier?.1 == 1.5, "272.000 ×1,5")
        for (f, x) in [("1000", ""), ("", "2"), ("10", "2"), ("200000", "50")] {
            expect(!parseTier(f, x).ok, "refused: \(f) \(x)")
        }
        // «Collega»: the provider's models with the table's prices; only id and name are saved.
        let offers = CloudOffer.list(["models": [
            ["id": "claude-opus-5-5", "label": "Claude Opus 5.5", "about": "Per la maggior parte dei lavori.", "input_per_mtok": 4, "output_per_mtok": 20, "price_known": true, "default": true, "chosen": false],
            ["id": "claude-new-7", "label": "Claude New 7", "input_per_mtok": 10, "output_per_mtok": 50, "price_known": false],
            ["id": "bad id with spaces", "input_per_mtok": 1, "output_per_mtok": 1],
        ]])!
        expect(offers.map(\.id) == ["claude-opus-5-5", "claude-new-7"], "offers: \(offers.map(\.id))")
        expect(offers[0].priceLine.contains("Consigliato") && !offers[0].priceLine.contains("prudente") && offers[1].priceLine.contains("prezzo prudente"), "price lines")
        // final27d: «… (ingresso / uscita) Consigliato dal fornitore.» lacked its full stop.
        expect(offers[0].priceLine == "Per la maggior parte dei lavori. 4,00 $ / 20,00 $ per milione di token (ingresso / uscita). Consigliato dal fornitore.",
               "suggested line: \(offers[0].priceLine)")
        expect(offers[1].priceLine == "10,00 $ / 50,00 $ per milione di token (ingresso / uscita), prezzo prudente.", "unknown line: \(offers[1].priceLine)")
        let bare = CloudOffer(["id": "m", "about": "Senza punto", "input_per_mtok": 1, "output_per_mtok": 2, "price_known": true])!
        expect(bare.priceLine == "Senza punto. 1,00 $ / 2,00 $ per milione di token (ingresso / uscita).", "about gets its stop: \(bare.priceLine)")
        var picked = offers
        picked[1].chosen = true
        let saved = cloudChoice(picked)
        expect(saved.count == 1 && saved[0]["id"] as? String == "claude-new-7" && saved[0]["input_per_mtok"] == nil, "only id and name are sent: \(saved)")
        expect(cloudBudgetChoices == [1, 5, 20], "budget choices")
        // «Continua con ChatGPT»: the account row and the plan's models under their own heading.
        var plan = on
        plan["models"] = [["name": "cloud/anthropic/claude-sonnet-5-5", "label": "Claude Sonnet 5.5", "provider": "Anthropic"],
                          ["name": "cloud/chatgpt/gpt-test", "label": "GPT Test", "provider": "ChatGPT", "plan": true]]
        plan["chats"] = ["p": "cloud/chatgpt/gpt-test"]
        plan["chatgpt"] = ["state": "connected", "email": "persona@example.com", "plan_usage": true, "usage_url": "https://chatgpt.com/settings/usage"]
        let ps = CloudState(plan)!
        expect(ps.chatgpt?.connected == true && ps.chatgpt?.email == "persona@example.com", "account parsed")
        expect(ps.choice(for: "p")?.plan == true && ps.choice(for: "p")?.label == "GPT Test", "a plan choice")
        expect(cloudChipText(ps, chat: "p") == "ChatGPT: GPT Test · Usa il tuo piano", "plan chip: \(cloudChipText(ps, chat: "p") ?? "nil")")
        expect(cloudChipHelp(ps, chat: "p").contains("Utilizzo") && !cloudChipHelp(ps, chat: "p").contains("$"), "the plan's limit, not dollars")
        let pm = cloudMenuItems(ps)
        expect(pm.map(\.title) == ["Sul Mac (Arc, niente esce dal Mac)", "Nuovo progetto vuoto: con Invia autorizzi la richiesta e i file che il modello produrrà solo per quel lavoro.", "Claude Sonnet 5.5 · Anthropic (cloud, esce dal Mac)", "Nel cloud · ChatGPT", "GPT Test (con il tuo piano, esce dal Mac)"],
               "menu: \(pm.map(\.title))")
        expect(pm[3].header && pm[3].name == nil && !pm[4].header && pm[4].name == "cloud/chatgpt/gpt-test", "heading, then the plan's model")
        expect(!cloudMenuItems(s).contains { $0.title == "Nel cloud · ChatGPT" }, "no ChatGPT heading without its models")
        expect(chatgptButtonTitle(ps.chatgpt) == "Ricollega" && chatgptButtonTitle(nil) == "Continua con ChatGPT", "button")
        expect(chatgptRowText(ps.chatgpt, cloudOn: true).hasPrefix("Collegato come persona@example.com"), "row: \(chatgptRowText(ps.chatgpt, cloudOn: true))")
        expect(chatgptRowText(ps.chatgpt, cloudOn: false).contains("Usa i modelli cloud"), "says the switch is off")
        for (state, button) in [("disconnected", "Continua con ChatGPT"), ("connecting", "Riprova"), ("plan_disabled", "Ricollega"), ("needs_sign_in", "Ricollega")] {
            let a = ChatGPTAccount(["state": state])
            expect(chatgptButtonTitle(a) == button && !chatgptRowText(a, cloudOn: true).isEmpty, state)
        }
        let limited = ChatGPTAccount(["state": "connected", "plan_usage": true, "limit_reached_at": 1_800_000_000])
        expect(chatgptRowText(limited, cloudOn: true).contains("Limite di utilizzo"), "limit reached")
        expect(chatgptRowText(ChatGPTAccount(["state": "disconnected", "error": "nonce"]), cloudOn: true).contains("Ultimo tentativo: nonce"), "last error")
        expect(ChatGPTAccount(["label": "x"]) == nil && CloudState(on)?.chatgpt == nil, "old engine: no row state")
        print("PASS: cloud logic")
    }
}
