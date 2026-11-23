import Cocoa

/// The providers' icons (t3code-inspired proposal, output/t3code-design/proposta.md): generic
/// monograms drawn by Earendel, not the providers' logos (none of their brand pages allows a logo
/// without asking, §4). Arc has Earendel's four-point star; a cloud provider's icon carries a small
/// cloud: the messages of its chats leave the Mac. The chat's selector shows the same drawings
/// (packaging/provider-icons/*.svg, host/crates/host/src/provider_icons.rs).
enum ProviderIcon {
    /// The family of a model name: `cloud/<family>/<id>`, else Arc's.
    static func family(of name: String) -> String {
        guard name.hasPrefix("cloud/") else { return "arc" }
        let family = name.dropFirst(6).split(separator: "/").first.map(String.init) ?? ""
        return family.isEmpty ? "arc" : family
    }

    static func color(_ family: String) -> NSColor {
        switch family {
        case "arc": return rgb(0x081321)
        case "anthropic": return rgb(0x7a5c44)
        case "openai", "chatgpt": return rgb(0x3f4f5c)
        case "xai": return rgb(0x2b2f36)
        default: return rgb(0x466a5a)
        }
    }

    static func letter(_ family: String) -> String? {
        switch family {
        case "anthropic": return "A"
        case "openai", "chatgpt": return "O"
        case "xai": return "x"
        default: return nil
        }
    }

    static func image(_ family: String, size: CGFloat = 28) -> NSImage {
        let image = NSImage(size: NSSize(width: size, height: size), flipped: true) { rect in
            let unit = rect.width / 64
            color(family).setFill()
            NSBezierPath(roundedRect: rect, xRadius: 15 * unit, yRadius: 15 * unit).fill()
            if family == "arc" {
                star(unit).fill()
            } else if let letter = letter(family) {
                let font = NSFont.systemFont(ofSize: 30 * unit, weight: .semibold)
                let text = NSAttributedString(string: letter, attributes: [.font: font, .foregroundColor: NSColor.white])
                let bounds = text.size()
                text.draw(at: NSPoint(x: 30 * unit - bounds.width / 2, y: 32 * unit - bounds.height / 2))
            } else {
                NSColor.white.setStroke()
                for y in [14.0, 31.0] {
                    let box = NSBezierPath(roundedRect: NSRect(x: 15 * unit, y: y * unit, width: 30 * unit, height: 12 * unit), xRadius: 3.5 * unit, yRadius: 3.5 * unit)
                    box.lineWidth = 3.2 * unit
                    box.stroke()
                }
            }
            if family != "arc" {
                rgb(0xf2f5f7).setFill()
                NSBezierPath(ovalIn: NSRect(x: 34.5 * unit, y: 34.5 * unit, width: 25 * unit, height: 25 * unit)).fill()
                rgb(0x5b6876).setFill()
                for oval in [NSRect(x: 39 * unit, y: 44.5 * unit, width: 8 * unit, height: 7.5 * unit),
                             NSRect(x: 42.5 * unit, y: 40.5 * unit, width: 9 * unit, height: 9 * unit),
                             NSRect(x: 47 * unit, y: 44 * unit, width: 6.5 * unit, height: 8 * unit)] {
                    NSBezierPath(ovalIn: oval).fill()
                }
            }
            return true
        }
        image.accessibilityDescription = family == "arc" ? "Arc" : L("\(ProviderIcon.letter(family) ?? "Endpoint"), nel cloud")
        return image
    }

    private static func star(_ unit: CGFloat) -> NSBezierPath {
        rgb(0xc7e6f3).setFill()
        let path = NSBezierPath()
        let c = 32 * unit, r = 24 * unit, w = 6 * unit
        path.move(to: NSPoint(x: c, y: c - r))
        path.curve(to: NSPoint(x: c + r, y: c), controlPoint1: NSPoint(x: c + w * 0.3, y: c - w), controlPoint2: NSPoint(x: c + w, y: c - w * 0.3))
        path.curve(to: NSPoint(x: c, y: c + r), controlPoint1: NSPoint(x: c + w, y: c + w * 0.3), controlPoint2: NSPoint(x: c + w * 0.3, y: c + w))
        path.curve(to: NSPoint(x: c - r, y: c), controlPoint1: NSPoint(x: c - w * 0.3, y: c + w), controlPoint2: NSPoint(x: c - w, y: c + w * 0.3))
        path.curve(to: NSPoint(x: c, y: c - r), controlPoint1: NSPoint(x: c - w, y: c - w * 0.3), controlPoint2: NSPoint(x: c - w * 0.3, y: c - w))
        path.close()
        return path
    }

    private static func rgb(_ value: Int) -> NSColor {
        NSColor(srgbRed: CGFloat((value >> 16) & 0xff) / 255, green: CGFloat((value >> 8) & 0xff) / 255, blue: CGFloat(value & 0xff) / 255, alpha: 1)
    }
}

/// One provider in Impostazioni › Fornitori: its icon, name, a chip for how it is reached, one line
/// of state and its switch or button; the chevron opens its rows below (key, «Collega», models).
final class SettingsProviderCard: NSStackView {
    let id: String
    let header: SettingsRow
    let body = NSStackView()
    let chevron = SettingsControl.button("") as! SettingsButton
    let actions = NSStackView()
    /// Questo Mac opens Modelli instead of rows of its own.
    var onOpen: (() -> Void)?

    init(id: String, title: String, chip: String?, rows: [NSView]) {
        self.id = id
        actions.orientation = .horizontal
        actions.spacing = 8
        actions.alignment = .centerY
        header = SettingsRow(title: title, detail: "", control: actions, accessory: chip.map { SettingsBadge($0) },
                             image: ProviderIcon.image(id == "mac" ? "arc" : id))
        super.init(frame: .zero)
        orientation = .vertical
        alignment = .leading
        spacing = 0
        translatesAutoresizingMaskIntoConstraints = false
        identifier = NSUserInterfaceItemIdentifier("provider-\(id)")
        chevron.symbol = "chevron.right"
        chevron.role = .link
        chevron.target = self
        chevron.action = #selector(toggle(_:))
        chevron.setAccessibilityLabel(L("Apri \(title)"))
        chevron.identifier = NSUserInterfaceItemIdentifier("open-\(id)")
        actions.addArrangedSubview(chevron)
        addArrangedSubview(header)
        header.widthAnchor.constraint(equalTo: widthAnchor).isActive = true
        body.orientation = .vertical
        body.alignment = .leading
        body.spacing = 0
        body.isHidden = true
        body.translatesAutoresizingMaskIntoConstraints = false
        for row in rows {
            let rule = SettingsSeparator()
            body.addArrangedSubview(rule)
            rule.widthAnchor.constraint(equalTo: body.widthAnchor).isActive = true
            body.addArrangedSubview(row)
            row.widthAnchor.constraint(equalTo: body.widthAnchor).isActive = true
        }
        addArrangedSubview(body)
        // The rows line up under the name, past the icon.
        body.leadingAnchor.constraint(equalTo: leadingAnchor, constant: SettingsStyle.rowInset.left + 28 + 10 - SettingsStyle.rowInset.left).isActive = true
        body.trailingAnchor.constraint(equalTo: trailingAnchor).isActive = true
    }

    required init?(coder: NSCoder) { nil }

    var isOpen: Bool { !body.isHidden }

    /// The action beside the chevron: a switch or a button, or nothing.
    func setAction(_ view: NSView?) {
        for old in actions.arrangedSubviews where old !== chevron { actions.removeArrangedSubview(old); old.removeFromSuperview() }
        if let view { actions.insertArrangedSubview(view, at: 0) }
    }

    func open(_ open: Bool) {
        body.isHidden = !open
        chevron.symbol = open ? "chevron.down" : "chevron.right"
    }

    @objc func toggle(_ sender: Any?) {
        if let onOpen { return onOpen() }
        open(!isOpen)
    }
}

/// Impostazioni › Fornitori (t3code-inspired proposal, approved 2026-11-23): one list instead of
/// Account, Chiavi API and Endpoint personalizzati. Questo Mac, ChatGPT with the plan, Anthropic,
/// OpenAI and xAI with a key, a compatible endpoint; then the cloud's switch and budget. The rows
/// inside each card are the ones the pages had (CloudSettingsView, ProviderAccounts): same actions,
/// same requests to `/earendel/cloud…`; only the layout is new.
final class ProvidersPage: NSView {
    let cloud: CloudSettingsView
    let custom: CloudSettingsView
    private(set) var accounts: ProviderAccounts!
    private let client: WorkspaceClient
    private(set) var page: SettingsPageView!
    private(set) var cards: [String: SettingsProviderCard] = [:]
    /// Questo Mac's chevron: Impostazioni › Modelli › Sul Mac (the settings window sets it).
    var onModels: (() -> Void)?
    /// «Collega» on a card without a key opens it.
    private var connectButtons: [String: SettingsButton] = [:]

    init(client: WorkspaceClient, cloud: CloudSettingsView, custom: CloudSettingsView) {
        self.client = client
        self.cloud = cloud
        self.custom = custom
        super.init(frame: .zero)
        accounts = ProviderAccounts(client: client, host: self) { [weak self] in self?.reloadAccounts() }
        accounts.onState = { [weak self] in self?.refresh() }
        cloud.onRender = { [weak self] in self?.refresh() }
        custom.onRender = { [weak self] in self?.refresh() }
        build()
    }

    required init?(coder: NSCoder) { nil }

    private func build() {
        let mac = SettingsProviderCard(id: "mac", title: L("Questo Mac"), chip: L("incluso"), rows: [])
        mac.onOpen = { [weak self] in self?.onModels?() }
        mac.chevron.setAccessibilityLabel(L("Apri i modelli di Arc"))
        mac.header.say(L("Arc Light, Medium e Heavy, senza internet."))
        accounts.chatgptRow.titleLabel.stringValue = L("Account")
        let chatgpt = SettingsProviderCard(id: "chatgpt", title: "ChatGPT", chip: L("piano Plus/Pro"), rows: [accounts.chatgptRow])
        var list: [SettingsProviderCard] = [mac, chatgpt]
        for (id, title) in [("anthropic", "Anthropic"), ("openai", "OpenAI"), ("xai", "xAI")] {
            guard let s = cloud.sections[id] else { continue }
            var rows: [NSView] = [s.createRow, s.keyRow, s.connectRow, s.modelsSlot].compactMap { $0 }
            if id == "anthropic" {
                rows.append(SettingsRow(title: L("Abbonamento Claude"), detail: L("Anthropic non consente di usarlo in altre app: qui serve la chiave."), control: nil))
            }
            list.append(SettingsProviderCard(id: id, title: title, chip: L("chiave API"), rows: rows))
        }
        if let s = custom.sections["custom"] {
            let rows: [NSView] = [custom.addressRow, s.keyRow, s.connectRow, s.modelsSlot].compactMap { $0 }
            list.append(SettingsProviderCard(id: "custom", title: L("Endpoint compatibile"), chip: nil, rows: rows))
        }
        for card in list { cards[card.id] = card }
        for id in ["openai", "xai", "custom"] {
            let button = SettingsControl.button(id == "custom" ? L("Imposta") : L("Collega")) as! SettingsButton
            button.identifier = NSUserInterfaceItemIdentifier("start-\(id)")
            button.target = self
            button.action = #selector(startPressed(_:))
            connectButtons[id] = button
        }
        let providers = SettingsGroup(L("Fornitori"), list)
        providers.header.isHidden = true
        var cloudRows: [NSView] = [cloud.masterRow]
        if let budget = cloud.budgetRow { cloudRows.append(budget) }
        if let spent = cloud.spentRow { cloudRows.append(spent) }
        let cloudGroup = SettingsGroup(L("Cloud"), footnote: L("Finito il budget, le chat cloud rispondono con Arc sul Mac fino a domani."), cloudRows)
        page = SettingsPageView(title: L("Fornitori"), summary: L("Da dove arrivano i modelli di Arc."), groups: [providers, cloudGroup])
        page.stack.arrangedSubviews.first?.isHidden = true
        addSubview(page)
        NSLayoutConstraint.activate([
            page.topAnchor.constraint(equalTo: topAnchor), page.bottomAnchor.constraint(equalTo: bottomAnchor),
            page.leadingAnchor.constraint(equalTo: leadingAnchor), page.trailingAnchor.constraint(equalTo: trailingAnchor),
        ])
        refresh()
    }

    /// Reads the accounts and the cloud's settings again (the window calls it when the page opens).
    func reload() {
        reloadAccounts()
        cloud.reload()
        custom.reload()
    }

    private func reloadAccounts() {
        client.request("GET", "/earendel/cloud") { [weak self] code, value in
            guard let self else { return }
            if code == 200, let s = CloudState(value) {
                self.accounts.render(s)
            } else {
                self.accounts.render(nil)
                self.accounts.chatgptRow.say(code == 404 ? L("Il motore dei modelli in uso non ha il cloud (serve il motore integrato di Earendel).") : L("Account non disponibili (\(code))."), problem: true)
            }
        }
    }

    /// Each card's one line of state and its action, from the last state read.
    func refresh() {
        let s = cloud.state ?? custom.state
        if let card = cards["chatgpt"] {
            let a = accounts.state?.chatgpt
            card.header.say(a?.connected == true ? L("Collegato") + (a?.email.map { " · \($0)" } ?? "")
                            : a?.state == "connecting" ? L("Collegamento nel browser…") : L("Non collegato"),
                            problem: a?.state == "needs_sign_in" || a?.limitReached == true)
            card.setAction(a?.connected == true ? nil : accounts.chatgptButton)
        }
        for id in ["anthropic", "openai", "xai", "custom"] {
            guard let card = cards[id] else { continue }
            let view = id == "custom" ? custom : cloud
            let p = (id == "custom" ? custom.state : s)?.providers.first { $0.id == id }
            let ready = id == "custom" ? !(p?.baseURL ?? "").isEmpty : p?.hasKey == true
            let chosen = p?.models.count ?? 0
            let line: String
            if !ready {
                line = id == "custom" ? L("LM Studio, un proxy… · non impostato") : L("Nessuna chiave")
            } else if view.state?.enabled != true {
                line = L("Pronto · accendi «Usa i modelli cloud» qui sotto")
            } else if chosen == 0 {
                line = L("Premi Collega e scegli i modelli")
            } else {
                line = (chosen == 1 ? L("1 modello scelto") : L("\(chosen) modelli scelti")) + (p?.enabled == true ? "" : L(" · spento"))
            }
            card.header.say(id == "custom" && ready ? (p?.baseURL ?? "") + " · " + line : line)
            card.setAction(ready ? view.sections[id]?.enabled : (card.isOpen ? nil : connectButtons[id]))
        }
    }

    @objc private func startPressed(_ sender: NSButton) {
        guard let id = sender.identifier?.rawValue.replacingOccurrences(of: "start-", with: ""), let card = cards[id] else { return }
        card.open(true)
        refresh()
        let field: NSView? = id == "custom" ? custom.address : cloud.sections[id]?.key
        if let field { window?.makeFirstResponder(field) }
        page.reveal(card)
    }
}

/// Impostazioni › Modelli › Nel cloud: the cloud models the chats can choose, with their provider's
/// icon, the same list as the selector's «Nel cloud». Keys and choices are in Fornitori.
final class CloudModelsPage: NSView {
    private(set) var page: SettingsPageView!
    private let list = NSStackView()
    let manage = SettingsControl.button(L("Fornitori"), role: .link) as! SettingsButton
    var onProviders: (() -> Void)?

    override init(frame: NSRect) {
        super.init(frame: frame)
        list.orientation = .vertical
        list.alignment = .leading
        list.spacing = 0
        list.translatesAutoresizingMaskIntoConstraints = false
        manage.symbol = "chevron.right"
        manage.target = self
        manage.action = #selector(managePressed(_:))
        let group = SettingsGroup(L("Nel cloud"), footnote: L("Con questi modelli i messaggi della chat escono dal Mac. Chiavi, account e scelta dei modelli: in Fornitori."),
                                  style: .list(symbol: "cloud", tag: nil, accessory: manage), [list])
        page = SettingsPageView(title: L("Nel cloud"), summary: "", groups: [group])
        page.stack.arrangedSubviews.first?.isHidden = true
        addSubview(page)
        NSLayoutConstraint.activate([
            page.topAnchor.constraint(equalTo: topAnchor), page.bottomAnchor.constraint(equalTo: bottomAnchor),
            page.leadingAnchor.constraint(equalTo: leadingAnchor), page.trailingAnchor.constraint(equalTo: trailingAnchor),
        ])
        show(nil)
    }

    required init?(coder: NSCoder) { nil }

    /// One row per chosen cloud model: icon, name, provider and whether the cloud is on.
    func show(_ state: CloudState?) {
        list.arrangedSubviews.forEach { $0.removeFromSuperview() }
        let models = (state?.providers ?? []).flatMap { p in p.models.map { (p, $0) } }
        guard !models.isEmpty else {
            let empty = settingsState(L("Nessun modello cloud: collega un fornitore in Fornitori."))
            list.addArrangedSubview(empty)
            empty.widthAnchor.constraint(equalTo: list.widthAnchor).isActive = true
            return
        }
        for (provider, model) in models {
            let on = state?.enabled == true && provider.enabled
            let row = SettingsRow(title: model.label, detail: provider.label + (on ? "" : L(" · spento")), control: nil,
                                  image: ProviderIcon.image(provider.id, size: 20))
            row.identifier = NSUserInterfaceItemIdentifier("cloud-model-\(provider.id)/\(model.id)")
            list.addArrangedSubview(row)
            row.widthAnchor.constraint(equalTo: list.widthAnchor).isActive = true
        }
    }

    @objc private func managePressed(_ sender: Any?) { onProviders?() }
}
