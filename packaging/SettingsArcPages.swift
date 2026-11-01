import Carbon.HIToolbox
import Cocoa

/// The pages ai/settings-complete adds to Impostazioni: Notifiche, Scorciatoie, Chat, Sessioni,
/// Spazio di lavoro, Sicurezza, Voce, plus Modelli › Riserva e aiutanti and Avanzate › Limiti di
/// Arc. Built from SettingsKit like the others; the window holds one of these (`arc`). App choices
/// live in UserDefaults, the host's in arc-settings.json (ArcSettings.swift).
final class ArcSettingsPages: NSObject, NSTextFieldDelegate, NSSearchFieldDelegate {
    let defaults: UserDefaults
    var hostURL = ArcHostSettings.defaultURL
    weak var window: NSWindow?

    // Notifiche
    let notify = SettingsControl.toggle(nil, nil)
    let testNotice = SettingsControl.button("Prova notifica")
    private(set) var testRow: SettingsRow!
    private(set) var notices: [ArcNotice: SettingsSwitch] = [:]

    // Scorciatoie
    let shortcutSearch = SettingsField(string: "")
    let resetShortcuts = SettingsControl.button("Ripristina tutte", role: .danger)
    private(set) var shortcutRows: [String: SettingsRow] = [:]
    private(set) var shortcutButtons: [String: NSButton] = [:]
    private let shortcutStack = NSStackView()
    private(set) var recording: String?
    private var monitor: Any?
    /// macOS's own shortcuts and Quick Entry's: replaced by the check.
    var systemShortcuts: () -> [QuickEntryShortcut] = { QuickEntryConflicts.system() }
    var quickEntryShortcut: () -> QuickEntryShortcut? = { QuickEntryHotKeyCenter.shared.enabled ? QuickEntryHotKeyCenter.shared.shortcut : nil }

    // Chat
    let personality = SettingsControl.popup(ArcHostSettings.personalities.map(\.title), nil, nil)
    let timeZone = SettingsControl.popup([], nil, nil)
    private(set) var hostRows: [String: SettingsRow] = [:]

    // Sessioni
    let autoArchive = SettingsControl.popup(SessionSettings.choices.map { $0 == 0 ? "Mai" : "Dopo \($0) giorni" }, nil, nil)
    let projectsFolder = SettingsControl.button("Scegli…")
    private(set) var projectsFolderRow: SettingsRow!
    private let archivedSlot = NSStackView()
    private(set) var archivedRows: [SettingsRow] = []

    // Spazio di lavoro
    let workFolder = SettingsControl.button("Scegli…")
    private(set) var workFolderRow: SettingsRow!
    let repoRoots = SettingsControl.button("Aggiungi…")
    let clearRoots = SettingsControl.button("Svuota", role: .danger)
    private(set) var repoRootsRow: SettingsRow!
    let repoExcludes = SettingsControl.field("node_modules, build")
    private let repoSlot = NSStackView()
    private(set) var repoRows: [SettingsRow] = []
    let terminalEnv = NSTextView()
    private(set) var terminalEnvRow: SettingsRow!

    // Sicurezza
    let redactSecrets = SettingsControl.toggle(nil, nil)
    let approvalTimeout = SettingsControl.popup(ArcSettingsPages.approvalChoices.map { "\($0) minuti" }, nil, nil)
    static let approvalChoices = [2, 5, 10, 15, 30]
    let approvalMode = SettingsControl.popup(ArcHostSettings.approvalModes.map(\.title), nil, nil)
    private let allowedSlot = NSStackView()
    private(set) var allowedRows: [SettingsRow] = []

    // Modelli › Riserva e aiutanti
    let fallbackModel = SettingsControl.popup(ArcSettingsPages.localModels.map(\.title), nil, nil)
    private(set) var fallbackRow: SettingsRow!
    static let localModels: [(id: String, title: String)] = [("qwen3.5:9b", "Arc Light"), ("qwen3.8:27b", "Arc Medium"), ("qwen3.6:35b-coding", "Arc Heavy")]

    // Limiti (and the helpers' number)
    private(set) var limitPopups: [String: NSPopUpButton] = [:]

    // Voce
    let dictationShortcut = SettingsButton(title: "", target: nil, action: nil)
    let voiceLanguage = SettingsControl.popup(VoiceSettings.languages.map(\.title), nil, nil)
    let voiceMax = SettingsControl.popup(VoiceSettings.durations.map { $0 == 0 ? "Nessun limite" : $0 < 60 ? "\($0) secondi" : "\($0 / 60) minut\($0 == 60 ? "o" : "i")" }, nil, nil)
    let readAloud = SettingsControl.toggle(nil, nil)
    let voiceName = SettingsControl.popup(VoiceSettings.voices.map(\.title), nil, nil)
    private(set) var voiceRow: SettingsRow!

    /// Hooks the work window sets; without one the control does nothing.
    var onNoticesChanged: (() -> Void)?
    var onTestNotification: ((@escaping (TestNoticeResult) -> Void) -> Void)?
    /// Opens System Settings › Notifications on Earendel; the check replaces it.
    var openNotificationSettings: () -> Void = {
        if let url = URL(string: "x-apple.systempreferences:com.apple.Notifications-Settings.extension?id=com.formray.earendel") { NSWorkspace.shared.open(url) }
    }
    var onShortcutsChanged: (() -> Void)?
    var onVoiceChanged: (() -> Void)?
    var onImportRepository: ((URL) -> Void)?
    /// One request to the host or the chat (method, path, body); tests replace it.
    var request: (String, String, [String: Any]?, @escaping (Int, [String: Any]?) -> Void) -> Void = { _, _, _, done in done(0, nil) }
    /// The panel that picks a folder; the check answers without it.
    var pickFolder: (String, @escaping (URL?) -> Void) -> Void = { prompt, done in
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = false
        panel.prompt = prompt
        panel.begin { done($0 == .OK ? panel.url : nil) }
    }

    init(defaults: UserDefaults) {
        self.defaults = defaults
        super.init()
        let zones = [""] + TimeZone.knownTimeZoneIdentifiers.sorted()
        timeZone.removeAllItems()
        timeZone.addItems(withTitles: zones.map { $0.isEmpty ? "Come il Mac (\(TimeZone.current.identifier))" : $0 })
        for (index, zone) in zones.enumerated() { timeZone.item(at: index)?.representedObject = zone }
    }

    deinit { if let monitor { NSEvent.removeMonitor(monitor) } }

    private func wire(_ control: NSControl, _ action: Selector) {
        control.target = self
        control.action = action
    }

    // MARK: - Pages

    func notificationsPage() -> NSView {
        wire(notify, #selector(noticeChanged(_:)))
        wire(testNotice, #selector(testPressed(_:)))
        testRow = SettingsRow("testNotice", control: testNotice)
        var kinds: [NSView] = []
        for kind in ArcNotice.allCases {
            let control = SettingsControl.toggle(self, #selector(noticeChanged(_:)))
            notices[kind] = control
            kinds.append(SettingsRow("notice." + kind.rawValue, control: control))
        }
        return SettingsPageView(title: "Notifiche", summary: SettingsSection.notifications.summary, groups: [
            SettingsGroup("Notifiche di macOS", footnote: "La prima volta macOS chiede il permesso. Si cambia anche in Impostazioni di Sistema › Notifiche.",
                          [SettingsRow("notify", control: notify), testRow]),
            SettingsGroup("Per tipo", footnote: "Fare clic su una notifica apre la chat o la pagina dove rispondere.", kinds),
        ])
    }

    func shortcutsPage() -> NSView {
        shortcutSearch.placeholderString = "Cerca: nome o tasti"
        shortcutSearch.delegate = self
        shortcutSearch.translatesAutoresizingMaskIntoConstraints = false
        shortcutSearch.widthAnchor.constraint(equalToConstant: SettingsStyle.fieldWidth).isActive = true
        wire(resetShortcuts, #selector(resetShortcutsPressed(_:)))
        shortcutStack.orientation = .vertical
        shortcutStack.alignment = .leading
        shortcutStack.spacing = SettingsStyle.groupSpacing
        let page = SettingsPageView(title: "Scorciatoie", summary: SettingsSection.shortcuts.summary, groups: [
            SettingsGroup("Scorciatoie", footnote: "Esc mentre registri lascia la scorciatoia com’era. Quick Entry si sceglie in Generale.",
                          [SettingsRow("shortcutSearch", control: shortcutSearch), SettingsRow("shortcutsReset", control: resetShortcuts)]),
        ])
        page.stack.addArrangedSubview(shortcutStack)
        shortcutStack.widthAnchor.constraint(equalTo: page.stack.widthAnchor).isActive = true
        showShortcuts()
        return page
    }

    func chatPage() -> NSView {
        wire(personality, #selector(hostChanged(_:)))
        wire(timeZone, #selector(hostChanged(_:)))
        hostRows["personality"] = SettingsRow("personality", control: personality)
        hostRows["timeZone"] = SettingsRow("timeZone", control: timeZone)
        return SettingsPageView(title: "Chat", summary: SettingsSection.chat.summary, groups: [
            SettingsGroup("Personalità", footnote: "Una riga sola di tono: Arc resta Arc, le sue regole non cambiano. Vale dal prossimo messaggio.", [hostRows["personality"]!]),
            SettingsGroup("Fuso orario", footnote: "Arc lo usa per «oggi», «domani» e le date dei lavori.", [hostRows["timeZone"]!]),
        ])
    }

    func sessionsPage() -> NSView {
        wire(autoArchive, #selector(sessionsChanged(_:)))
        wire(projectsFolder, #selector(projectsFolderPressed(_:)))
        projectsFolderRow = SettingsRow("projectsFolder", control: projectsFolder)
        archivedSlot.orientation = .vertical
        archivedSlot.alignment = .leading
        let page = SettingsPageView(title: "Sessioni", summary: SettingsSection.sessions.summary, groups: [
            SettingsGroup("Archiviazione", footnote: "Una chat archiviata non si cancella: resta qui sotto e nella barra laterale tra le archiviate.",
                          [SettingsRow("autoArchive", control: autoArchive)]),
        ])
        page.stack.addArrangedSubview(archivedSlot)
        archivedSlot.widthAnchor.constraint(equalTo: page.stack.widthAnchor).isActive = true
        page.stack.addArrangedSubview(SettingsGroup("Progetti nuovi", [projectsFolderRow]))
        page.stack.arrangedSubviews.last?.widthAnchor.constraint(equalTo: page.stack.widthAnchor).isActive = true
        showArchived(nil)
        return page
    }

    func workspacePage() -> NSView {
        wire(workFolder, #selector(workFolderPressed(_:)))
        wire(repoRoots, #selector(addRootPressed(_:)))
        wire(clearRoots, #selector(clearRootsPressed(_:)))
        repoExcludes.delegate = self
        workFolderRow = SettingsRow("workFolder", control: workFolder)
        let roots = NSStackView(views: [repoRoots, clearRoots])
        roots.spacing = 8
        repoRootsRow = SettingsRow("repoRoots", control: roots)
        terminalEnv.isAutomaticQuoteSubstitutionEnabled = false
        terminalEnv.delegate = self
        terminalEnvRow = SettingsRow("terminalEnv", control: SettingsTextArea(terminalEnv))
        repoSlot.orientation = .vertical
        repoSlot.alignment = .leading
        let page = SettingsPageView(title: "Spazio di lavoro", summary: SettingsSection.workspace.summary, groups: [
            SettingsGroup("Cartella di lavoro", [workFolderRow]),
        ])
        page.stack.addArrangedSubview(repoSlot)
        repoSlot.widthAnchor.constraint(equalTo: page.stack.widthAnchor).isActive = true
        page.stack.addArrangedSubview(SettingsGroup("Terminale", footnote: "Le variabili valgono per i terminali che apri da adesso. PATH, HOME e le variabili di Earendel restano sue.",
                                                    [terminalFontRow(), terminalEnvRow]))
        page.stack.arrangedSubviews.last?.widthAnchor.constraint(equalTo: page.stack.widthAnchor).isActive = true
        showRepositories()
        return page
    }

    /// Carattere del terminale: a menu of the families (TerminalFont.choices) and, under it, the
    /// prompt drawn in the chosen one; a choice applies at once to the open terminals.
    private func terminalFontRow() -> SettingsRow {
        let choices = TerminalFont.choices()
        let menu = SettingsControl.popup(choices.map { $0 == TerminalFont.bundledFamily ? "\($0) (incluso)" : $0 }, nil, nil)
        menu.identifier = NSUserInterfaceItemIdentifier("terminalFontMenu")
        menu.selectItem(at: choices.firstIndex(of: TerminalFont.chosen()) ?? 0)
        let preview = TerminalFontPreview(frame: .zero)
        let control = NSStackView(views: [menu, preview])
        control.orientation = .vertical
        control.alignment = .trailing
        control.spacing = 6
        let target = TerminalFontTarget { index in
            guard choices.indices.contains(index) else { return }
            TerminalFont.choose(choices[index])
            preview.family = choices[index]
        }
        menu.target = target
        menu.action = #selector(TerminalFontTarget.fire(_:))
        objc_setAssociatedObject(menu, &TerminalFontTarget.key, target, .OBJC_ASSOCIATION_RETAIN)
        return SettingsRow("terminalFont", control: control)
    }

    func securityPage() -> NSView {
        wire(redactSecrets, #selector(hostChanged(_:)))
        wire(approvalTimeout, #selector(hostChanged(_:)))
        wire(approvalMode, #selector(hostChanged(_:)))
        hostRows["approvalMode"] = SettingsRow("approvalMode", control: approvalMode)
        allowedSlot.orientation = .vertical
        allowedSlot.alignment = .leading
        hostRows["redactSecrets"] = SettingsRow("redactSecrets", control: redactSecrets)
        hostRows["approvalTimeout"] = SettingsRow("approvalTimeout", control: approvalTimeout)
        let programs = "python3, node, rustc, ffmpeg, ffprobe in chat; nei progetti gli strumenti di sviluppo, solo nella cartella del progetto"
        let page = SettingsPageView(title: "Sicurezza", summary: SettingsSection.security.summary, groups: [
            SettingsGroup("Comandi di Arc", footnote: "Con un’approvazione il lavoro si ferma finché rispondi: Consenti, Nega o Consenti sempre. Una richiesta scaduta vale come Nega.", [
                SettingsRow(title: settingsItem("commandPolicy").title, detail: settingsItem("commandPolicy").detail + " Programmi: " + programs + ".",
                            control: nil, item: settingsItem("commandPolicy")),
                hostRows["approvalMode"]!, hostRows["approvalTimeout"]!,
            ]),
        ])
        page.stack.addArrangedSubview(allowedSlot)
        allowedSlot.widthAnchor.constraint(equalTo: page.stack.widthAnchor).isActive = true
        let secrets = SettingsGroup("Segreti", footnote: "I modelli sul Mac non mandano niente fuori; per loro il testo resta com’è.", [hostRows["redactSecrets"]!])
        page.stack.addArrangedSubview(secrets)
        secrets.widthAnchor.constraint(equalTo: page.stack.widthAnchor).isActive = true
        showAllowed([])
        return page
    }

    /// «Consenti sempre»: each command with Togli, which makes it ask again.
    private func showAllowed(_ commands: [String]) {
        allowedSlot.arrangedSubviews.forEach { $0.removeFromSuperview() }
        allowedRows = commands.map { command in
            let remove = SettingsControl.button("Togli", role: .danger, self, #selector(removeAllowedPressed(_:)))
            remove.toolTip = command
            let row = SettingsRow(title: command, detail: "", control: remove)
            row.titleLabel.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
            return row
        }
        let header = SettingsRow("allowedCommands", control: nil)
        let rows: [NSView] = [header] + (allowedRows.isEmpty ? [settingsState("Nessuno: compaiono qui quando scegli «Consenti sempre».")] : allowedRows)
        let group = SettingsGroup("Comandi sempre permessi", rows)
        allowedSlot.addArrangedSubview(group)
        group.widthAnchor.constraint(equalTo: allowedSlot.widthAnchor).isActive = true
    }

    @objc func removeAllowedPressed(_ sender: NSButton) {
        guard let command = sender.toolTip else { return }
        var value = ArcHostSettings(url: hostURL)
        value.allowCommands.removeAll { $0 == command }
        _ = value.save(to: hostURL)
        load()
    }

    let helperEffort = SettingsControl.popup(ArcHostSettings.helperEfforts.map(\.title), nil, nil)

    /// The slot of Fornitori › Account where the sign-in with a subscription goes (ai/chatgpt-signin
    /// mounts its view here); until then the rows say what each provider allows.
    let accountsSlot = NSStackView()

    /// Fornitori › Account: sign-in with a subscription where a provider allows it, else why not.
    func accountsPage() -> NSView {
        accountsSlot.orientation = .vertical
        accountsSlot.alignment = .leading
        accountsSlot.identifier = NSUserInterfaceItemIdentifier("Account")
        let page = SettingsPageView(title: "Account", summary: "Accedi con l’abbonamento dove il fornitore lo permette; altrove serve la chiave API.", groups: [
            SettingsGroup("Account", footnote: "Le chiavi API si mettono in Fornitori › Chiavi API. I messaggi di una chat con un modello cloud escono dal Mac.", [
                SettingsRow("accountChatGPT", control: nil), SettingsRow("accountAnthropic", control: nil), SettingsRow("accountXAI", control: nil),
            ]),
        ])
        page.stack.addArrangedSubview(accountsSlot)
        accountsSlot.widthAnchor.constraint(equalTo: page.stack.widthAnchor).isActive = true
        return page
    }

    /// Modelli › Aiutanti: how many at once (never more than the memory allows), steps, minutes, thinking.
    func helpersPage() -> NSView {
        wire(helperEffort, #selector(hostChanged(_:)))
        return SettingsPageView(title: "Aiutanti", summary: "Arc affida parti del lavoro ad aiutanti che leggono, cercano e scrivono per lui.", groups: [
            SettingsGroup("Aiutanti", footnote: "Il motore li lancia insieme solo se la memoria libera basta; altrimenti uno alla volta. Valgono dal prossimo lavoro.", [
                SettingsRow("maxHelpers", control: limitPopup("max_helpers")),
                SettingsRow("limit.helper_turns", control: limitPopup("helper_turns")),
                SettingsRow("limit.helper_minutes", control: limitPopup("helper_minutes")),
                SettingsRow("helperEffort", control: helperEffort),
            ]),
        ])
    }

    func reservePage() -> NSView {
        wire(fallbackModel, #selector(fallbackChanged(_:)))
        fallbackRow = SettingsRow("fallbackModel", control: fallbackModel)
        return SettingsPageView(title: "Riserva", summary: "Chi risponde quando un modello cloud non può.", groups: [
            SettingsGroup("Modello di riserva", footnote: "Sempre un modello sul Mac: con la riserva niente esce dal Mac.", [fallbackRow]),
        ])
    }

    /// Avanzate › Limiti di Arc: a group for the window's Avanzate page.
    func limitsGroup() -> SettingsGroup {
        let rows = ArcHostSettings.limits.filter { !ArcHostSettings.helperKeys.contains($0.key) }.map { SettingsRow("limit." + $0.key, control: limitPopup($0.key)) }
        return SettingsGroup("Limiti di Arc", footnote: "Valgono dal prossimo lavoro. Più alti: lavori più lunghi e più memoria; i valori fuori dai limiti sicuri non si possono scegliere.", rows)
    }

    private func limitPopup(_ key: String) -> NSPopUpButton {
        let limit = ArcHostSettings.limits.first { $0.key == key }!
        let values = Array(stride(from: limit.range.lowerBound, through: limit.range.upperBound, by: limit.step))
            + (limit.range.contains(limit.standard) && (limit.standard - limit.range.lowerBound) % limit.step != 0 ? [limit.standard] : [])
        let popup = SettingsControl.popup([], self, #selector(hostChanged(_:)))
        for value in values.sorted() {
            popup.addItem(withTitle: value == limit.standard ? "\(value) (predefinito)" : "\(value)")
            popup.lastItem?.representedObject = value
        }
        limitPopups[key] = popup
        return popup
    }

    func voicePage() -> NSView {
        wire(dictationShortcut, #selector(recordDictation(_:)))
        for control in [voiceLanguage, voiceMax, readAloud, voiceName] as [NSControl] { wire(control, #selector(voiceChanged(_:))) }
        voiceRow = SettingsRow("voiceName", control: voiceName)
        return SettingsPageView(title: "Voce", summary: SettingsSection.voice.summary, groups: [
            SettingsGroup("Dettatura", footnote: "Il riconoscimento della voce gira sul Mac: l’audio non esce.", [
                SettingsRow("dictationShortcut", control: dictationShortcut), SettingsRow("voiceLanguage", control: voiceLanguage),
                SettingsRow("voiceMax", control: voiceMax),
            ]),
            SettingsGroup("Lettura ad alta voce", footnote: "Kokoro legge sul Mac. Valgono anche per la chat aperta.", [SettingsRow("readAloud", control: readAloud), voiceRow]),
        ])
    }

    // MARK: - State

    func load() {
        ArcNotice.register(defaults)
        defaults.register(defaults: [ArcWorkSettings.notifyKey: true])
        notify.state = defaults.bool(forKey: ArcWorkSettings.notifyKey) ? .on : .off
        for (kind, control) in notices {
            control.state = defaults.bool(forKey: kind.key) ? .on : .off
            control.isEnabled = notify.state == .on
        }
        let host = ArcHostSettings(url: hostURL)
        personality.selectItem(at: ArcHostSettings.personalities.firstIndex { $0.id == host.personality } ?? 0)
        timeZone.selectItem(at: max(0, timeZone.itemArray.firstIndex { $0.representedObject as? String == host.timeZone } ?? 0))
        redactSecrets.state = host.redactSecrets ? .on : .off
        approvalTimeout.selectItem(at: Self.approvalChoices.firstIndex(of: host.approvalMinutes) ?? Self.approvalChoices.count - 1)
        approvalMode.selectItem(at: ArcHostSettings.approvalModes.firstIndex { $0.id == host.approvalMode } ?? 0)
        helperEffort.selectItem(at: ArcHostSettings.helperEfforts.firstIndex { $0.id == host.helperEffort } ?? 0)
        showAllowed(host.allowCommands)
        for (key, popup) in limitPopups {
            popup.selectItem(at: max(0, popup.itemArray.firstIndex { $0.representedObject as? Int == host.number(key) } ?? 0))
        }
        autoArchive.selectItem(at: SessionSettings.choices.firstIndex(of: SessionSettings.archiveDays(defaults)) ?? 0)
        let folder = defaults.string(forKey: SessionSettings.projectsFolderKey)
        projectsFolderRow?.say(folder.map { "Si apre in \(($0 as NSString).abbreviatingWithTildeInPath)." } ?? "")
        let work = defaults.string(forKey: WorkspaceSettings.folderKey)
        workFolderRow?.say(work.map { "Il terminale si apre in \(($0 as NSString).abbreviatingWithTildeInPath)." } ?? "")
        repoExcludes.stringValue = (defaults.stringArray(forKey: WorkspaceSettings.excludesKey) ?? WorkspaceSettings.standardExcludes).joined(separator: ", ")
        terminalEnv.string = defaults.string(forKey: WorkspaceSettings.envKey) ?? ""
        VoiceSettings.register(defaults)
        voiceLanguage.selectItem(at: VoiceSettings.languages.firstIndex { $0.id == defaults.string(forKey: VoiceSettings.languageKey) } ?? 0)
        voiceMax.selectItem(at: VoiceSettings.durations.firstIndex(of: defaults.integer(forKey: VoiceSettings.maxSecondsKey)) ?? 0)
        readAloud.state = defaults.bool(forKey: VoiceSettings.readAloudKey) ? .on : .off
        voiceName.selectItem(at: VoiceSettings.voices.firstIndex { $0.id == VoiceSettings.voice(defaults) } ?? 0)
        dictationShortcut.title = recording == "dictation" ? "Premi la combinazione…" : AppShortcuts.current("dictation", defaults)?.title ?? "Nessuna"
        showShortcuts()
    }

    /// The host's choices as the controls show them.
    var hostChoice: ArcHostSettings {
        var value = ArcHostSettings(url: hostURL)
        value.personality = ArcHostSettings.personalities[max(0, personality.indexOfSelectedItem)].id
        value.timeZone = timeZone.selectedItem?.representedObject as? String ?? ""
        value.redactSecrets = redactSecrets.state == .on
        value.approvalMinutes = Self.approvalChoices[max(0, approvalTimeout.indexOfSelectedItem)]
        value.approvalMode = ArcHostSettings.approvalModes[max(0, approvalMode.indexOfSelectedItem)].id
        value.helperEffort = ArcHostSettings.helperEfforts[max(0, helperEffort.indexOfSelectedItem)].id
        for (key, popup) in limitPopups { if let n = popup.selectedItem?.representedObject as? Int { value.numbers[key] = n } }
        return value
    }

    // MARK: - Actions

    @objc func noticeChanged(_ sender: Any?) {
        defaults.set(notify.state == .on, forKey: ArcWorkSettings.notifyKey)
        for (kind, control) in notices {
            defaults.set(control.state == .on, forKey: kind.key)
            control.isEnabled = notify.state == .on
        }
        onNoticesChanged?()
    }

    @objc func testPressed(_ sender: Any?) {
        guard let onTestNotification else { return testRow.say("La prova parte quando la finestra di Earendel è aperta.", problem: true) }
        testRow.say("Controllo il permesso di macOS…")
        onTestNotification { [weak self] result in
            guard let self else { return }
            self.testRow.say(result.text, problem: result.problem)
            // Only System Settings can change a no or a silent style: it opens on Earendel.
            if result == .denied || result == .silent { self.openNotificationSettings() }
        }
    }

    @objc func hostChanged(_ sender: Any?) {
        let row = (sender as? NSView).flatMap { view in sequence(first: view, next: \.superview).first { $0 is SettingsRow } } as? SettingsRow
        guard hostChoice.save(to: hostURL) else {
            load()
            row?.say("Impostazione non salvata: controlla i permessi di Application Support/Earendel.", problem: true)
            return
        }
        row?.say("")
    }

    @objc func fallbackChanged(_ sender: Any?) {
        let model = Self.localModels[max(0, fallbackModel.indexOfSelectedItem)].id
        request("POST", "/earendel/cloud/config", ["fallback_model": model]) { [weak self] code, _ in
            self?.fallbackRow.say(code == 200 ? "" : "Il motore non ha risposto: la riserva resta quella di prima.", problem: code != 200)
            if code != 200 { self?.loadFallback() }
        }
    }

    /// The cloud's configuration says which local model stands in.
    func loadFallback() {
        request("GET", "/earendel/cloud", nil) { [weak self] code, value in
            guard let self, code == 200 else { return }
            let config = value?["config"] as? [String: Any] ?? value ?? [:]
            if let model = config["fallback_model"] as? String, let index = Self.localModels.firstIndex(where: { $0.id == model }) {
                self.fallbackModel.selectItem(at: index)
            }
        }
    }

    @objc func sessionsChanged(_ sender: Any?) {
        defaults.set(SessionSettings.choices[max(0, autoArchive.indexOfSelectedItem)], forKey: SessionSettings.archiveDaysKey)
    }

    @objc func projectsFolderPressed(_ sender: Any?) {
        pickFolder("Usa questa cartella") { [weak self] url in
            guard let self, let url else { return }
            self.defaults.set(url.path, forKey: SessionSettings.projectsFolderKey)
            self.load()
        }
    }

    /// The archived chats from the chat (`GET /api/v1/chats/archived`), each with Ripristina.
    func refreshArchived() {
        request("GET", "/api/v1/chats/archived?page=1", nil) { [weak self] code, value in
            self?.showArchived(code == 200 ? (value?["chats"] as? [[String: Any]] ?? []) : nil)
        }
    }

    private func showArchived(_ chats: [[String: Any]]?) {
        archivedSlot.arrangedSubviews.forEach { $0.removeFromSuperview() }
        archivedRows = (chats ?? []).prefix(50).compactMap { chat in
            guard let id = chat["id"] as? String, validChatID(id) else { return nil }
            let restore = SettingsControl.button("Ripristina")
            restore.identifier = NSUserInterfaceItemIdentifier("restore-" + id)
            restore.target = self
            restore.action = #selector(restorePressed(_:))
            let title = oneLine(chat["title"] as? String ?? "")
            return SettingsRow(title: title.isEmpty ? "Sessione senza titolo" : title, detail: "", control: restore)
        }
        var rows: [NSView] = archivedRows
        if chats == nil { rows = [settingsState("La chat non è ancora pronta: l’elenco arriva appena risponde.")] }
        else if rows.isEmpty { rows = [settingsState("Nessuna chat archiviata.")] }
        let group = SettingsGroup("Archiviate", rows)
        group.identifier = NSUserInterfaceItemIdentifier("archived")
        archivedSlot.addArrangedSubview(group)
        group.widthAnchor.constraint(equalTo: archivedSlot.widthAnchor).isActive = true
    }

    @objc func restorePressed(_ sender: NSButton) {
        guard let id = sender.identifier?.rawValue.replacingOccurrences(of: "restore-", with: ""), validChatID(id) else { return }
        // Open WebUI's archive call toggles: on an archived chat it restores it.
        request("POST", "/api/v1/chats/\(id)/archive", nil) { [weak self] _, _ in self?.refreshArchived() }
    }

    @objc func workFolderPressed(_ sender: Any?) {
        pickFolder("Usa questa cartella") { [weak self] url in
            guard let self, let url else { return }
            self.defaults.set(url.path, forKey: WorkspaceSettings.folderKey)
            self.load()
        }
    }

    @objc func addRootPressed(_ sender: Any?) {
        pickFolder("Cerca qui") { [weak self] url in
            guard let self, let url else { return }
            let roots = (self.defaults.stringArray(forKey: WorkspaceSettings.rootsKey) ?? []).filter { $0 != url.path } + [url.path]
            self.defaults.set(roots, forKey: WorkspaceSettings.rootsKey)
            self.showRepositories()
        }
    }

    @objc func clearRootsPressed(_ sender: Any?) {
        defaults.removeObject(forKey: WorkspaceSettings.rootsKey)
        showRepositories()
    }

    /// The repositories under the chosen folders, each with Importa (a copy for Arc's projects).
    func showRepositories() {
        repoSlot.arrangedSubviews.forEach { $0.removeFromSuperview() }
        let roots = (defaults.stringArray(forKey: WorkspaceSettings.rootsKey) ?? []).map { URL(fileURLWithPath: $0) }
        let excludes = defaults.stringArray(forKey: WorkspaceSettings.excludesKey) ?? WorkspaceSettings.standardExcludes
        repoRootsRow?.say(roots.isEmpty ? "" : roots.map { ($0.path as NSString).abbreviatingWithTildeInPath }.joined(separator: ", "))
        clearRoots.isEnabled = !roots.isEmpty
        let found = WorkspaceSettings.repositories(roots: roots, excludes: excludes)
        repoRows = found.map { url in
            let button = SettingsControl.button("Importa…")
            button.identifier = NSUserInterfaceItemIdentifier("repo-" + url.path)
            button.target = self
            button.action = #selector(importRepositoryPressed(_:))
            return SettingsRow(title: url.lastPathComponent, detail: (url.path as NSString).abbreviatingWithTildeInPath, control: button)
        }
        var rows: [NSView] = [repoRootsRow!, SettingsRow("repoExcludes", control: repoExcludes)]
        let listed = SettingsRow("repoList", control: nil)
        listed.say(roots.isEmpty ? "Aggiungi una cartella per cercarli." : found.isEmpty ? "Nessun repository git in queste cartelle." : "\(found.count) trovat\(found.count == 1 ? "o" : "i").")
        rows.append(listed)
        rows += repoRows
        let group = SettingsGroup("Repository", rows)
        group.identifier = NSUserInterfaceItemIdentifier("repositories")
        repoSlot.addArrangedSubview(group)
        group.widthAnchor.constraint(equalTo: repoSlot.widthAnchor).isActive = true
    }

    @objc func importRepositoryPressed(_ sender: NSButton) {
        guard let path = sender.identifier?.rawValue.replacingOccurrences(of: "repo-", with: "") else { return }
        onImportRepository?(URL(fileURLWithPath: path))
    }

    func controlTextDidEndEditing(_ notification: Notification) {
        guard (notification.object as? NSTextField) === repoExcludes else { return }
        let names = repoExcludes.stringValue.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
        defaults.set(names, forKey: WorkspaceSettings.excludesKey)
        showRepositories()
    }

    func controlTextDidChange(_ notification: Notification) {
        if (notification.object as? NSTextField) === shortcutSearch { showShortcuts() }
    }

    /// The terminal's variables: saved as typed, with what was refused said under the field.
    func saveTerminalEnv() {
        defaults.set(terminalEnv.string, forKey: WorkspaceSettings.envKey)
        let parsed = WorkspaceSettings.parse(terminalEnv.string)
        terminalEnvRow.say(parsed.problems.isEmpty ? (parsed.env.isEmpty ? "" : "\(parsed.env.count) variabil\(parsed.env.count == 1 ? "e" : "i") per i prossimi terminali.")
                           : "Non usate: " + parsed.problems.joined(separator: " "), problem: !parsed.problems.isEmpty)
    }

    @objc func voiceChanged(_ sender: Any?) {
        defaults.set(VoiceSettings.languages[max(0, voiceLanguage.indexOfSelectedItem)].id, forKey: VoiceSettings.languageKey)
        defaults.set(VoiceSettings.durations[max(0, voiceMax.indexOfSelectedItem)], forKey: VoiceSettings.maxSecondsKey)
        defaults.set(readAloud.state == .on, forKey: VoiceSettings.readAloudKey)
        defaults.set(VoiceSettings.voices[max(0, voiceName.indexOfSelectedItem)].id, forKey: VoiceSettings.voiceKey)
        onVoiceChanged?()
    }

    // MARK: - Shortcuts

    func showShortcuts() {
        shortcutStack.arrangedSubviews.forEach { $0.removeFromSuperview() }
        shortcutRows = [:]
        shortcutButtons = [:]
        let shown = AppShortcuts.search(shortcutSearch.stringValue, defaults)
        let doubled = AppShortcuts.duplicates(defaults)
        var groups: [(String, [NSView])] = []
        for shortcut in shown {
            let button = SettingsButton(title: recording == shortcut.id ? "Premi la combinazione…" : AppShortcuts.current(shortcut.id, defaults)?.title ?? "Nessuna",
                                  target: self, action: #selector(recordPressed(_:)))
            button.identifier = NSUserInterfaceItemIdentifier("shortcut-" + shortcut.id)
            let clear = NSButton(image: NSImage(systemSymbolName: "xmark.circle", accessibilityDescription: "Togli") ?? NSImage(), target: self, action: #selector(clearPressed(_:)))
            clear.isBordered = false
            clear.identifier = NSUserInterfaceItemIdentifier("clear-" + shortcut.id)
            clear.toolTip = "Nessuna scorciatoia"
            let control = NSStackView(views: [button, clear])
            control.spacing = 4
            let row = SettingsRow(title: shortcut.title, detail: "", control: control)
            row.identifier = NSUserInterfaceItemIdentifier("shortcut." + shortcut.id)
            if doubled.contains(shortcut.id) { row.say("Usata due volte: cambiane una.", problem: true) }
            shortcutRows[shortcut.id] = row
            shortcutButtons[shortcut.id] = button
            if let index = groups.firstIndex(where: { $0.0 == shortcut.group }) { groups[index].1.append(row) } else { groups.append((shortcut.group, [row])) }
        }
        if groups.isEmpty { groups = [("Nessun risultato", [settingsState("Nessuna scorciatoia con queste parole.")])] }
        for (title, rows) in groups {
            let group = SettingsGroup(title, rows)
            shortcutStack.addArrangedSubview(group)
            group.widthAnchor.constraint(equalTo: shortcutStack.widthAnchor).isActive = true
        }
    }

    @objc func recordPressed(_ sender: NSButton) {
        guard let id = sender.identifier?.rawValue.replacingOccurrences(of: "shortcut-", with: "") else { return }
        startRecording(id)
    }

    @objc func recordDictation(_ sender: Any?) { startRecording("dictation") }

    func startRecording(_ id: String) {
        if let monitor { NSEvent.removeMonitor(monitor) }
        recording = id
        load()
        monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            guard let self, self.recording != nil else { return event }
            self.pressed(QuickEntryShortcut(event: event))
            return nil
        }
    }

    /// The combination pressed while recording `recording`; Esc alone stops without a change.
    func pressed(_ shortcut: QuickEntryShortcut) {
        if let monitor { NSEvent.removeMonitor(monitor) }
        monitor = nil
        guard let id = recording else { return }
        recording = nil
        if shortcut.keyCode == UInt32(kVK_Escape) && shortcut.modifiers.isEmpty { return load() }
        if let problem = AppShortcuts.conflict(id, shortcut, defaults: defaults, quickEntry: quickEntryShortcut(), system: systemShortcuts()) {
            load()
            return say(id, problem)
        }
        AppShortcuts.set(id, shortcut, defaults)
        load()
        onShortcutsChanged?()
    }

    private func say(_ id: String, _ text: String) {
        if id == "dictation" { (dictationShortcut.superview as? SettingsRow ?? sequence(first: dictationShortcut as NSView, next: \.superview).first { $0 is SettingsRow } as? SettingsRow)?.say(text, problem: true) }
        shortcutRows[id]?.say(text, problem: true)
    }

    @objc func clearPressed(_ sender: NSButton) {
        guard let id = sender.identifier?.rawValue.replacingOccurrences(of: "clear-", with: "") else { return }
        AppShortcuts.set(id, nil, defaults)
        load()
        onShortcutsChanged?()
    }

    @objc func resetShortcutsPressed(_ sender: Any?) {
        SettingsConfirm.ask(window, title: "Ripristinare tutte le scorciatoie?", text: "Ogni comando torna alla combinazione iniziale. Quick Entry resta com’è.",
                            action: "Ripristina tutte") { [weak self] in
            guard let self else { return }
            AppShortcuts.resetAll(self.defaults)
            self.load()
            self.onShortcutsChanged?()
        }
    }
}

extension ArcSettingsPages: NSTextViewDelegate {
    func textDidChange(_ notification: Notification) {
        if (notification.object as? NSTextView) === terminalEnv { saveTerminalEnv() }
    }
}

/// The menu's target for Carattere del terminale (kept alive by the menu).
final class TerminalFontTarget: NSObject {
    static var key = 0
    let pick: (Int) -> Void
    init(_ pick: @escaping (Int) -> Void) { self.pick = pick }
    @objc func fire(_ sender: NSPopUpButton) { pick(sender.indexOfSelectedItem) }
}
