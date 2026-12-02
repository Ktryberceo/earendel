import Cocoa

/// The providers' icons (t3code-inspired proposal, output/t3code-design/proposta.md): the official
/// logos of OpenAI (also ChatGPT), Anthropic and xAI in their official colours (founder decision
/// 2026-11-25, sources in packaging/provider-icons/SOURCES.md), like app icons: no badge, the
/// section and the selector already say these are cloud providers. Arc has Earendel's four-point
/// star. The chat's selector shows the same drawings (packaging/provider-icons/*.svg,
/// host/crates/host/src/provider_icons.rs).
enum ProviderIcon {
    /// The family of a model name: `cloud/<family>/<id>`, else Arc's.
    static func family(of name: String) -> String {
        guard name.hasPrefix("cloud/") else { return "arc" }
        let family = name.dropFirst(6).split(separator: "/").first.map(String.init) ?? ""
        return family.isEmpty ? "arc" : family
    }

    static func color(_ family: String) -> NSColor {
        family == "arc" ? rgb(0x081321) : rgb(0x466a5a)
    }

    /// The official logos (founder decision 2026-11-25), their path data verbatim from the files in
    /// packaging/provider-icons/SOURCES.md, only scaled and centred on the tile
    /// (scripts/provider_logo_layout.py: the mark's bounding box centred, its longer side 40 of 64
    /// units): the tile's colour, the logo's colour, its origin and scale, its paths.
    struct Logo { let tile: Int; let ink: Int; let x: CGFloat; let y: CGFloat; let scale: CGFloat; let paths: [String] }

    static func logo(_ family: String) -> Logo? {
        switch family {
        case "openai", "chatgpt": return Logo(tile: 0x000000, ink: 0xffffff, x: -8.357, y: -8.357, scale: 0.112781, paths: ["M508.749 317.399C516.777 287.314 508.991 253.884 485.389 230.282C461.788 206.681 428.36 198.895 398.273 206.923C376.231 184.928 343.39 174.956 311.148 183.596C278.906 192.234 255.45 217.292 247.36 247.361C217.291 255.451 192.233 278.91 183.595 311.149C174.957 343.391 184.927 376.232 206.924 398.274C198.896 428.359 206.683 461.789 230.284 485.391C253.885 508.992 287.313 516.779 317.401 508.75C339.442 530.745 372.286 540.717 404.525 532.079C436.767 523.441 460.223 498.384 468.313 468.315C498.383 460.224 523.44 436.766 532.078 404.526C540.716 372.285 530.747 339.443 508.749 317.402V317.399ZM470.899 244.776C486.892 260.77 493.488 282.601 490.687 303.412L415.577 260.046C412.411 258.218 408.509 258.218 405.345 260.046L317.401 310.82V277.526C317.401 275.191 318.652 273.005 320.676 271.837L387.644 233.174C414.178 218.353 448.346 222.223 470.901 244.776H470.899ZM357.837 311.144L398.275 334.491V381.185L357.837 404.532L317.398 381.185V334.491L357.837 311.144ZM264.776 269.693C265.207 239.305 285.644 211.649 316.453 203.393C338.3 197.54 360.505 202.744 377.127 215.573L302.014 258.937C298.848 260.764 296.898 264.144 296.898 267.798V369.346L268.065 352.699C266.043 351.531 264.776 349.353 264.776 347.017V269.691V269.693ZM203.391 316.454C209.244 294.608 224.854 277.978 244.276 269.999V356.73C244.276 360.384 246.226 363.763 249.392 365.591L337.337 416.365L308.503 433.013C306.481 434.181 303.961 434.188 301.939 433.02L234.971 394.357C208.868 378.789 195.138 347.261 203.391 316.454ZM244.775 470.9C228.781 454.906 222.186 433.075 224.986 412.264L300.096 455.63C303.263 457.457 307.164 457.457 310.328 455.63L398.273 404.856V438.149C398.273 440.485 397.022 442.671 394.997 443.839L328.029 482.502C301.495 497.322 267.327 493.452 244.772 470.9H244.775ZM450.897 445.982C450.466 476.371 430.029 504.027 399.22 512.283C377.373 518.136 355.168 512.932 338.547 500.102L413.659 456.738C416.826 454.911 418.775 451.532 418.775 447.877V346.329L447.609 362.977C449.631 364.145 450.897 366.323 450.897 368.659V445.985V445.982ZM512.282 399.221C506.429 421.068 490.819 437.697 471.397 445.676V358.946C471.397 355.292 469.448 351.912 466.281 350.085L378.336 299.311L407.17 282.663C409.192 281.495 411.712 281.487 413.734 282.655L480.702 321.318C506.805 336.887 520.536 368.415 512.282 399.221Z"])
        case "anthropic": return Logo(tile: 0x141413, ink: 0xfaf9f5, x: 12, y: 18, scale: 0.4375, paths: ["M65.92 0H51.9314L77.44 64H91.4286L65.92 0Z", "M25.5086 0L0 64H14.2629L19.4798 50.56H46.166L51.3829 64H65.6457L40.1371 0H25.5086ZM24.0933 38.6743L32.8229 16.1829L41.5525 38.6743H24.0933Z"])
        case "xai": return Logo(tile: 0x000000, ink: 0xffffff, x: 13.265, y: 24.362, scale: 0.018382, paths: ["M352 522 57 305H308L490 436Q417 478 352 522ZM766 831 545 668Q619 612 670 576L1018 831ZM294 831H40L70 803Q208 668 450.5 506.5Q693 345 1145.5 190Q1598 35 2216 0Q1995 19 1684.5 88.5Q1374 158 989 339Q604 520 294 831Z"])
        default: return nil
        }
    }

    /// The provider's name, for VoiceOver.
    static func name(_ family: String) -> String {
        switch family {
        case "anthropic": return "Anthropic"
        case "openai": return "OpenAI"
        case "chatgpt": return "ChatGPT"
        case "xai": return "xAI"
        default: return "Endpoint"
        }
    }

    /// An SVG path of absolute M, L, H, V, C, Q and Z commands (all the logos use) as a flipped
    /// NSBezierPath, placed at `x`, `y` and scaled.
    static func svgPath(_ d: String, x: CGFloat, y: CGFloat, scale: CGFloat) -> NSBezierPath {
        let path = NSBezierPath()
        let scanner = Scanner(string: d)
        scanner.charactersToBeSkipped = CharacterSet(charactersIn: " ,\n")
        var command: Character = "M"
        var current = NSPoint.zero
        func number() -> CGFloat { CGFloat(scanner.scanDouble() ?? 0) }
        func point() -> NSPoint { let px = number(), py = number(); return NSPoint(x: x + px * scale, y: y + py * scale) }
        while !scanner.isAtEnd {
            if let letter = scanner.scanCharacter(), letter.isLetter { command = letter } else { scanner.currentIndex = scanner.string.index(before: scanner.currentIndex) }
            switch command {
            case "M": current = point(); path.move(to: current); command = "L"
            case "L": current = point(); path.line(to: current)
            case "H": current = NSPoint(x: x + number() * scale, y: current.y); path.line(to: current)
            case "V": current = NSPoint(x: current.x, y: y + number() * scale); path.line(to: current)
            case "C": let a = point(), b = point(); current = point(); path.curve(to: current, controlPoint1: a, controlPoint2: b)
            case "Q":
                // A quadratic curve as the cubic it equals.
                let q = point(), start = current; current = point()
                path.curve(to: current, controlPoint1: NSPoint(x: start.x + (q.x - start.x) * 2 / 3, y: start.y + (q.y - start.y) * 2 / 3),
                           controlPoint2: NSPoint(x: current.x + (q.x - current.x) * 2 / 3, y: current.y + (q.y - current.y) * 2 / 3))
            case "Z", "z": path.close()
            default: return path
            }
        }
        return path
    }

    static func image(_ family: String, size: CGFloat = 28) -> NSImage {
        let image = NSImage(size: NSSize(width: size, height: size), flipped: true) { rect in
            let unit = rect.width / 64
            let logo = logo(family)
            (logo.map { rgb($0.tile) } ?? color(family)).setFill()
            NSBezierPath(roundedRect: rect, xRadius: 15 * unit, yRadius: 15 * unit).fill()
            if let logo {
                rgb(logo.ink).setFill()
                for d in logo.paths { svgPath(d, x: logo.x * unit, y: logo.y * unit, scale: logo.scale * unit).fill() }
            } else if family == "arc" {
                star(unit).fill()
            } else {
                // The compatible endpoint: two server boxes, centred (packaging/provider-icons/custom.svg).
                NSColor.white.set()
                for y in [17.5, 34.5] {
                    let box = NSBezierPath(roundedRect: NSRect(x: 17 * unit, y: y * unit, width: 30 * unit, height: 12 * unit), xRadius: 3.5 * unit, yRadius: 3.5 * unit)
                    box.lineWidth = 3.2 * unit
                    box.stroke()
                    NSBezierPath(ovalIn: NSRect(x: 21 * unit, y: (y + 4) * unit, width: 4 * unit, height: 4 * unit)).fill()
                }
            }
            return true
        }
        image.accessibilityDescription = family == "arc" ? "Arc" : L("\(name(family)), nel cloud")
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
    private let nameButton = NSButton()
    var onToggle: (() -> Void)?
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
        // A separate hit area leaves the enable switch and connection button independent.
        nameButton.title = ""
        nameButton.target = self
        nameButton.action = #selector(toggle(_:))
        nameButton.isBordered = false
        nameButton.setAccessibilityLabel(L("Apri \(title)"))
        nameButton.identifier = NSUserInterfaceItemIdentifier("provider-details-\(id)")
        nameButton.translatesAutoresizingMaskIntoConstraints = false
        header.addSubview(nameButton)
        NSLayoutConstraint.activate([
            nameButton.leadingAnchor.constraint(equalTo: header.leadingAnchor),
            nameButton.trailingAnchor.constraint(equalTo: actions.leadingAnchor),
            nameButton.topAnchor.constraint(equalTo: header.topAnchor),
            nameButton.bottomAnchor.constraint(equalTo: header.bottomAnchor),
        ])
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
        nameButton.setAccessibilityExpanded(open)
        onToggle?()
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
            var rows: [NSView] = [s.connectRow, s.modelsSlot, s.createRow, s.keyRow].compactMap { $0 }
            if id == "anthropic" {
                rows.append(SettingsRow(title: L("Abbonamento Claude"), detail: L("Anthropic non consente di usarlo in altre app: qui serve la chiave."), control: nil))
            }
            list.append(SettingsProviderCard(id: id, title: title, chip: L("chiave API"), rows: rows))
        }
        if let s = custom.sections["custom"] {
            let rows: [NSView] = [custom.addressRow, s.connectRow, s.modelsSlot, s.keyRow].compactMap { $0 }
            list.append(SettingsProviderCard(id: "custom", title: L("Endpoint compatibile"), chip: nil, rows: rows))
        }
        for card in list {
            cards[card.id] = card
            card.onToggle = { [weak self] in self?.refresh() }
        }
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
        page = SettingsPageView(title: L("Fornitori"), summary: L("Da dove arrivano i modelli di Arc."), groups: [cloudGroup, providers])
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
            card.setAction(a?.state == "connected" ? nil : accounts.cardButton)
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
                line = L("Usa i modelli cloud") + " · " + L("Spento")
            } else if chosen == 0 {
                line = L("Premi Collega e scegli i modelli")
            } else {
                line = (p?.models.map(\.label).joined(separator: " · ") ?? "") + (p?.enabled == true ? "" : L(" · spento"))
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
