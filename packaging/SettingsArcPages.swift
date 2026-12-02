import Carbon.HIToolbox
import Cocoa

/// The pages ai/settings-complete adds to Impostazioni: Notifiche, Scorciatoie, Chat, Sessioni,
/// Spazio di lavoro, Sicurezza, Voce, plus Modelli › Sotto-agenti e Riserva and Avanzate › Limiti di
/// Arc. Built from SettingsKit like the others; the window holds one of these (`arc`). App choices
/// live in UserDefaults, the host's in arc-settings.json (ArcSettings.swift).
final class ArcSettingsPages: NSObject, NSTextFieldDelegate, NSSearchFieldDelegate {
    let defaults: UserDefaults
    var hostURL = ArcHostSettings.defaultURL
    weak var window: NSWindow?

    // Notifiche
    let notify = SettingsControl.toggle(nil, nil)
    let testNotice = SettingsControl.button(L("Prova notifica"))
    private(set) var testRow: SettingsRow!
    private(set) var notices: [ArcNotice: SettingsSwitch] = [:]

    // Scorciatoie
    let shortcutSearch = SettingsField(string: "")
    let resetShortcuts = SettingsControl.button(L("Ripristina tutte"), role: .danger)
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
    let autoArchive = SettingsControl.popup(SessionSettings.choices.map { $0 == 0 ? L("Mai") : L("Dopo \($0) giorni") }, nil, nil)
    let projectsFolder = SettingsControl.button(L("Scegli…"))
    private(set) var projectsFolderRow: SettingsRow!
    private let archivedSlot = NSStackView()
    private(set) var archivedRows: [SettingsRow] = []

    // Spazio di lavoro
    let workFolder = SettingsControl.button(L("Scegli…"))
    private(set) var workFolderRow: SettingsRow!
    let repoRoots = SettingsControl.button(L("Aggiungi…"))
    let clearRoots = SettingsControl.button(L("Svuota"), role: .danger)
    private(set) var repoRootsRow: SettingsRow!
    let repoExcludes = SettingsControl.field("node_modules, build")
    private let repoSlot = NSStackView()
    private(set) var repoRows: [SettingsRow] = []
    let terminalEnv = NSTextView()
    private(set) var terminalEnvRow: SettingsRow!

    // Sicurezza
    let redactSecrets = SettingsControl.toggle(nil, nil)
    let approvalTimeout = SettingsControl.popup(ArcSettingsPages.approvalChoices.map { L("\($0) minuti") }, nil, nil)
    static let approvalChoices = [2, 5, 10, 15, 30]
    let approvalMode = SettingsControl.popup(ArcHostSettings.approvalModes.map(\.title), nil, nil)
    let terminalLevel = SettingsControl.popup(ArcHostSettings.terminalLevels.map(\.title), nil, nil)
    private let allowedSlot = NSStackView()
    private(set) var allowedRows: [SettingsRow] = []

    // Modelli › Sotto-agenti e Riserva
    private(set) var selectedFallback: String?
    private(set) var fallbackRow: SettingsRow!
    private(set) var fallbackButtons: [NSButton] = []
    private var fallbackRoles: [SettingsRow] = []
    private var fallbackBadges: [SettingsBadge] = []
    private var namedFallbackRoles = Set<String>()
    private var fallbackRevision = 0
    private var fallbackSaving = false

    static let localModels: [(id: String, title: String)] = [("qwen3.5:9b", "Arc Light"), ("qwen3.8:27b", "Arc Medium"), ("qwen3.6:35b-coding", "Arc Heavy")]

    // Limiti (and the helpers' number)
    private(set) var limitPopups: [String: NSPopUpButton] = [:]

    // Voce
    let dictationShortcut = SettingsButton(title: "", target: nil, action: nil)
    let voiceLanguage = SettingsControl.popup(VoiceSettings.languages.map(\.title), nil, nil)
    let voiceMax = SettingsControl.popup(VoiceSettings.durations.map { $0 == 0 ? L("Nessun limite") : $0 < 60 ? L("\($0) secondi") : ($0 == 60 ? L("1 minuto") : L("\($0 / 60) minuti")) }, nil, nil)
    let readAloud = SettingsControl.toggle(nil, nil)
    let voiceName = SettingsControl.popup(VoiceSettings.voices.map(\.title), nil, nil)
    private(set) var voiceRow: SettingsRow!
    /// «Ascolta»: one sentence in the chosen voice (VoicePreview.swift), with read-aloud on or off.
    let voiceListen = SettingsButton(title: L("Ascolta"), target: nil, action: nil)
    let voiceSpinner = NSProgressIndicator()
    lazy var voicePreview: VoicePreview = {
        let preview = VoicePreview()
        preview.onChange = { [weak self] state in self?.showPreview(state) }
        return preview
    }()

    /// Hooks the work window sets; without one the control does nothing.
    var onNoticesChanged: (() -> Void)?
    var onTestNotification: ((@escaping (TestNoticeResult) -> Void) -> Void)?
    /// Opens System Settings › Notifications on Earendel; the check replaces it.
    var openNotificationSettings: () -> Void = {
        if let url = URL(string: "x-apple.systempreferences:com.apple.Notifications-Settings.extension?id=com.formray.earendel") { NSWorkspace.shared.open(url) }
    }
    var onShortcutsChanged: (() -> Void)?
    var onVoiceChanged: (() -> Void)?
    /// A voice picked in the voice menu (the chat applies it at once).
    var onVoicePicked: (() -> Void)?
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
        timeZone.addItems(withTitles: zones.map { $0.isEmpty ? L("Come il Mac (\(TimeZone.current.identifier))") : $0 })
        for (index, zone) in zones.enumerated() { timeZone.item(at: index)?.representedObject = zone }
    }

    deinit {
        if let monitor { NSEvent.removeMonitor(monitor) }
        if recording != nil { QuickEntryHotKeyCenter.shared.resume() }
    }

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
        return SettingsPageView(title: L("Notifiche"), summary: SettingsSection.notifications.summary, groups: [
            SettingsGroup(L("Notifiche di macOS"), footnote: L("La prima volta macOS chiede il permesso. Si cambia anche in Impostazioni di Sistema › Notifiche."),
                          [SettingsRow("notify", control: notify), testRow]),
            SettingsGroup(L("Per tipo"), footnote: L("Fare clic su una notifica apre la chat o la pagina dove rispondere."), kinds),
        ])
    }

    func shortcutsPage() -> NSView {
        shortcutSearch.placeholderString = L("Cerca: nome o tasti")
        shortcutSearch.delegate = self
        shortcutSearch.translatesAutoresizingMaskIntoConstraints = false
        shortcutSearch.widthAnchor.constraint(equalToConstant: SettingsStyle.fieldWidth).isActive = true
        wire(resetShortcuts, #selector(resetShortcutsPressed(_:)))
        shortcutStack.orientation = .vertical
        shortcutStack.alignment = .leading
        shortcutStack.spacing = SettingsStyle.groupSpacing
        let page = SettingsPageView(title: L("Scorciatoie"), summary: SettingsSection.shortcuts.summary, groups: [
            SettingsGroup(L("Scorciatoie"), footnote: L("Esc mentre registri lascia la scorciatoia com’era. Quick Entry si sceglie in Generale."),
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
        return SettingsPageView(title: L("Chat"), summary: SettingsSection.chat.summary, groups: [
            SettingsGroup(L("Personalità"), footnote: L("Una riga sola di tono: Arc resta Arc, le sue regole non cambiano. Vale dal prossimo messaggio."), [hostRows["personality"]!]),
            SettingsGroup(L("Fuso orario"), footnote: L("Arc lo usa per «oggi», «domani» e le date dei lavori."), [hostRows["timeZone"]!]),
        ])
    }

    func sessionsPage() -> NSView {
        wire(autoArchive, #selector(sessionsChanged(_:)))
        wire(projectsFolder, #selector(projectsFolderPressed(_:)))
        projectsFolderRow = SettingsRow("projectsFolder", control: projectsFolder)
        archivedSlot.orientation = .vertical
        archivedSlot.alignment = .leading
        let page = SettingsPageView(title: L("Sessioni"), summary: SettingsSection.sessions.summary, groups: [
            SettingsGroup(L("Archiviazione"), footnote: L("Una chat archiviata non si cancella: resta qui sotto e nella barra laterale tra le archiviate."),
                          [SettingsRow("autoArchive", control: autoArchive)]),
        ])
        page.stack.addArrangedSubview(archivedSlot)
        archivedSlot.widthAnchor.constraint(equalTo: page.stack.widthAnchor).isActive = true
        page.stack.addArrangedSubview(SettingsGroup(L("Progetti nuovi"), [projectsFolderRow]))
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
        let page = SettingsPageView(title: L("Spazio di lavoro"), summary: SettingsSection.workspace.summary, groups: [
            SettingsGroup(L("Cartella di lavoro"), [workFolderRow]),
        ])
        page.stack.addArrangedSubview(repoSlot)
        repoSlot.widthAnchor.constraint(equalTo: page.stack.widthAnchor).isActive = true
        page.stack.addArrangedSubview(SettingsGroup(L("Terminale"), footnote: L("Le variabili valgono per i terminali che apri da adesso. PATH, HOME e le variabili di Earendel restano sue."),
                                                    [terminalFontRow(), terminalEnvRow]))
        page.stack.arrangedSubviews.last?.widthAnchor.constraint(equalTo: page.stack.widthAnchor).isActive = true
        showRepositories()
        return page
    }

    /// Carattere del terminale: a menu of the families (TerminalFont.choices) and, under it, the
    /// prompt drawn in the chosen one; a choice applies at once to the open terminals.
    private func terminalFontRow() -> SettingsRow {
        let choices = TerminalFont.choices()
        let menu = SettingsControl.popup(choices.map { $0 == TerminalFont.bundledFamily ? L("\($0) (incluso)") : $0 }, nil, nil)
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
        wire(terminalLevel, #selector(terminalLevelChanged(_:)))
        hostRows["terminalLevel"] = SettingsRow("terminalLevel", control: terminalLevel)
        allowedSlot.orientation = .vertical
        allowedSlot.alignment = .leading
        hostRows["redactSecrets"] = SettingsRow("redactSecrets", control: redactSecrets)
        hostRows["approvalTimeout"] = SettingsRow("approvalTimeout", control: approvalTimeout)
        let programs = L("python3, node, rustc, ffmpeg, ffprobe")
        let page = SettingsPageView(title: L("Sicurezza"), summary: SettingsSection.security.summary, groups: [
            SettingsGroup(L("Comandi di Arc"), footnote: L("Con un’approvazione il lavoro si ferma finché rispondi: Consenti, Nega o Consenti sempre. Una richiesta scaduta vale come Nega."), [
                SettingsRow(title: settingsItem("commandPolicy").title, detail: settingsItem("commandPolicy").detail + L(" Programmi: ") + programs + ".",
                            control: nil, item: settingsItem("commandPolicy")),
                hostRows["terminalLevel"]!, hostRows["approvalMode"]!, hostRows["approvalTimeout"]!,
            ]),
        ])
        page.stack.addArrangedSubview(allowedSlot)
        allowedSlot.widthAnchor.constraint(equalTo: page.stack.widthAnchor).isActive = true
        let secrets = SettingsGroup(L("Segreti"), footnote: L("I modelli sul Mac non mandano niente fuori; per loro il testo resta com’è."), [hostRows["redactSecrets"]!])
        page.stack.addArrangedSubview(secrets)
        secrets.widthAnchor.constraint(equalTo: page.stack.widthAnchor).isActive = true
        showAllowed([])
        return page
    }

    /// «Consenti sempre»: each command with Togli, which makes it ask again.
    private func showAllowed(_ commands: [String]) {
        allowedSlot.arrangedSubviews.forEach { $0.removeFromSuperview() }
        allowedRows = commands.map { command in
            let remove = SettingsControl.button(L("Togli"), role: .danger, self, #selector(removeAllowedPressed(_:)))
            remove.toolTip = command
            let row = SettingsRow(title: command, detail: "", control: remove)
            row.titleLabel.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
            return row
        }
        let header = SettingsRow("allowedCommands", control: nil)
        let rows: [NSView] = [header] + (allowedRows.isEmpty ? [settingsState(L("Nessuno: compaiono qui quando scegli «Consenti sempre»."))] : allowedRows)
        let group = SettingsGroup(L("Comandi sempre permessi"), rows)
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
    /// «Quanto pensa Arc mentre lavora», one per level, by the host's name of its model.
    var jobThinking: [String: NSPopUpButton] = [:]
    var jobThinkingRows: [String: SettingsRow] = [:]
    private(set) var helperNumbers: [String: SettingsNumberField] = [:]

    /// Modelli › Sotto-agenti: how many at once (never more than the memory allows), steps, minutes, thinking;
    /// and how much Arc thinks while it works, per model (2026-11-29).
    func helpersPage() -> NSView {
        wire(helperEffort, #selector(hostChanged(_:)))
        let thinkingRows: [NSView] = ArcHostSettings.jobModels.map { model in
            let popup = SettingsControl.popup(ArcHostSettings.jobLevels.map(\.title), self, #selector(hostChanged(_:)))
            popup.isEnabled = false
            jobThinking[model.id] = popup
            let row = SettingsRow(title: model.slot, detail: "", control: popup, item: settingsItem("jobThinking." + model.id),
                                  icon: Self.roleIcon(model.slot), tint: SettingsPalette.accent)
            jobThinkingRows[model.id] = row
            return row
        }
        return SettingsPageView(title: L("Sotto-agenti"), summary: L("Arc affida parti del lavoro a sotto-agenti che leggono, cercano e scrivono per lui."), groups: [
            SettingsGroup(L("Sotto-agenti"), footnote: L("Il motore li lancia insieme solo se la memoria libera basta; altrimenti uno alla volta. Valgono dal prossimo lavoro."), [
                SettingsRow("maxHelpers", control: helperNumber("max_helpers")),
                SettingsRow("limit.helper_turns", control: helperNumber("helper_turns")),
                SettingsRow("helperEffort", control: helperEffort),
            ]),
            SettingsGroup(L("Quanto pensa Arc mentre lavora"), footnote: L("Vale per i passi del lavoro e i suoi sotto-agenti, dal prossimo lavoro. Il livello scelto nella chat per un lavoro vince su questo."), thinkingRows),
        ])
    }

    func loadHelperModels() {
        // Each level's real model name and, where its template reads them, its named efforts, from the
        // engine's table (earendel_core::thinking).
        request("GET", "/earendel/reasoning", nil) { [weak self] _, body in
            DispatchQueue.main.async {
                guard let self else { return }
                let models = body?["models"] as? [String: Any] ?? [:]
                let english = L10n.isEnglish
                for (id, row) in self.jobThinkingRows {
                    let entry = models[id] as? [String: Any]
                    let role = ArcHostSettings.jobModels.first { $0.id == id }?.slot ?? id
                    row.detailLabel.stringValue = role
                    row.detailLabel.isHidden = false
                    row.titleLabel.stringValue = (entry?["title"] as? String) ?? role
                    self.jobThinking[id]?.setAccessibilityLabel(row.titleLabel.stringValue)
                    self.jobThinking[id]?.isEnabled = entry != nil
                    if let popup = self.jobThinking[id] {
                        while popup.numberOfItems > ArcHostSettings.jobLevels.count { popup.removeItem(at: popup.numberOfItems - 1) }
                    }
                    self.jobThinking[id]?.item(at: 0)?.title = ArcHostSettings.autoTitle(entry?["job_default"] as? String)
                    guard let popup = self.jobThinking[id], entry?["named_levels"] as? Bool == true else { continue }
                    for level in entry?["levels"] as? [[String: Any]] ?? [] {
                        guard let value = level["id"] as? String, value != "spento", value != "acceso" else { continue }
                        popup.addItem(withTitle: (level[english ? "en" : "it"] as? String) ?? value)
                        popup.lastItem?.representedObject = "effort:" + value
                    }
                }
                self.load()
            }
        }
    }

    func reservePage() -> NSView {
        fallbackButtons = []
        fallbackRoles = []
        fallbackBadges = []
        for (index, model) in Self.localModels.enumerated() {
            let button = SettingsControl.button(L("Usa come riserva"), role: .normal, self, #selector(chooseFallback(_:)))
            button.tag = index
            let badge = SettingsBadge(L("Modello di riserva"), tone: .accent, symbol: "checkmark.circle.fill")
            let actions = NSStackView(views: [badge, button])
            actions.alignment = .centerY
            let row = SettingsRow(title: model.title, detail: "", control: actions, item: settingsItem("fallbackModel"),
                                  icon: Self.roleIcon(model.title), tint: SettingsPalette.accent)
            fallbackBadges.append(badge)
            fallbackButtons.append(button)
            fallbackRoles.append(row)
        }
        fallbackRow = fallbackRoles[0]
        updateFallbackControls()
        return SettingsPageView(title: L("Modello di riserva"), summary: L("Il modello di riserva genera la risposta sul Mac anche quando una richiesta al cloud fallisce."), groups: [
            SettingsGroup(L("Sul Mac"), fallbackRoles),
        ])
    }

    private static func roleIcon(_ role: String) -> String {
        if role == "Arc Light" { return "bolt" }
        return role == "Arc Medium" ? "square.stack.3d.up" : "cpu"
    }

    private func updateFallbackControls() {
        for (i, button) in fallbackButtons.enumerated() {
            let selected = selectedFallback == Self.localModels[i].id
            fallbackBadges[i].isHidden = !selected
            button.isHidden = selected
            button.isEnabled = selectedFallback != nil && !fallbackSaving && !selected && namedFallbackRoles.contains(Self.localModels[i].id)
        }
    }

    @objc private func chooseFallback(_ button: NSButton) {
        guard button.isEnabled, !fallbackSaving else { return }
        saveFallback(Self.localModels[button.tag].id)
    }

    /// Avanzate › Limiti di Arc: a group for the window's Avanzate page.
    func limitsGroup() -> SettingsGroup {
        let rows = ArcHostSettings.limits.filter { !ArcHostSettings.helperKeys.contains($0.key) }.map { SettingsRow("limit." + $0.key, control: limitPopup($0.key)) }
        return SettingsGroup(L("Limiti di Arc"), footnote: L("Valgono dal prossimo lavoro. Più alti: lavori più lunghi e più memoria; i valori fuori dai limiti sicuri non si possono scegliere."), rows)
    }

    private func helperNumber(_ key: String) -> SettingsNumberField {
        let limit = ArcHostSettings.limits.first { $0.key == key }!
        let control = SettingsNumberField(min: limit.range.lowerBound, max: limit.range.upperBound, step: limit.step, unit: "")
        control.target = self
        control.action = #selector(hostChanged(_:))
        helperNumbers[key] = control
        return control
    }

    private func limitPopup(_ key: String) -> NSPopUpButton {
        let limit = ArcHostSettings.limits.first { $0.key == key }!
        let values = Array(stride(from: limit.range.lowerBound, through: limit.range.upperBound, by: limit.step))
            + (limit.range.contains(limit.standard) && (limit.standard - limit.range.lowerBound) % limit.step != 0 ? [limit.standard] : [])
        let popup = SettingsControl.popup([], self, #selector(hostChanged(_:)))
        for value in values.sorted() {
            popup.addItem(withTitle: value == limit.standard ? L("\(value) (predefinito)") : "\(value)")
            popup.lastItem?.representedObject = value
        }
        limitPopups[key] = popup
        return popup
    }

    func voicePage() -> NSView {
        wire(dictationShortcut, #selector(recordDictation(_:)))
        for control in [voiceLanguage, voiceMax, readAloud, voiceName] as [NSControl] { wire(control, #selector(voiceChanged(_:))) }
        wire(voiceListen, #selector(listenPressed(_:)))
        voiceListen.identifier = NSUserInterfaceItemIdentifier("voiceListen")
        voiceListen.setAccessibilityLabel(L("Ascolta la voce scelta"))
        voiceSpinner.style = .spinning
        voiceSpinner.controlSize = .small
        voiceSpinner.isDisplayedWhenStopped = false
        let voiceControl = NSStackView(views: [voiceSpinner, voiceName, voiceListen])
        voiceControl.spacing = 6
        voiceRow = SettingsRow("voiceName", control: voiceControl)
        return SettingsPageView(title: L("Voce"), summary: SettingsSection.voice.summary, groups: [
            SettingsGroup(L("Dettatura"), footnote: L("Il riconoscimento della voce gira sul Mac: l’audio non esce."), [
                SettingsRow("dictationShortcut", control: dictationShortcut), SettingsRow("voiceLanguage", control: voiceLanguage),
                SettingsRow("voiceMax", control: voiceMax),
            ]),
            SettingsGroup(L("Lettura ad alta voce"), footnote: L("Kokoro legge sul Mac. Valgono anche per la chat aperta."), [SettingsRow("readAloud", control: readAloud), voiceRow]),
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
        terminalLevel.selectItem(at: ArcHostSettings.terminalLevels.firstIndex { $0.id == host.terminalLevel } ?? 0)
        helperEffort.selectItem(at: ArcHostSettings.helperEfforts.firstIndex { $0.id == host.helperEffort } ?? 0)
        for (model, popup) in jobThinking {
            let level = host.jobThinking[model] ?? "auto"
            popup.selectItem(at: ArcHostSettings.jobLevels.firstIndex { $0.id == level } ?? popup.itemArray.firstIndex { $0.representedObject as? String == level } ?? 0)
        }
        showAllowed(host.allowCommands)
        for (key, control) in helperNumbers { control.intValue = Int32(host.number(key)) }
        for (key, popup) in limitPopups {
            popup.selectItem(at: max(0, popup.itemArray.firstIndex { $0.representedObject as? Int == host.number(key) } ?? 0))
        }
        autoArchive.selectItem(at: SessionSettings.choices.firstIndex(of: SessionSettings.archiveDays(defaults)) ?? 0)
        let folder = defaults.string(forKey: SessionSettings.projectsFolderKey)
        projectsFolderRow?.say(folder.map { L("Si apre in \(($0 as NSString).abbreviatingWithTildeInPath).") } ?? "")
        let work = defaults.string(forKey: WorkspaceSettings.folderKey)
        workFolderRow?.say(work.map { L("Il terminale si apre in \(($0 as NSString).abbreviatingWithTildeInPath).") } ?? "")
        repoExcludes.stringValue = (defaults.stringArray(forKey: WorkspaceSettings.excludesKey) ?? WorkspaceSettings.standardExcludes).joined(separator: ", ")
        terminalEnv.string = defaults.string(forKey: WorkspaceSettings.envKey) ?? ""
        VoiceSettings.register(defaults)
        voiceLanguage.selectItem(at: VoiceSettings.languages.firstIndex { $0.id == defaults.string(forKey: VoiceSettings.languageKey) } ?? 0)
        voiceMax.selectItem(at: VoiceSettings.durations.firstIndex(of: defaults.integer(forKey: VoiceSettings.maxSecondsKey)) ?? 0)
        readAloud.state = defaults.bool(forKey: VoiceSettings.readAloudKey) ? .on : .off
        voiceName.selectItem(at: VoiceSettings.voices.firstIndex { $0.id == VoiceSettings.voice(defaults) } ?? 0)
        dictationShortcut.title = recording == "dictation" ? L("Premi la combinazione…") : AppShortcuts.current("dictation", defaults)?.title ?? L("Nessuna")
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
        value.terminalLevel = ArcHostSettings.terminalLevels[max(0, terminalLevel.indexOfSelectedItem)].id
        value.helperEffort = ArcHostSettings.helperEfforts[max(0, helperEffort.indexOfSelectedItem)].id
        for (key, control) in helperNumbers { value.numbers[key] = Int(control.intValue) }
        for (model, popup) in jobThinking where popup.isEnabled {
            let index = max(0, popup.indexOfSelectedItem)
            let level = index < ArcHostSettings.jobLevels.count ? ArcHostSettings.jobLevels[index].id : (popup.selectedItem?.representedObject as? String ?? "auto")
            if level == "auto" { value.jobThinking.removeValue(forKey: model) } else { value.jobThinking[model] = level }
        }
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
        guard let onTestNotification else { return testRow.say(L("La prova parte quando la finestra di Earendel è aperta."), problem: true) }
        testRow.say(L("Controllo il permesso di macOS…"))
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
            row?.say(L("Impostazione non salvata: controlla i permessi di Application Support/Earendel."), problem: true)
            return
        }
        if let model = ArcHostSettings.jobModels.first(where: { jobThinking[$0.id] === sender as? NSView }) {
            row?.say(model.slot)
        } else {
            row?.say("")
        }
    }

    /// Terminale di Arc. «Aperto» is chosen knowingly: the control goes back to the saved level
    /// until the person confirms the one warning; the other levels are saved at once.
    @objc func terminalLevelChanged(_ sender: Any?) {
        let saved = ArcHostSettings(url: hostURL).terminalLevel
        let chosen = ArcHostSettings.terminalLevels[max(0, terminalLevel.indexOfSelectedItem)].id
        let row = hostRows["terminalLevel"]
        let save = { [weak self] in
            guard let self else { return }
            self.hostChanged(self.terminalLevel)
            // A fenced level turned on from open: its package copy downloads now, and the line says so.
            if ArcHostSettings(url: self.hostURL).terminalLevel == chosen && chosen != saved {
                row?.say(saved == "open" ? ArcHostSettings.packagesLine : L("Vale dal prossimo lavoro."))
            }
        }
        guard chosen == "open", saved != "open" else { return save() }
        terminalLevel.selectItem(at: ArcHostSettings.terminalLevels.firstIndex { $0.id == saved } ?? 0)
        SettingsConfirm.ask(window, title: L("Aprire il terminale di Arc?"),
                            text: L("Nei lavori Arc potrà usare la rete e leggere, cambiare o cancellare tutto quello che può il tuo account su questo Mac, non solo la cartella del progetto. «Rivedi o annulla» copre solo la cartella del progetto."),
                            action: L("Apri il terminale")) { [weak self] in
            guard let self else { return }
            self.terminalLevel.selectItem(at: ArcHostSettings.terminalLevels.firstIndex { $0.id == "open" } ?? 0)
            save()
        }
    }

    private func saveFallback(_ model: String) {
        fallbackRevision += 1
        fallbackSaving = true
        updateFallbackControls()
        request("POST", "/earendel/cloud/config", ["fallback_model": model]) { [weak self] code, _ in
            guard let self else { return }
            self.fallbackSaving = false
            if code != 200 {
                self.fallbackRow.say(L("Il motore non ha risposto: la riserva resta quella di prima."), problem: true)
                self.updateFallbackControls()
            } else {
                self.selectedFallback = model
                self.updateFallbackControls()
            }
        }
    }

    /// The cloud configuration owns the fallback selection. The engine names the models it resolved.
    func loadFallback() {
        let revision = fallbackRevision
        request("GET", "/earendel/reasoning", nil) { [weak self] _, value in
            guard let self else { return }
            let models = value?["models"] as? [String: [String: Any]] ?? [:]
            self.namedFallbackRoles = Set(models.keys)
            for (i, row) in self.fallbackRoles.enumerated() {
                let role = Self.localModels[i]
                row.titleLabel.stringValue = (models[role.id]?["title"] as? String) ?? role.title
                row.say(models[role.id] == nil ? L("Non disponibile") : role.title)
                self.fallbackButtons[i].setAccessibilityLabel(L("Usa come riserva") + " · " + row.titleLabel.stringValue)
            }
            self.updateFallbackControls()
        }
        request("GET", "/earendel/cloud", nil) { [weak self] code, value in
            guard let self, revision == self.fallbackRevision, !self.fallbackSaving else { return }
            let config = value?["config"] as? [String: Any] ?? value ?? [:]
            let i = Self.localModels.firstIndex { $0.id == config["fallback_model"] as? String }
            self.selectedFallback = code == 200 ? i.map { Self.localModels[$0].id } : nil
            self.updateFallbackControls()
        }
    }

    @objc func sessionsChanged(_ sender: Any?) {
        defaults.set(SessionSettings.choices[max(0, autoArchive.indexOfSelectedItem)], forKey: SessionSettings.archiveDaysKey)
    }

    @objc func projectsFolderPressed(_ sender: Any?) {
        pickFolder(L("Usa questa cartella")) { [weak self] url in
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
            let restore = SettingsControl.button(L("Ripristina"))
            restore.identifier = NSUserInterfaceItemIdentifier("restore-" + id)
            restore.target = self
            restore.action = #selector(restorePressed(_:))
            let title = oneLine(chat["title"] as? String ?? "")
            return SettingsRow(title: title.isEmpty ? L("Sessione senza titolo") : title, detail: "", control: restore)
        }
        var rows: [NSView] = archivedRows
        if chats == nil { rows = [settingsState(L("La chat non è ancora pronta: l’elenco arriva appena risponde."))] }
        else if rows.isEmpty { rows = [settingsState(L("Nessuna chat archiviata."))] }
        let group = SettingsGroup(L("Archiviate"), rows)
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
        pickFolder(L("Usa questa cartella")) { [weak self] url in
            guard let self, let url else { return }
            self.defaults.set(url.path, forKey: WorkspaceSettings.folderKey)
            self.load()
        }
    }

    @objc func addRootPressed(_ sender: Any?) {
        pickFolder(L("Cerca qui")) { [weak self] url in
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
            let button = SettingsControl.button(L("Importa…"))
            button.identifier = NSUserInterfaceItemIdentifier("repo-" + url.path)
            button.target = self
            button.action = #selector(importRepositoryPressed(_:))
            return SettingsRow(title: url.lastPathComponent, detail: (url.path as NSString).abbreviatingWithTildeInPath, control: button)
        }
        var rows: [NSView] = [repoRootsRow!, SettingsRow("repoExcludes", control: repoExcludes)]
        let listed = SettingsRow("repoList", control: nil)
        listed.say(roots.isEmpty ? L("Aggiungi una cartella per cercarli.") : found.isEmpty ? L("Nessun repository git in queste cartelle.") : (found.count == 1 ? L("1 trovato.") : L("\(found.count) trovati.")))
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
        terminalEnvRow.say(parsed.problems.isEmpty ? (parsed.env.isEmpty ? "" : (parsed.env.count == 1 ? L("1 variabile per i prossimi terminali.") : L("\(parsed.env.count) variabili per i prossimi terminali.")))
                           : L("Non usate: ") + parsed.problems.joined(separator: " "), problem: !parsed.problems.isEmpty)
    }

    @objc func voiceChanged(_ sender: Any?) {
        defaults.set(VoiceSettings.languages[max(0, voiceLanguage.indexOfSelectedItem)].id, forKey: VoiceSettings.languageKey)
        defaults.set(VoiceSettings.durations[max(0, voiceMax.indexOfSelectedItem)], forKey: VoiceSettings.maxSecondsKey)
        defaults.set(readAloud.state == .on, forKey: VoiceSettings.readAloudKey)
        // Reading aloud turned on is choosing the voice: its models download now.
        if readAloud.state == .on { ArcHostSettings.chooseVoice(true, url: hostURL) }
        let voice = VoiceSettings.voices[max(0, voiceName.indexOfSelectedItem)].id
        // Only the voice menu picks a voice: another control leaves the language's default in place.
        let fromMenu = (sender as AnyObject?) === voiceName
        let picked = fromMenu && voice != VoiceSettings.voice(defaults)
        if fromMenu { defaults.set(voice, forKey: VoiceSettings.voiceKey) }
        if fromMenu, let picked = onVoicePicked { picked() } else { onVoiceChanged?() }
        // Another voice chosen: hear it at once.
        if picked { voicePreview.play(voice: voice) }
    }

    @objc func listenPressed(_ sender: Any?) {
        voicePreview.toggle(voice: VoiceSettings.voice(defaults))
    }

    private func showPreview(_ state: VoicePreview.State) {
        switch state {
        case .loading: voiceSpinner.startAnimation(nil)
        default: voiceSpinner.stopAnimation(nil)
        }
        voiceListen.title = state == .loading || state == .playing ? L("Ferma") : L("Ascolta")
        if case .failed(let message) = state { voiceRow?.say(message, problem: true) } else { voiceRow?.say("") }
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
            let button = SettingsButton(title: recording == shortcut.id ? L("Premi la combinazione…") : AppShortcuts.current(shortcut.id, defaults)?.title ?? L("Nessuna"),
                                  target: self, action: #selector(recordPressed(_:)))
            button.identifier = NSUserInterfaceItemIdentifier("shortcut-" + shortcut.id)
            let clear = NSButton(image: NSImage(systemSymbolName: "xmark.circle", accessibilityDescription: L("Togli")) ?? NSImage(), target: self, action: #selector(clearPressed(_:)))
            clear.isBordered = false
            clear.identifier = NSUserInterfaceItemIdentifier("clear-" + shortcut.id)
            clear.toolTip = L("Nessuna scorciatoia")
            let control = NSStackView(views: [button, clear])
            control.spacing = 4
            let row = SettingsRow(title: shortcut.title, detail: "", control: control)
            row.identifier = NSUserInterfaceItemIdentifier("shortcut." + shortcut.id)
            if doubled.contains(shortcut.id) { row.say(L("Usata due volte: cambiane una."), problem: true) }
            shortcutRows[shortcut.id] = row
            shortcutButtons[shortcut.id] = button
            if let index = groups.firstIndex(where: { $0.0 == shortcut.group }) { groups[index].1.append(row) } else { groups.append((shortcut.group, [row])) }
        }
        if groups.isEmpty { groups = [(L("Nessun risultato"), [settingsState(L("Nessuna scorciatoia con queste parole."))])] }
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
        // The global Quick Entry key is off while a key is recorded here (D-063).
        if recording == nil { QuickEntryHotKeyCenter.shared.pause() }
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
        QuickEntryHotKeyCenter.shared.resume()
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
        SettingsConfirm.ask(window, title: L("Ripristinare tutte le scorciatoie?"), text: L("Ogni comando torna alla combinazione iniziale. Quick Entry resta com’è."),
                            action: L("Ripristina tutte")) { [weak self] in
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
