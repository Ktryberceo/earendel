import Cocoa
import UniformTypeIdentifiers

/// La presentazione as a conversation over the chat (Onboarding.swift has the steps and the
/// saving). Arc asks; the controls sit inside its message with Continua, and Salta is always in
/// the bar at the bottom. The answered steps stay above as your replies. Native, so it does not
/// depend on the chat page or on a model: the chat can still be loading behind it.

/// Accent and theme go through Impostazioni › Aspetto (OnboardingAppearance.swift binds them):
/// `preview` applies without saving, `restore` returns to what is saved, `save` keeps the choice.
struct OnboardingLook {
    var accents: [OnboardingAccent]
    var accent: String
    var theme: OnboardingTheme
    var preview: (String, OnboardingTheme) -> Void = { _, _ in }
    var restore: () -> Void = {}
    var save: (String, OnboardingTheme) -> Void = { _, _ in }
}

enum OnboardingPalette {
    static let page = CapabilitiesPalette.page
    static let card = CapabilitiesPalette.card
    static let edge = CapabilitiesPalette.cardEdge
    static let text = CapabilitiesPalette.text
    static let quiet = CapabilitiesPalette.quiet
    static let accent = EarendelPalette.accent
    /// Your replies: the chip wash of the Capacità page.
    static let reply = CapabilitiesPalette.chip
}

final class OnboardingView: NSView, NSTextFieldDelegate {
    // Dependencies; the work window sets the real ones, the check its own.
    var look: OnboardingLook
    let store: OnboardingStore
    let memory: OnboardingMemory
    let voiceShown: Bool
    var greet: (OnboardingAnswers, @escaping (String?) -> Void) -> Void = { answers, done in OnboardingGreeting.ask(answers, done: done) }
    var pickFolder: (String?, @escaping (URL?) -> Void) -> Void = { start, done in
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = false
        panel.canCreateDirectories = true
        panel.prompt = L("Usa questa cartella")
        panel.message = L("La cartella dove tieni i tuoi progetti. Earendel non la modifica.")
        if let start { panel.directoryURL = URL(fileURLWithPath: start, isDirectory: true) }
        panel.begin { done($0 == .OK ? panel.url : nil) }
    }
    /// After Salva: the chat's language (it reloads), the voice in the chat, the end.
    var onLanguage: (String) -> Void = { _ in }
    var onVoice: (Bool) -> Void = { _ in }
    /// After Salva: the person's name, for the chat's account (named from macOS at the first start).
    var onName: (String) -> Void = { _ in }
    /// The window's own layout state changed (a pick, Salta putting it back): lay the window out.
    var onLayout: () -> Void = {}
    /// «Collega le tue app»: the host's connectors (nil: no answer), the Mac's app and tool names
    /// (only after a yes), and the Connettori page for one service. The host's list itself looks
    /// for installed desktop apps, so it is asked only after the answer; `true` keeps the desktop
    /// apps (only after a yes).
    var loadConnectors: (Bool, @escaping ([ConnectorRow]?) -> Void) -> Void = { $1(nil) }
    var scanMac: () -> MacInventory = { MacInventory.read() }
    var openConnector: (String) -> Void = { _ in }
    var onClose: () -> Void = {}

    private(set) var flow: OnboardingFlow
    private let startLanguage: String
    /// The answers the presentation began with: Salva writes voice and layout only when changed.
    private let startAnswers: OnboardingAnswers
    private(set) var finished = false
    private(set) var greeting = ""
    private(set) var memoryFailures: [String] = []
    /// What was found on the Mac: names only, held while the presentation is open, never saved.
    private(set) var inventory: MacInventory?
    private(set) var connectors: [ConnectorRow]?
    private var connectorsAsked = false
    /// The layout before the first pick, for Salta.
    private var layoutBefore: [String: Any?]?

    // The conversation
    let scroll = NSScrollView()
    private let column = NSStackView()
    let header = SettingsText.label("", font: .systemFont(ofSize: 12, weight: .medium), color: OnboardingPalette.quiet)
    // The app's own controls only (SettingsControls.swift), no macOS button, choice or field.
    let skip = SettingsButton(title: L("Salta"), target: nil, action: nil)
    let back = SettingsButton(title: L("Indietro"), target: nil, action: nil)
    let primary = SettingsButton(title: L("Continua"), target: nil, action: nil)

    // The current step's controls
    let nameField = OnboardingView.field(L("Il tuo nome"))
    let callField = OnboardingView.field(L("Come vuoi che ti chiami (facoltativo)"))
    /// Under the name fields while the name is empty: Continua waits for it, and says so.
    let nameHint = SettingsText.label(L("Scrivi il tuo nome per continuare."), font: .systemFont(ofSize: 12), color: OnboardingPalette.quiet)
    private(set) var dots: [OnboardingDot] = []
    let accentName = SettingsText.label("", font: .systemFont(ofSize: 12), color: OnboardingPalette.quiet)
    let themeChoice = SettingsControl.pills(OnboardingTheme.allCases.map(\.title))
    let languageChoice = SettingsControl.pills(["Italiano", L("Inglese")])
    let aboutField = OnboardingView.field(L("Per esempio: sviluppo app per il Mac e voglio un aiuto con i test."), lines: 3)
    let folderLabel = SettingsText.label("", font: .systemFont(ofSize: 13), color: OnboardingPalette.text, wraps: true)
    let chooseFolder = SettingsControl.button(L("Scegli…"))
    let voiceChoice = SettingsControl.pills([L("Sì"), L("No")])
    let layoutPicker = LayoutPresetPicker(selected: nil, wraps: true)
    let allowScan = SettingsControl.button(L("Sì, dai un’occhiata"), role: .primary)
    let denyScan = SettingsControl.button(L("No, mostrami tutto"))
    let appsGrid = OnboardingAppsView()
    let scanNote = SettingsText.label("", font: .systemFont(ofSize: 12), color: OnboardingPalette.quiet, wraps: true)
    private(set) var editButtons: [OnboardingStep: NSButton] = [:]

    init(look: OnboardingLook, store: OnboardingStore, memory: OnboardingMemory, voice: Bool) {
        self.look = look
        self.store = store
        self.memory = memory
        voiceShown = voice
        var answers = store.current(accent: look.accent, theme: look.theme)
        if !look.accents.contains(where: { $0.id == answers.accent }) { answers.accent = look.accents.first?.id ?? "" }
        startLanguage = answers.language
        startAnswers = answers
        flow = OnboardingFlow(voice: voice, answers: answers)
        super.init(frame: .zero)
        build()
        render()
    }

    required init?(coder: NSCoder) { nil }

    override var isFlipped: Bool { true }
    override func setFrameSize(_ newSize: NSSize) {
        super.setFrameSize(newSize)
        needsLayout = true
    }
    override func updateLayer() { layer?.backgroundColor = OnboardingPalette.page.cgColor }
    override var wantsUpdateLayer: Bool { true }

    // MARK: - Over the chat

    /// final25 live: a click went through to the chat's suggestions and Arc wrote a file. While the
    /// presentation is up the chat is hidden (a hidden view takes no click) and the presentation holds
    /// the keyboard; the work window also drops any event `swallows` names.
    func cover(_ chat: NSView, in root: NSView) {
        translatesAutoresizingMaskIntoConstraints = false
        root.addSubview(self, positioned: .above, relativeTo: nil)
        NSLayoutConstraint.activate([
            topAnchor.constraint(equalTo: chat.topAnchor), bottomAnchor.constraint(equalTo: chat.bottomAnchor),
            leadingAnchor.constraint(equalTo: chat.leadingAnchor), trailingAnchor.constraint(equalTo: chat.trailingAnchor),
        ])
        chat.isHidden = true
        root.layoutSubtreeIfNeeded()
        render()
        if flow.step == .name { focus(nameField) } else { window?.makeFirstResponder(self) }
    }

    func uncover(_ chat: NSView) {
        chat.isHidden = false
        removeFromSuperview()
    }

    /// An event meant for the chat while the presentation is up: a key while the chat holds the
    /// keyboard, a click or scroll that would not land on the presentation but inside the chat.
    func swallows(_ event: NSEvent, chat: NSView) -> Bool {
        guard superview != nil, let window = event.window ?? self.window else { return false }
        switch event.type {
        case .keyDown, .keyUp, .flagsChanged:
            guard let responder = window.firstResponder as? NSView, responder === chat || responder.isDescendant(of: chat) else { return false }
            window.makeFirstResponder(flow.step == .name && !finished ? nameField : self)
            return true
        case .leftMouseDown, .leftMouseUp, .leftMouseDragged, .rightMouseDown, .rightMouseUp, .otherMouseDown, .otherMouseUp, .scrollWheel:
            guard let content = window.contentView else { return false }
            let point = content.convert(event.locationInWindow, from: nil)
            let onChat = chat.convert(chat.bounds, to: content).contains(point)
            guard let hit = content.hitTest(point) else { return onChat }
            if hit === self || hit.isDescendant(of: self) { return false }
            if hit === chat || hit.isDescendant(of: chat) { return true }
            // Only what lies under the chat (its containers) is held back: a page over the presentation
            // (Connettori, opened from a tile) takes its clicks (final26: its back button took none).
            return onChat && chat.isDescendant(of: hit)
        default:
            return false
        }
    }

    override var acceptsFirstResponder: Bool { true }
    // Nothing on the presentation's own surface passes a click on.
    override func mouseDown(with event: NSEvent) {}
    override func rightMouseDown(with event: NSEvent) {}
    override func otherMouseDown(with event: NSEvent) {}

    // MARK: - Actions

    @objc func continuePressed(_ sender: Any?) {
        if finished { return close() }
        readFields()
        if flow.atSummary { return saveAll() }
        guard flow.canContinue else {
            nameHint.isHidden = false
            window?.makeFirstResponder(nameField)
            NSSound.beep()
            return
        }
        flow.next()
        render()
    }

    @objc func backPressed(_ sender: Any?) {
        readFields()
        let before = flow.answers
        flow.back()
        // Indietro from a Modifica puts the earlier answer back: the colour, theme and window too.
        let after = flow.answers
        if after.accent != before.accent || after.theme != before.theme { look.preview(after.accent, after.theme) }
        if after.layout != before.layout {
            after.layout.save(store.defaults)
            onLayout()
        }
        render()
    }

    /// Salta: nothing is saved. The colour and theme tried here go back to the saved ones; only the
    /// fact that the presentation was offered is kept, so it does not come back by itself.
    /// A layout shows at once, like the colour: the window's own state, put back by Salta.
    func pickLayout(_ preset: LayoutPreset) {
        if layoutBefore == nil { layoutBefore = LayoutPreset.snapshot(store.defaults) }
        flow.answers.layout = preset
        preset.save(store.defaults)
        onLayout()
    }

    @objc func skipPressed(_ sender: Any?) {
        guard !finished else { return close() }
        look.restore()
        if let layoutBefore {
            LayoutPreset.restore(layoutBefore, store.defaults)
            onLayout()
        }
        store.markSeen()
        close()
    }

    @objc func editPressed(_ sender: NSButton) {
        guard let step = editButtons.first(where: { $0.value === sender })?.key else { return }
        flow.edit(step)
        render()
    }

    @objc func dotPressed(_ sender: OnboardingDot) {
        flow.answers.accent = sender.accent.id
        look.preview(flow.answers.accent, flow.answers.theme)
        refreshDots()
    }

    @objc func themeChanged(_ sender: Any?) {
        flow.answers.theme = OnboardingTheme.allCases[max(0, themeChoice.selectedSegment)]
        look.preview(flow.answers.accent, flow.answers.theme)
    }

    @objc func languageChanged(_ sender: Any?) {
        flow.answers.language = languageChoice.selectedSegment == 1 ? "en-US" : "it-IT"
    }

    @objc func voiceChanged(_ sender: Any?) {
        flow.answers.voice = voiceChoice.selectedSegment == 0
    }

    /// Only after this yes the Mac is looked at: app names and three tools, nothing else.
    @objc func allowScanPressed(_ sender: Any?) {
        flow.answers.scanAllowed = true
        let found = scanMac()
        inventory = found
        let count = found.apps.count + found.tools.count
        let tools = found.tools.count == 1 ? L("1 strumento") : L("\(found.tools.count) strumenti")
        scanNote.stringValue = count == 0 ? L("Non ho trovato app da collegare.") : L("Ho guardato \(found.apps.count) app e \(tools); i nomi restano qui.")
        connectorsAsked = false
        render()
    }

    @objc func denyScanPressed(_ sender: Any?) {
        flow.answers.scanAllowed = false
        inventory = nil
        scanNote.stringValue = L("Non guardo niente. Ecco tutti i servizi che posso collegare.")
        connectorsAsked = false
        render()
    }

    /// The host's connectors again, after the Connettori page closes.
    func reloadConnectors() {
        guard let allowed = flow.answers.scanAllowed else { return }
        connectorsAsked = true
        loadConnectors(allowed) { [weak self] rows in
            guard let self else { return }
            self.connectors = rows
            self.flow.answers.connected = (rows ?? []).filter { $0.state == "connected" }.map(\.title)
            self.showApps()
        }
    }

    private func showApps() {
        let rows = connectors ?? []
        let suggested = inventory.map { ConnectorSuggestions.suggested(rows.map { (id: $0.id, title: $0.title) }, $0) } ?? []
        appsGrid.show(connectors, suggested: suggested)
    }

    @objc func chooseFolderPressed(_ sender: Any?) {
        pickFolder(flow.answers.folder ?? FileManager.default.homeDirectoryForCurrentUser.path) { [weak self] url in
            guard let self, let url, url.isFileURL else { return }
            self.flow.answers.folder = url.path
            self.folderLabel.stringValue = displayPath(url.path)
        }
    }

    func controlTextDidChange(_ obj: Notification) {
        readFields()
        primary.isEnabled = flow.canContinue
        nameHint.isHidden = flow.canContinue
    }

    private func readFields() {
        switch flow.step {
        case .name:
            flow.answers.name = nameField.stringValue
            flow.answers.callName = callField.stringValue
        case .about: flow.answers.about = aboutField.stringValue
        default: break
        }
    }

    /// Salva: accent and theme through Aspetto, the rest in the settings, then the memory; the
    /// language and the voice reach the chat; Arc says its line.
    private func saveAll() {
        let answers = flow.answers
        look.save(answers.accent, answers.theme)
        store.save(answers, voiceShown: voiceShown, from: startAnswers)
        onLayout()
        NotificationCenter.default.post(name: AvatarPrefs.changed, object: nil)
        finished = true
        greeting = OnboardingGreeting.fixed(answers)
        render()
        memory.write(answers) { [weak self] failures in
            guard let self else { return }
            self.memoryFailures = failures
            self.render()
        }
        if answers.language != startLanguage { onLanguage(answers.language) }
        if voiceShown, let voice = answers.voice { onVoice(voice) }
        if !answers.trimmedName.isEmpty { onName(answers.trimmedName) }
        greet(answers) { [weak self] line in
            guard let self, let line else { return }
            self.greeting = line
            self.render()
        }
    }

    private func close() {
        onClose()
    }

    // MARK: - Drawing

    private static func field(_ placeholder: String, lines: Int = 1) -> NSTextField {
        let field = SettingsField(string: "")
        field.placeholderString = placeholder
        field.font = .systemFont(ofSize: 14)
        field.translatesAutoresizingMaskIntoConstraints = false
        if lines > 1 {
            field.constraints.filter { $0.firstAttribute == .height }.forEach { $0.isActive = false }
            field.usesSingleLineMode = false
            field.cell?.wraps = true
            field.cell?.isScrollable = false
            field.maximumNumberOfLines = lines
            field.heightAnchor.constraint(equalToConstant: CGFloat(lines) * 20 + 8).isActive = true
        }
        return field
    }

    private func build() {
        wantsLayer = true
        setAccessibilityElement(true)
        setAccessibilityRole(.group)
        setAccessibilityLabel(L("Presentazione di Arc"))
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.translatesAutoresizingMaskIntoConstraints = false
        let document = FlippedView()
        document.translatesAutoresizingMaskIntoConstraints = false
        column.orientation = .vertical
        column.alignment = .leading
        column.spacing = 18
        column.edgeInsets = NSEdgeInsets(top: 40, left: 0, bottom: 32, right: 0)
        column.translatesAutoresizingMaskIntoConstraints = false
        document.addSubview(column)
        scroll.documentView = document

        skip.target = self; skip.action = #selector(skipPressed(_:))
        skip.setAccessibilityHelp(L("Chiude la presentazione senza salvare niente"))
        back.target = self; back.action = #selector(backPressed(_:))
        SettingsControl.style(primary, role: .primary)
        primary.target = self; primary.action = #selector(continuePressed(_:))
        primary.keyEquivalent = "\r"
        let bar = NSStackView(views: [header, NSView(), skip, back, primary])
        bar.spacing = 10
        bar.translatesAutoresizingMaskIntoConstraints = false
        let rule = NSBox()
        rule.boxType = .separator
        rule.translatesAutoresizingMaskIntoConstraints = false
        [scroll, rule, bar].forEach(addSubview)

        nameField.delegate = self
        callField.delegate = self
        aboutField.delegate = self
        dots = look.accents.map { accent in
            let dot = OnboardingDot(accent)
            dot.target = self
            dot.action = #selector(dotPressed(_:))
            return dot
        }
        themeChoice.target = self; themeChoice.action = #selector(themeChanged(_:))
        languageChoice.target = self; languageChoice.action = #selector(languageChanged(_:))
        voiceChoice.target = self; voiceChoice.action = #selector(voiceChanged(_:))
        chooseFolder.target = self; chooseFolder.action = #selector(chooseFolderPressed(_:))
        layoutPicker.onChange = { [weak self] preset in self?.pickLayout(preset) }
        allowScan.target = self; allowScan.action = #selector(allowScanPressed(_:))
        denyScan.target = self; denyScan.action = #selector(denyScanPressed(_:))
        appsGrid.onOpen = { [weak self] id in self?.openConnector(id) }

        let width: CGFloat = 640
        NSLayoutConstraint.activate([
            scroll.topAnchor.constraint(equalTo: topAnchor),
            scroll.leadingAnchor.constraint(equalTo: leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: trailingAnchor),
            scroll.bottomAnchor.constraint(equalTo: rule.topAnchor),
            rule.leadingAnchor.constraint(equalTo: leadingAnchor),
            rule.trailingAnchor.constraint(equalTo: trailingAnchor),
            rule.bottomAnchor.constraint(equalTo: bar.topAnchor, constant: -12),
            bar.centerXAnchor.constraint(equalTo: centerXAnchor),
            bar.widthAnchor.constraint(lessThanOrEqualToConstant: width),
            bar.widthAnchor.constraint(lessThanOrEqualTo: widthAnchor, constant: -48),
            wide(bar.widthAnchor.constraint(equalToConstant: width)),
            bar.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -14),
            document.widthAnchor.constraint(equalTo: scroll.contentView.widthAnchor),
            column.topAnchor.constraint(equalTo: document.topAnchor),
            column.bottomAnchor.constraint(equalTo: document.bottomAnchor),
            column.centerXAnchor.constraint(equalTo: document.centerXAnchor),
            column.widthAnchor.constraint(lessThanOrEqualToConstant: width),
            column.widthAnchor.constraint(lessThanOrEqualTo: document.widthAnchor, constant: -48),
            wide(column.widthAnchor.constraint(equalToConstant: width)),
        ])
    }

    /// As wide as asked when there is room: a narrow chat (Sviluppo's panel open) narrows it.
    private func wide(_ constraint: NSLayoutConstraint) -> NSLayoutConstraint {
        constraint.priority = .defaultHigh
        return constraint
    }

    /// Draws the conversation for the current state.
    func render() {
        // final26: a redraw while typing lost the keys so far (the field left the window mid-edit) and
        // then selected the rest, so the next key replaced it. Keep what was typed, the caret at the end.
        let editing = [nameField, callField, aboutField].first { $0.currentEditor() != nil }
        if let editing {
            editing.validateEditing()
            readFields()
        }
        column.arrangedSubviews.forEach { $0.removeFromSuperview() }
        editButtons = [:]
        let accents = look.accents
        for step in flow.answered {
            add(arcMessage(step.question, controls: nil, quiet: true))
            add(reply(flow.answers.text(step, accents: accents)))
        }
        if finished {
            add(arcMessage(OnboardingStep.summary.question, controls: summaryControls(editable: false), quiet: true))
            var line = greeting
            if !memoryFailures.isEmpty { line += L("\n\nNon sono riuscito a salvare tutto in memoria: la trovi in Impostazioni › Memoria e copia.") }
            add(arcMessage(line, controls: nil, quiet: false))
            header.stringValue = L("Presentazione completata")
            primary.title = L("Inizia")
            primary.isEnabled = true
            skip.isHidden = true
            back.isHidden = true
        } else {
            let step = flow.step
            add(arcMessage(step.question, controls: controls(step), quiet: false, fills: step == .apps || step == .layout))
            let (at, of) = flow.progress
            header.stringValue = step == .summary ? L("Riepilogo") : L("Presentazione · \(at) di \(of)")
            primary.title = step == .summary ? L("Salva") : L("Continua")
            primary.isEnabled = flow.canContinue
            skip.isHidden = false
            back.isHidden = flow.answered.isEmpty && !flow.editing
        }
        guard bounds.width > 0 else { return }
        layoutSubtreeIfNeeded()
        if let document = scroll.documentView {
            document.scroll(NSPoint(x: 0, y: max(0, document.bounds.height - scroll.contentView.bounds.height)))
        }
        let focus = editing.flatMap { $0.window != nil ? $0 : nil }
            ?? (finished ? nil : flow.step == .name ? nameField : flow.step == .about ? aboutField : nil)
        if let focus { self.focus(focus) }
    }

    /// The keyboard to a field, the caret after its text (not the text selected, which a key would replace).
    private func focus(_ field: NSTextField) {
        guard window?.makeFirstResponder(field) == true, let editor = field.currentEditor() else { return }
        editor.selectedRange = NSRange(location: (field.stringValue as NSString).length, length: 0)
    }

    private func add(_ view: NSView) {
        column.addArrangedSubview(view)
        view.widthAnchor.constraint(equalTo: column.widthAnchor).isActive = true
    }

    private func controls(_ step: OnboardingStep) -> NSView? {
        let answers = flow.answers
        switch step {
        case .name:
            nameField.stringValue = answers.name
            callField.stringValue = answers.callName
            nameHint.isHidden = !answers.trimmedName.isEmpty
            return stack([labelled(L("Nome"), nameField), labelled(L("Arc ti chiama"), callField), nameHint], vertical: true)
        case .accent:
            refreshDots()
            let row = NSStackView(views: dots)
            row.spacing = 12
            return stack([row, accentName], vertical: true)
        case .layout:
            layoutPicker.select(answers.layout)
            return layoutPicker
        case .apps:
            // Sì and No stay, the given answer marked, so it can be changed after Indietro or Modifica.
            for (button, chosen) in [(allowScan, answers.scanAllowed == true), (denyScan, answers.scanAllowed == false)] {
                button.bezelColor = nil
                SettingsControl.style(button, role: chosen ? .primary : .normal)
            }
            let answer = stack([allowScan, denyScan], vertical: false)
            guard answers.scanAllowed != nil else { return stack([answer], vertical: true) }
            if !connectorsAsked { reloadConnectors() } else { showApps() }
            let all = stack([answer, scanNote, appsGrid], vertical: true)
            appsGrid.widthAnchor.constraint(equalTo: all.widthAnchor).isActive = true
            return all
        case .theme:
            themeChoice.selectedSegment = OnboardingTheme.allCases.firstIndex(of: answers.theme) ?? 0
            return themeChoice
        case .language:
            languageChoice.selectedSegment = answers.language == "en-US" ? 1 : 0
            return languageChoice
        case .about:
            aboutField.stringValue = answers.about
            return aboutField
        case .folder:
            folderLabel.stringValue = answers.folder.map(displayPath) ?? L("Nessuna cartella scelta")
            return stack([folderLabel, chooseFolder], vertical: false)
        case .voice:
            voiceChoice.selectedSegment = answers.voice.map { $0 ? 0 : 1 } ?? -1
            return voiceChoice
        case .summary:
            return summaryControls(editable: true)
        }
    }

    private func summaryControls(editable: Bool) -> NSView {
        let rows: [NSView] = flow.steps.filter { $0 != .summary }.map { step in
            let label = SettingsText.label(step.label, font: .systemFont(ofSize: 12, weight: .medium), color: OnboardingPalette.quiet)
            label.widthAnchor.constraint(equalToConstant: 150).isActive = true
            let value = SettingsText.label(flow.answers.text(step, accents: look.accents), font: .systemFont(ofSize: 13), color: OnboardingPalette.text, wraps: true)
            value.setContentHuggingPriority(.defaultLow, for: .horizontal)
            var views: [NSView] = [label, value]
            if editable {
                let edit = SettingsButton(title: L("Modifica"), target: self, action: #selector(editPressed(_:)))
                edit.role = .link
                edit.setAccessibilityLabel(L("Modifica \(step.label)"))
                editButtons[step] = edit
                views.append(edit)
            }
            let row = NSStackView(views: views)
            row.alignment = .firstBaseline
            row.spacing = 12
            return row
        }
        let list = stack(rows, vertical: true)
        list.spacing = 10
        return list
    }

    private func refreshDots() {
        for dot in dots { dot.selected = dot.accent.id == flow.answers.accent }
        accentName.stringValue = look.accents.first { $0.id == flow.answers.accent }?.title ?? ""
    }

    private func labelled(_ title: String, _ field: NSView) -> NSView {
        let label = SettingsText.label(title, font: .systemFont(ofSize: 12, weight: .medium), color: OnboardingPalette.quiet)
        label.widthAnchor.constraint(equalToConstant: 96).isActive = true
        // VoiceOver (and the checks) reach a field by the label written beside it.
        field.setAccessibilityLabel(title)
        let row = NSStackView(views: [label, field])
        row.spacing = 12
        // Wide where there is room, never wider than a narrow chat allows (final26, G-130).
        field.widthAnchor.constraint(greaterThanOrEqualToConstant: 140).isActive = true
        let wish = field.widthAnchor.constraint(equalToConstant: 420)
        wish.priority = .defaultLow
        wish.isActive = true
        return row
    }

    private func stack(_ views: [NSView], vertical: Bool) -> NSStackView {
        let stack = NSStackView(views: views)
        stack.orientation = vertical ? .vertical : .horizontal
        stack.alignment = vertical ? .leading : .centerY
        stack.spacing = vertical ? 8 : 12
        return stack
    }

    /// Arc's message: its avatar, the words, and the step's controls inside the same card.
    /// `fills`: the controls take the card's whole width (rows of tiles that wrap to it).
    private func arcMessage(_ text: String, controls: NSView?, quiet: Bool, fills: Bool = false) -> NSView {
        let avatar = AvatarView(.arc, side: 28)
        let words = SettingsText.label(text, font: .systemFont(ofSize: quiet ? 13 : 15), color: quiet ? OnboardingPalette.quiet : OnboardingPalette.text, wraps: true)
        let inside = NSStackView(views: [words] + (controls.map { [$0] } ?? []))
        inside.orientation = .vertical
        inside.alignment = .leading
        inside.spacing = 14
        // The step's controls stay inside the card: they wrap or narrow, never push the chat wider.
        controls?.widthAnchor.constraint(lessThanOrEqualTo: inside.widthAnchor).isActive = true
        if fills { controls?.widthAnchor.constraint(equalTo: inside.widthAnchor).isActive = true }
        let card = OnboardingCard(inside, filled: !quiet)
        let row = NSStackView(views: [avatar, card])
        row.alignment = .top
        row.spacing = 12
        return row
    }

    /// Your answer, on the right.
    private func reply(_ text: String) -> NSView {
        let words = SettingsText.label(text, font: .systemFont(ofSize: 13), color: OnboardingPalette.text, wraps: true)
        words.preferredMaxLayoutWidth = 432
        words.setContentHuggingPriority(.required, for: .horizontal)
        let bubble = OnboardingCard(words, filled: true, reply: true)
        let spacer = NSView()
        spacer.setContentHuggingPriority(.init(1), for: .horizontal)
        let row = NSStackView(views: [spacer, bubble])
        row.distribution = .fill
        bubble.widthAnchor.constraint(lessThanOrEqualToConstant: 460).isActive = true
        return row
    }
}

private final class FlippedView: NSView {
    override var isFlipped: Bool { true }
}

/// The rounded surface of a message.
final class OnboardingCard: NSView {
    private let filled: Bool
    private let isReply: Bool

    init(_ content: NSView, filled: Bool, reply: Bool = false) {
        self.filled = filled
        isReply = reply
        super.init(frame: .zero)
        wantsLayer = true
        layer?.cornerRadius = 14
        translatesAutoresizingMaskIntoConstraints = false
        content.translatesAutoresizingMaskIntoConstraints = false
        addSubview(content)
        let inset: CGFloat = filled ? 16 : 4
        NSLayoutConstraint.activate([
            content.topAnchor.constraint(equalTo: topAnchor, constant: reply ? 10 : inset),
            content.bottomAnchor.constraint(equalTo: bottomAnchor, constant: reply ? -10 : -inset),
            content.leadingAnchor.constraint(equalTo: leadingAnchor, constant: reply ? 14 : inset),
            content.trailingAnchor.constraint(equalTo: trailingAnchor, constant: reply ? -14 : -inset),
        ])
    }

    required init?(coder: NSCoder) { nil }

    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() {
        guard filled else { layer?.backgroundColor = nil; layer?.borderWidth = 0; return }
        layer?.backgroundColor = (isReply ? OnboardingPalette.reply : OnboardingPalette.card).cgColor
        layer?.borderWidth = isReply ? 0 : 1
        layer?.borderColor = OnboardingPalette.edge.cgColor
    }
}

/// One colour dot: the accent in the current appearance, a ring when chosen. Its name is spoken.
final class OnboardingDot: NSControl {
    let accent: OnboardingAccent
    var selected = false {
        didSet { needsDisplay = true; setAccessibilityValue(selected ? L("scelto") : "") }
    }

    init(_ accent: OnboardingAccent) {
        self.accent = accent
        super.init(frame: NSRect(x: 0, y: 0, width: 32, height: 32))
        translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([widthAnchor.constraint(equalToConstant: 32), heightAnchor.constraint(equalToConstant: 32)])
        toolTip = accent.title
        setAccessibilityElement(true)
        setAccessibilityRole(.radioButton)
        setAccessibilityLabel(accent.title)
        focusRingType = .exterior
    }

    required init?(coder: NSCoder) { nil }

    override var acceptsFirstResponder: Bool { true }
    override func mouseDown(with event: NSEvent) { press() }
    override func keyDown(with event: NSEvent) {
        if event.charactersIgnoringModifiers == " " { press() } else { super.keyDown(with: event) }
    }
    override func accessibilityPerformPress() -> Bool { press(); return true }
    override func drawFocusRingMask() { NSBezierPath(ovalIn: bounds.insetBy(dx: 1, dy: 1)).fill() }
    override var focusRingMaskBounds: NSRect { bounds }

    func press() {
        if let action { NSApp.sendAction(action, to: target, from: self) }
    }

    override func draw(_ dirtyRect: NSRect) {
        let dark = effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
        EarendelPalette.rgb(dark ? accent.dark : accent.light).setFill()
        NSBezierPath(ovalIn: bounds.insetBy(dx: 6, dy: 6)).fill()
        if selected {
            OnboardingPalette.text.setStroke()
            let ring = NSBezierPath(ovalIn: bounds.insetBy(dx: 2, dy: 2))
            ring.lineWidth = 2
            ring.stroke()
        }
    }
}
