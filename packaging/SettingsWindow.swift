import Cocoa
import UniformTypeIdentifiers

/// Impostazioni (⌘, or the sidebar's Impostazioni): one window with a list of sections on the left
/// (SettingsSections.swift). Every entry of the Earendel menu opens its section here. The sections
/// reuse the existing pages: the avatars, Modelli cloud (CloudSettingsView), Connettori
/// (ConnectorsPresenter), App collegate (ConnectedAppsView) and Memoria (MemoryPresenter). Actions
/// that need the work window (Heavy's download, Progetti locali, the checks, the backup) are the
/// `on…` hooks it sets. The window has no grey title bar (WindowChrome).
final class SettingsWindowController: NSWindowController, NSWindowDelegate, NSTextFieldDelegate {
    let prefs: AvatarPrefs
    let defaults: UserDefaults

    // Generale
    let personPreview = AvatarView(.person, side: 56)
    let arcPreview = AvatarView(.arc, side: 56)
    let personKind = NSSegmentedControl(labels: PersonAvatar.allCases.map(\.title), trackingMode: .selectOne, target: nil, action: nil)
    let arcKind = NSSegmentedControl(labels: ArcAvatar.allCases.map(\.title), trackingMode: .selectOne, target: nil, action: nil)
    let nameField = NSTextField(string: "")
    let initialsField = NSTextField(string: "")
    let chooseImage = NSButton(title: "Scegli un’immagine…", target: nil, action: nil)
    let removeImage = NSButton(title: "Rimuovi l’immagine", target: nil, action: nil)
    let message = NSTextField(labelWithString: "")
    let language = NSPopUpButton(frame: .zero, pullsDown: false)
    let notify = NSButton(checkboxWithTitle: "Avvisa quando Arc finisce un lavoro", target: nil, action: nil)
    let awake = NSButton(checkboxWithTitle: "Tieni sveglio il Mac mentre Arc lavora", target: nil, action: nil)

    // Modelli
    let cloud: CloudSettingsView
    let downloadHeavy = NSButton(title: "Scarica Arc Heavy…", target: nil, action: nil)
    private let localList = NSStackView()
    private(set) var localRows: [LocalModelRow] = []

    // Progetti
    let openProjects = NSButton(title: "Apri Progetti locali…", target: nil, action: nil)

    // Connessioni
    let connectionTabs = NSSegmentedControl(labels: ["Connettori", "App collegate"], trackingMode: .selectOne, target: nil, action: nil)
    let connectors = ConnectorsPresenter()
    let connectedApps = ConnectedAppsView(token: "")
    private let connectorsSlot = NSView()

    // Memoria e copia
    let memoryTabs = NSSegmentedControl(labels: ["Memoria", "Copia di sicurezza"], trackingMode: .selectOne, target: nil, action: nil)
    let memory = MemoryPresenter()
    let backup = NSButton(title: "Fai una copia ora…", target: nil, action: nil)
    let backupLine = NSTextField(wrappingLabelWithString: "")
    private let memorySlot = NSView()
    private let backupPane = NSStackView()

    // Diagnostica
    let verify = NSButton(title: "Verifica Earendel…", target: nil, action: nil)
    let export = NSButton(title: "Esporta diagnostica runtime (24 ore)…", target: nil, action: nil)

    // Avanzate
    let onePlan = NSButton(checkboxWithTitle: "Sviluppo con un piano per giro", target: nil, action: nil)
    let onePlanNote = NSTextField(wrappingLabelWithString: "")
    var engine = DeveloperEngineSetting()

    /// Set by the work window. Without a hook its button does nothing.
    var token: () -> String = { "" } {
        didSet { connectors.token = token; memory.token = token }
    }
    var onLanguage: ((String) -> Void)?
    var onWorkSettingsChanged: (() -> Void)?
    var onDownloadHeavy: (() -> Void)?
    var onOpenProjects: (() -> Void)?
    var onVerify: ((NSWindow) -> Void)?
    var onExportDiagnostics: ((NSWindow) -> Void)?
    var onBackup: (() -> Void)?
    var latestBackup: () -> String? = { nil }
    /// One GET to the host (the work window's client); tests replace it.
    var fetch: (String, @escaping (Int, [String: Any]?) -> Void) -> Void = { _, done in done(0, nil) }
    /// Replaced by the check: the panel that picks a file.
    var pickImage: (@escaping (URL?) -> Void) -> Void = { done in
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.png, .jpeg, .heic, .tiff]
        panel.allowsMultipleSelection = false
        panel.prompt = "Usa questa immagine"
        panel.begin { done($0 == .OK ? panel.url : nil) }
    }

    private(set) var current: SettingsSection = .general
    private(set) var rows: [SettingsSection: SettingsSectionRow] = [:]
    private(set) var panes: [SettingsSection: NSView] = [:]
    private let detail = SettingsPage()

    init(prefs: AvatarPrefs = AvatarPrefs(), client: WorkspaceClient = WorkspaceClient(), defaults: UserDefaults = .standard) {
        self.prefs = prefs
        self.defaults = defaults
        cloud = CloudSettingsView(client: client)
        let window = WindowChrome.window(NSRect(x: 0, y: 0, width: 860, height: 620),
                                         style: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView])
        window.title = "Impostazioni"
        window.isReleasedWhenClosed = false
        window.backgroundColor = CapabilitiesPalette.page
        window.minSize = NSSize(width: 760, height: 520)
        window.setFrameAutosaveName("EarendelSettings")
        super.init(window: window)
        window.delegate = self
        build()
        load()
        select(SettingsSection.last(defaults))
    }

    required init?(coder: NSCoder) { nil }

    /// Opens the window on `section` (the last one shown when nil); `pane` picks the tab of
    /// Connessioni and Memoria e copia.
    func show(_ section: SettingsSection? = nil, pane: Int? = nil) {
        load()
        select(section ?? current, pane: pane)
        if window?.isVisible != true { window?.center() }
        showWindow(nil)
        window?.makeKeyAndOrderFront(nil)
    }

    func select(_ section: SettingsSection, pane: Int? = nil) {
        current = section
        defaults.set(section.rawValue, forKey: SettingsSection.lastKey)
        for (key, row) in rows { row.selected = key == section }
        for (key, view) in panes { view.isHidden = key != section }
        if section != .connections { connectors.hide() }
        switch section {
        case .models:
            cloud.reload()
            refreshModels()
        case .connections:
            connectionTabs.selectedSegment = pane ?? max(0, connectionTabs.selectedSegment)
            connectionTabChanged(nil)
        case .memory:
            memoryTabs.selectedSegment = pane ?? max(0, memoryTabs.selectedSegment)
            memoryTabChanged(nil)
        default:
            break
        }
    }

    func windowWillClose(_ notification: Notification) {
        connectors.hide()
    }

    // MARK: - Layout

    private func label(_ text: String, size: CGFloat = 13, weight: NSFont.Weight = .regular, quiet: Bool = false) -> NSTextField {
        let field = NSTextField(wrappingLabelWithString: text)
        field.font = .systemFont(ofSize: size, weight: weight)
        field.textColor = quiet ? CapabilitiesPalette.quiet : CapabilitiesPalette.text
        field.isSelectable = false
        field.preferredMaxLayoutWidth = 560
        return field
    }

    private func column(_ views: [NSView], spacing: CGFloat = 8) -> NSStackView {
        let stack = NSStackView(views: views)
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = spacing
        return stack
    }

    private func wire(_ button: NSButton, _ action: Selector) {
        button.target = self
        button.action = action
    }

    private func build() {
        guard let content = window?.contentView else { return }
        let sidebar = SettingsSidebar()
        let list = column([], spacing: 2)
        for section in SettingsSection.allCases {
            let row = SettingsSectionRow(section)
            row.target = self
            row.action = #selector(rowClicked(_:))
            rows[section] = row
            list.addArrangedSubview(row)
            row.widthAnchor.constraint(equalTo: list.widthAnchor).isActive = true
        }
        [sidebar, list, detail].forEach { $0.translatesAutoresizingMaskIntoConstraints = false }
        detail.wantsLayer = true
        sidebar.addSubview(list)
        content.addSubview(sidebar)
        content.addSubview(detail)
        NSLayoutConstraint.activate([
            sidebar.leadingAnchor.constraint(equalTo: content.leadingAnchor),
            sidebar.topAnchor.constraint(equalTo: content.topAnchor),
            sidebar.bottomAnchor.constraint(equalTo: content.bottomAnchor),
            sidebar.widthAnchor.constraint(equalToConstant: 210),
            // Under the transparent title bar: clear of the traffic lights.
            list.topAnchor.constraint(equalTo: sidebar.topAnchor, constant: 52),
            list.leadingAnchor.constraint(equalTo: sidebar.leadingAnchor, constant: 10),
            list.trailingAnchor.constraint(equalTo: sidebar.trailingAnchor, constant: -10),
            detail.leadingAnchor.constraint(equalTo: sidebar.trailingAnchor),
            detail.trailingAnchor.constraint(equalTo: content.trailingAnchor),
            detail.topAnchor.constraint(equalTo: content.topAnchor),
            detail.bottomAnchor.constraint(equalTo: content.bottomAnchor),
        ])
        add(.general, generalPane())
        add(.models, modelsPane())
        add(.projects, projectsPane())
        add(.connections, connectionsPane())
        add(.memory, memoryPane())
        add(.diagnostics, diagnosticsPane())
        add(.advanced, advancedPane())
        for button in [chooseImage, removeImage, downloadHeavy, openProjects, backup, verify, export] { button.bezelStyle = .rounded }
        _ = WindowChrome.addDragArea(to: content)
    }

    /// A pane fills the detail area. `scrolls` puts a long column in a scroll view; a pane that
    /// already scrolls (cloud, connectors, memory) is laid out as it is.
    private func add(_ section: SettingsSection, _ pane: NSView) {
        pane.translatesAutoresizingMaskIntoConstraints = false
        pane.isHidden = true
        detail.addSubview(pane)
        NSLayoutConstraint.activate([
            pane.leadingAnchor.constraint(equalTo: detail.leadingAnchor),
            pane.trailingAnchor.constraint(equalTo: detail.trailingAnchor),
            pane.topAnchor.constraint(equalTo: detail.topAnchor),
            pane.bottomAnchor.constraint(equalTo: detail.bottomAnchor),
        ])
        panes[section] = pane
    }

    /// A column of text and controls at the top of a pane, in a scroll view.
    private func page(_ title: String, _ views: [NSView]) -> NSView {
        let stack = column([label(title, size: 22, weight: .semibold)] + views, spacing: 8)
        stack.setCustomSpacing(18, after: stack.arrangedSubviews[0])
        stack.edgeInsets = NSEdgeInsets(top: 44, left: 32, bottom: 28, right: 32)
        stack.translatesAutoresizingMaskIntoConstraints = false
        let document = SettingsFlipped()
        document.translatesAutoresizingMaskIntoConstraints = false
        document.addSubview(stack)
        let scroll = NSScrollView()
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.documentView = document
        NSLayoutConstraint.activate([
            document.widthAnchor.constraint(equalTo: scroll.contentView.widthAnchor),
            stack.topAnchor.constraint(equalTo: document.topAnchor),
            stack.bottomAnchor.constraint(equalTo: document.bottomAnchor),
            stack.leadingAnchor.constraint(equalTo: document.leadingAnchor),
            stack.trailingAnchor.constraint(lessThanOrEqualTo: document.trailingAnchor),
            stack.widthAnchor.constraint(lessThanOrEqualToConstant: 640),
        ])
        for view in stack.arrangedSubviews where view is NSTextField {
            view.widthAnchor.constraint(lessThanOrEqualToConstant: 560).isActive = true
        }
        return scroll
    }

    private func group(_ title: String, _ hint: String?, _ views: [NSView]) -> NSStackView {
        var all: [NSView] = [label(title, size: 15, weight: .semibold)]
        if let hint { all.append(label(hint, quiet: true)) }
        let stack = column(all + views, spacing: 8)
        stack.setCustomSpacing(12, after: all[all.count - 1])
        return stack
    }

    private func spacer(_ height: CGFloat) -> NSView {
        let view = NSView()
        view.translatesAutoresizingMaskIntoConstraints = false
        view.heightAnchor.constraint(equalToConstant: height).isActive = true
        return view
    }

    private func generalPane() -> NSView {
        personPreview.prefs = prefs
        arcPreview.prefs = prefs
        language.addItems(withTitles: ["Italiano", "English"])
        language.target = self
        language.action = #selector(languageChanged(_:))
        wire(notify, #selector(workSettingChanged(_:)))
        wire(awake, #selector(workSettingChanged(_:)))
        nameField.placeholderString = "Il tuo nome"
        initialsField.placeholderString = "Iniziali"
        [nameField, initialsField].forEach { $0.delegate = self; $0.translatesAutoresizingMaskIntoConstraints = false }
        initialsField.widthAnchor.constraint(equalToConstant: 72).isActive = true
        nameField.widthAnchor.constraint(equalToConstant: 220).isActive = true
        personKind.target = self
        personKind.action = #selector(personKindChanged(_:))
        arcKind.target = self
        arcKind.action = #selector(arcKindChanged(_:))
        wire(chooseImage, #selector(choose(_:)))
        wire(removeImage, #selector(remove(_:)))
        message.textColor = CapabilitiesPalette.quiet
        message.font = .systemFont(ofSize: 12)

        let names = NSStackView(views: [nameField, initialsField])
        names.spacing = 8
        let images = NSStackView(views: [chooseImage, removeImage])
        images.spacing = 8
        let personRow = NSStackView(views: [personPreview, column([personKind, names, images, message], spacing: 10)])
        personRow.alignment = .top
        personRow.spacing = 16
        let arcRow = NSStackView(views: [arcPreview, arcKind])
        arcRow.alignment = .centerY
        arcRow.spacing = 16
        return page("Generale", [
            group("Lingua della chat", "La lingua dei testi di Open WebUI. La chat si ricarica.", [language]),
            spacer(14),
            group("Mentre Arc lavora", nil, [notify, awake]),
            spacer(14),
            group("Quick Entry", "Scrivi ad Arc da qualunque app, senza aprire la finestra.", [QuickEntryShortcutControl()]),
            spacer(14),
            group("Il tuo avatar", "Compare accanto ai tuoi messaggi e in fondo alla barra laterale.", [personRow]),
            spacer(14),
            group("Avatar di Arc", "Compare accanto alle risposte di Arc e alla voce Agenti.", [arcRow]),
        ])
    }

    private func modelsPane() -> NSView {
        wire(downloadHeavy, #selector(downloadHeavyPressed(_:)))
        localList.orientation = .vertical
        localList.alignment = .leading
        localList.spacing = 10
        let top = column([label("Modelli", size: 22, weight: .semibold),
                          label("Sul Mac", size: 15, weight: .semibold),
                          label("Arc risponde con questi modelli, senza internet. Ognuno resta sul Mac.", quiet: true),
                          localList, downloadHeavy,
                          label("Nel cloud", size: 15, weight: .semibold)], spacing: 8)
        top.setCustomSpacing(18, after: top.arrangedSubviews[0])
        top.setCustomSpacing(12, after: top.arrangedSubviews[2])
        top.setCustomSpacing(24, after: downloadHeavy)
        let pane = NSView()
        [top, cloud].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; pane.addSubview($0) }
        NSLayoutConstraint.activate([
            top.topAnchor.constraint(equalTo: pane.topAnchor, constant: 44),
            top.leadingAnchor.constraint(equalTo: pane.leadingAnchor, constant: 32),
            top.trailingAnchor.constraint(lessThanOrEqualTo: pane.trailingAnchor, constant: -32),
            // The cloud page has its own 24 pt margins.
            cloud.topAnchor.constraint(equalTo: top.bottomAnchor, constant: -12),
            cloud.leadingAnchor.constraint(equalTo: pane.leadingAnchor, constant: 8),
            cloud.trailingAnchor.constraint(equalTo: pane.trailingAnchor),
            cloud.bottomAnchor.constraint(equalTo: pane.bottomAnchor),
            localList.widthAnchor.constraint(lessThanOrEqualToConstant: 560),
        ])
        showModels(localModelRows(nil, heavy: nil))
        return pane
    }

    private func projectsPane() -> NSView {
        wire(openProjects, #selector(openProjectsPressed(_:)))
        return page("Progetti", [
            group("Progetti locali", "Le cartelle di questo Mac su cui Arc lavora: il loro stato, i controlli e l’anteprima. Si aprono in una finestra a parte, più grande.", [openProjects]),
        ])
    }

    private func connectionsPane() -> NSView {
        connectionTabs.target = self
        connectionTabs.action = #selector(connectionTabChanged(_:))
        connectionTabs.selectedSegment = 0
        connectors.view.close.isHidden = true
        connectors.view.close.keyEquivalent = ""
        connectors.token = token
        return tabbed(connectionTabs, [connectorsSlot, connectedApps], inset: [false, true])
    }

    private func memoryPane() -> NSView {
        memoryTabs.target = self
        memoryTabs.action = #selector(memoryTabChanged(_:))
        memoryTabs.selectedSegment = 0
        memory.view.close.isHidden = true
        memory.view.close.keyEquivalent = ""
        memory.token = token
        wire(backup, #selector(backupPressed(_:)))
        backupLine.font = .systemFont(ofSize: 12)
        backupLine.textColor = CapabilitiesPalette.quiet
        for view in [label("Copia di sicurezza", size: 22, weight: .semibold),
                     label("Copio la chat, i progetti e le impostazioni in un archivio cifrato in Application Support/Earendel/backups. La chat resta aperta; i modelli restano dove sono.", quiet: true),
                     backup, backupLine] { backupPane.addArrangedSubview(view) }
        backupPane.orientation = .vertical
        backupPane.alignment = .leading
        backupPane.spacing = 12
        backupPane.arrangedSubviews.forEach { if $0 is NSTextField { $0.widthAnchor.constraint(lessThanOrEqualToConstant: 560).isActive = true } }
        return tabbed(memoryTabs, [memorySlot, backupPane], inset: [false, true])
    }

    /// The tabs at the top; under them one of `views` at a time. An inset view gets the page's
    /// margins; the embedded pages (Connettori, Memoria) bring their own.
    private func tabbed(_ tabs: NSSegmentedControl, _ views: [NSView], inset: [Bool]) -> NSView {
        let pane = NSView()
        tabs.translatesAutoresizingMaskIntoConstraints = false
        pane.addSubview(tabs)
        NSLayoutConstraint.activate([
            tabs.topAnchor.constraint(equalTo: pane.topAnchor, constant: 40),
            tabs.leadingAnchor.constraint(equalTo: pane.leadingAnchor, constant: 32),
        ])
        for (view, inset) in zip(views, inset) {
            view.translatesAutoresizingMaskIntoConstraints = false
            pane.addSubview(view)
            NSLayoutConstraint.activate([
                view.topAnchor.constraint(equalTo: tabs.bottomAnchor, constant: inset ? 20 : 0),
                view.leadingAnchor.constraint(equalTo: pane.leadingAnchor, constant: inset ? 32 : 0),
                view.trailingAnchor.constraint(equalTo: pane.trailingAnchor, constant: inset ? -32 : 0),
                inset ? view.bottomAnchor.constraint(lessThanOrEqualTo: pane.bottomAnchor, constant: -24)
                      : view.bottomAnchor.constraint(equalTo: pane.bottomAnchor),
            ])
        }
        return pane
    }

    private func diagnosticsPane() -> NSView {
        wire(verify, #selector(verifyPressed(_:)))
        wire(export, #selector(exportPressed(_:)))
        return page("Diagnostica", [
            group("Verifica Earendel", "Prova la chat, i modelli e i servizi di questo Mac e scrive un rapporto. Parte quando la chat è pronta.", [verify]),
            spacer(14),
            group("Diagnostica runtime", "Un archivio delle ultime 24 ore, incluse le richieste parziali o annullate. Senza conversazioni né documenti, e niente viene inviato: puoi guardarlo prima di condividerlo.", [export]),
        ])
    }

    private func advancedPane() -> NSView {
        wire(onePlan, #selector(onePlanChanged(_:)))
        onePlanNote.font = .systemFont(ofSize: 12)
        onePlanNote.textColor = CapabilitiesPalette.quiet
        return page("Avanzate", [
            group("Motore dei progetti", "Di solito Arc lavora a un progetto con gli strumenti: legge, scrive, esegue i controlli, e una revisione controlla ogni requisito (la fa Arc Heavy se è installato). Build e test restano quelli di Earendel.", [
                onePlan,
                label("Il motore precedente: a ogni giro il modello scrive tutto il progetto in un unico piano, con la revisione precedente. Resta finché il banco di prova non mostra che non serve più. Le migrazioni e le verifiche senza modifiche lo usano sempre.", quiet: true),
                onePlanNote,
            ]),
        ])
    }

    // MARK: - State

    /// Shows the saved choices.
    func load() {
        personKind.selectedSegment = PersonAvatar.allCases.firstIndex(of: prefs.person) ?? 0
        arcKind.selectedSegment = ArcAvatar.allCases.firstIndex(of: prefs.arc) ?? 0
        nameField.stringValue = prefs.name
        initialsField.stringValue = prefs.defaults.string(forKey: AvatarPrefs.initialsKey) ?? ""
        initialsField.placeholderString = avatarInitials(from: prefs.name).isEmpty ? "Iniziali" : avatarInitials(from: prefs.name)
        removeImage.isEnabled = prefs.personImage != nil
        initialsField.isEnabled = prefs.person == .initials
        personPreview.needsDisplay = true
        arcPreview.needsDisplay = true
        language.selectItem(at: SettingsWindowController.chatLocale(defaults) == "en-US" ? 1 : 0)
        defaults.register(defaults: [ArcWorkSettings.notifyKey: true, ArcWorkSettings.awakeKey: true])
        notify.state = defaults.bool(forKey: ArcWorkSettings.notifyKey) ? .on : .off
        awake.state = defaults.bool(forKey: ArcWorkSettings.awakeKey) ? .on : .off
        onePlan.state = engine.onePlanPerRound ? .on : .off
        onePlanNote.stringValue = ""
        let latest = latestBackup()
        backupLine.stringValue = latest.map { "Ultima copia: \($0)" } ?? "Nessuna copia ancora."
    }

    /// The chat's language: the one picked here, else the Mac's.
    static let localeKey = "chatLocale"
    static func chatLocale(_ defaults: UserDefaults = .standard) -> String {
        if let saved = defaults.string(forKey: localeKey), ["it-IT", "en-US"].contains(saved) { return saved }
        return Locale.current.language.languageCode?.identifier == "it" ? "it-IT" : "en-US"
    }

    private func showModels(_ rows: [LocalModelRow]) {
        localRows = rows
        localList.arrangedSubviews.forEach { $0.removeFromSuperview() }
        for row in rows {
            let words = column([label(row.title, weight: .medium), label(row.purpose, size: 12, quiet: true)], spacing: 2)
            let state = label(row.status, size: 12, quiet: true)
            state.alignment = .right
            let line = NSStackView(views: [words, state])
            line.alignment = .top
            line.spacing = 16
            line.distribution = .fill
            words.setContentHuggingPriority(.defaultLow, for: .horizontal)
            localList.addArrangedSubview(line)
            line.widthAnchor.constraint(equalToConstant: 520).isActive = true
        }
    }

    /// The local models' state: the background downloads (`/earendel/status`) and Heavy's own.
    func refreshModels() {
        fetch("/earendel/status") { [weak self] _, status in
            self?.fetch("/earendel/models/heavy") { code, heavy in
                guard let self else { return }
                let heavyText = code == 200 ? (heavy?["state"] as? String).map { heavyStateText($0, embedded: heavy?["engine"] as? String == "embedded") } : nil
                self.showModels(localModelRows(DownloadsStatus(status: status), heavy: heavyText))
                self.downloadHeavy.title = heavy?["installed"] as? Bool == true ? "Arc Heavy…" : "Scarica Arc Heavy…"
            }
        }
    }

    // MARK: - Actions

    @objc func rowClicked(_ sender: SettingsSectionRow) { select(sender.section) }

    @objc func connectionTabChanged(_ sender: Any?) {
        let apps = connectionTabs.selectedSegment == 1
        connectedApps.isHidden = !apps
        connectorsSlot.isHidden = true
        if apps {
            connectors.hide()
            connectedApps.reload(token: token())
        } else if current == .connections {
            connectors.show(over: connectorsSlot)
        }
    }

    @objc func memoryTabChanged(_ sender: Any?) {
        let copy = memoryTabs.selectedSegment == 1
        backupPane.isHidden = !copy
        memorySlot.isHidden = true
        if copy { memory.hide() } else if current == .memory { memory.show(over: memorySlot) }
    }

    @objc func languageChanged(_ sender: Any?) {
        let locale = language.indexOfSelectedItem == 1 ? "en-US" : "it-IT"
        defaults.set(locale, forKey: SettingsWindowController.localeKey)
        onLanguage?(locale)
    }

    @objc func workSettingChanged(_ sender: Any?) {
        defaults.set(notify.state == .on, forKey: ArcWorkSettings.notifyKey)
        defaults.set(awake.state == .on, forKey: ArcWorkSettings.awakeKey)
        onWorkSettingsChanged?()
    }

    @objc func onePlanChanged(_ sender: Any?) {
        let on = onePlan.state == .on
        guard engine.save(onePlanPerRound: on) else {
            onePlan.state = on ? .off : .on
            onePlanNote.stringValue = "Impostazione non salvata: controlla i permessi di Application Support/Earendel."
            return
        }
        onePlanNote.stringValue = on
            ? "Attivo dalla prossima richiesta di progetto."
            : "Spento: dalla prossima richiesta di progetto Arc lavora con gli strumenti."
    }

    @objc func downloadHeavyPressed(_ sender: Any?) { onDownloadHeavy?() }
    @objc func openProjectsPressed(_ sender: Any?) { onOpenProjects?() }
    @objc func backupPressed(_ sender: Any?) { onBackup?() }
    @objc func verifyPressed(_ sender: Any?) { if let window { onVerify?(window) } }
    @objc func exportPressed(_ sender: Any?) { if let window { onExportDiagnostics?(window) } }

    /// A choice changed: the previews, the sidebar and the chat redraw.
    private func announce() {
        load()
        NotificationCenter.default.post(name: AvatarPrefs.changed, object: nil)
    }

    @objc func personKindChanged(_ sender: Any?) {
        let picked = PersonAvatar.allCases[max(0, personKind.selectedSegment)]
        if picked == .image, prefs.personImage == nil {
            choose(nil)
            return
        }
        prefs.person = picked
        announce()
    }

    @objc func arcKindChanged(_ sender: Any?) {
        prefs.arc = ArcAvatar.allCases[max(0, arcKind.selectedSegment)]
        announce()
    }

    @objc func choose(_ sender: Any?) {
        pickImage { [weak self] url in
            guard let self else { return }
            if let url {
                self.message.stringValue = self.prefs.savePersonImage(from: url) ? "" : "Questa immagine non si apre. Scegline un’altra."
            }
            self.announce()
        }
    }

    @objc func remove(_ sender: Any?) {
        prefs.removePersonImage()
        message.stringValue = ""
        announce()
    }

    func controlTextDidChange(_ notification: Notification) {
        if (notification.object as? NSTextField) === nameField {
            prefs.name = nameField.stringValue
        } else {
            prefs.initials = initialsField.stringValue
        }
        initialsField.placeholderString = avatarInitials(from: prefs.name).isEmpty ? "Iniziali" : avatarInitials(from: prefs.name)
        personPreview.needsDisplay = true
        NotificationCenter.default.post(name: AvatarPrefs.changed, object: nil)
    }
}

/// The left column: a quieter surface than the page, with a hairline on its right edge.
private final class SettingsSidebar: NSView {
    private let rule = NSBox()

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        rule.boxType = .custom
        rule.borderWidth = 0
        rule.fillColor = SidebarPalette.rule
        rule.translatesAutoresizingMaskIntoConstraints = false
        addSubview(rule)
        NSLayoutConstraint.activate([
            rule.widthAnchor.constraint(equalToConstant: 1),
            rule.trailingAnchor.constraint(equalTo: trailingAnchor),
            rule.topAnchor.constraint(equalTo: topAnchor),
            rule.bottomAnchor.constraint(equalTo: bottomAnchor),
        ])
    }

    required init?(coder: NSCoder) { nil }

    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() {
        effectiveAppearance.performAsCurrentDrawingAppearance {
            layer?.backgroundColor = CapabilitiesPalette.card.blended(withFraction: 0.45, of: CapabilitiesPalette.page)?.cgColor
        }
    }
}

/// One section in the left column: icon and title, the work window's sidebar look; the section
/// shown is filled with the selection colour.
final class SettingsSectionRow: NSControl {
    let section: SettingsSection
    let icon: NSImageView
    let title: NSTextField
    var selected = false { didSet { needsDisplay = true; title.font = .systemFont(ofSize: 13, weight: selected ? .medium : .regular); setAccessibilitySelected(selected) } }
    private var hovered = false { didSet { needsDisplay = true } }

    init(_ section: SettingsSection) {
        self.section = section
        icon = NSImageView(image: NSImage(systemSymbolName: section.symbol, accessibilityDescription: nil) ?? NSImage())
        title = NSTextField(labelWithString: section.title)
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        icon.symbolConfiguration = .init(pointSize: 14, weight: .regular)
        icon.contentTintColor = EarendelPalette.accent
        title.font = .systemFont(ofSize: 13)
        title.textColor = .labelColor
        [icon, title].forEach { $0.translatesAutoresizingMaskIntoConstraints = false; addSubview($0) }
        NSLayoutConstraint.activate([
            heightAnchor.constraint(equalToConstant: 32),
            icon.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 10),
            icon.centerYAnchor.constraint(equalTo: centerYAnchor),
            icon.widthAnchor.constraint(equalToConstant: 18),
            title.leadingAnchor.constraint(equalTo: icon.trailingAnchor, constant: 8),
            title.trailingAnchor.constraint(lessThanOrEqualTo: trailingAnchor, constant: -8),
            title.centerYAnchor.constraint(equalTo: centerYAnchor),
        ])
        setAccessibilityElement(true)
        setAccessibilityRole(.button)
        setAccessibilityLabel(section.title)
    }

    required init?(coder: NSCoder) { nil }

    override func draw(_ dirtyRect: NSRect) {
        guard selected || hovered else { return }
        (selected ? SidebarPalette.selection : SidebarPalette.hover).setFill()
        NSBezierPath(roundedRect: bounds, xRadius: 7, yRadius: 7).fill()
    }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        trackingAreas.forEach(removeTrackingArea)
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeInActiveApp, .inVisibleRect], owner: self))
    }

    override func mouseEntered(with event: NSEvent) { hovered = true }
    override func mouseExited(with event: NSEvent) { hovered = false }
    override func mouseDown(with event: NSEvent) { performClick(nil) }
    override func performClick(_ sender: Any?) { sendAction(action, to: target) }
    override func accessibilityPerformPress() -> Bool { performClick(nil); return true }
}

/// The right side: the page colour of Capacità, drawn by the view itself (also in a render).
private final class SettingsPage: NSView {
    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() {
        effectiveAppearance.performAsCurrentDrawingAppearance { layer?.backgroundColor = CapabilitiesPalette.page.cgColor }
    }
}

private final class SettingsFlipped: NSView {
    override var isFlipped: Bool { true }
}
