import Cocoa

/// The first-start screen, design EAR-131-UX01 approved on 2026-10-16 (docs/design/setup-screen.md):
/// Earendel identity, five steps, the download with bytes, speed and time remaining, errors with
/// Riprova, and at the bottom the background switch beside the motion controls. The state lives in
/// SetupModel.swift; the sky (SetupBackdrop) is decorative and never reads or changes it.
final class SetupView: NSView {
    static let ice = NSColor(srgbRed: 0xb1 / 255.0, green: 0xe0 / 255.0, blue: 0xec / 255.0, alpha: 1)
    static let muted = NSColor(srgbRed: 0xba / 255.0, green: 0xc6 / 255.0, blue: 0xd2 / 255.0, alpha: 1)
    static let soft = NSColor(srgbRed: 0xb4 / 255.0, green: 0xc5 / 255.0, blue: 0xd5 / 255.0, alpha: 1)

    private var state = SetupState()
    private let defaults: UserDefaults
    let backdrop: SetupBackdrop
    private var rows: [SetupStepRow] = []
    private let artName = NSTextField(labelWithString: "")
    private let artMood = NSTextField(labelWithString: "")
    private let renderer = NSTextField(labelWithString: "")
    let eyebrow = NSTextField(labelWithString: "")
    let headline = NSTextField(wrappingLabelWithString: "")
    let amount = NSTextField(wrappingLabelWithString: "")
    let percentLabel = NSTextField(labelWithString: "")
    let paceLabel = NSTextField(labelWithString: "")
    let meter = SetupMeter()
    private let progressArea = NSStackView()
    private let time = NSTextField(labelWithString: "")
    let hint = NSTextField(wrappingLabelWithString: "")
    let retry = NSButton(title: L("Riprova"), target: nil, action: nil)
    private let report = NSButton(title: L("Mostra rapporto"), target: nil, action: nil)
    private let disclosure = NSButton(title: L("Dettagli tecnici"), target: nil, action: nil)
    private let logView = NSTextView()
    private let logScroll = NSScrollView()
    let skyChoice = SkyPicker(skies: SetupSky.allCases)
    let pause = SetupQuietButton(symbol: "pause.fill", title: L("Pausa sfondo"), iconOnly: true, toggle: false)
    let reduce = SetupQuietButton(symbol: "figure.walk.motion", title: L("Movimento ridotto"), iconOnly: false, toggle: true)
    let motionStatus = NSTextField(labelWithString: "")
    private(set) var dragArea: TitlebarDragArea!
    // The column's blocks, top to bottom; the layout check reads their frames.
    let symbol = NSImageView()
    let wordmark = NSTextField(labelWithString: "earendel")
    private(set) var tagline: NSTextField!
    private(set) var stepsList: NSStackView!
    private(set) var download: NSStackView!
    private(set) var bottomBar: NSStackView!
    var stepRows: [NSView] { rows }
    /// The column scrolls inside the area below the title bar when the window is too short for
    /// it, so its blocks never overlap at any window size or text size.
    let scroll = NSScrollView()
    private let page = SetupPage()
    private var topPadding: NSLayoutConstraint!
    private var lines: [String] = []
    private var reportURL: URL?
    private var failed = false
    /// Seconds without a byte while a download is shown (the heartbeat's quiet time), 0 when moving.
    private var stalled = 0
    var onRetry: (() -> Void)?
    /// Whether the bar, the percentage and the speed are hidden (no download being measured).
    var progressHidden: Bool { progressArea.isHidden }

    init(frame frameRect: NSRect = .zero, rendering: Bool = true, defaults: UserDefaults = .standard) {
        self.defaults = defaults
        backdrop = SetupBackdrop(sky: SetupSky.load(defaults), rendering: rendering)
        super.init(frame: frameRect)
        appearance = NSAppearance(named: .darkAqua)
        backdrop.translatesAutoresizingMaskIntoConstraints = false
        addSubview(backdrop)

        artName.font = .systemFont(ofSize: 11, weight: .regular); artName.textColor = NSColor(white: 0.83, alpha: 1)
        artMood.font = .systemFont(ofSize: 11); artMood.textColor = NSColor(srgbRed: 0xa7 / 255.0, green: 0xb9 / 255.0, blue: 0xca / 255.0, alpha: 1)
        for label in [artName, artMood] { label.alignment = .right }
        let art = stack([artName, artMood], spacing: 3, alignment: .trailing)
        renderer.font = .systemFont(ofSize: 10); renderer.textColor = Self.soft

        if let resource = Bundle.main.resourceURL {
            symbol.image = NSImage(contentsOf: resource.appendingPathComponent("SetupSymbol.png"))
        }
        symbol.imageScaling = .scaleProportionallyUpOrDown
        fix(symbol, width: 44, height: 44)
        wordmark.attributedStringValue = NSAttributedString(string: "earendel", attributes: [
            .font: NSFont.systemFont(ofSize: 32, weight: .medium), .kern: -1.3, .foregroundColor: NSColor(white: 0.96, alpha: 1)])
        tagline = label(L("Il tuo spazio AI, su questo Mac."), size: 14,
                            color: NSColor(srgbRed: 0xb7 / 255.0, green: 0xc8 / 255.0, blue: 0xd7 / 255.0, alpha: 1))
        let brand = stack([symbol, wordmark], spacing: 13, horizontal: true)
        let identity = stack([brand, tagline], spacing: 14)

        let steps = NSStackView()
        stepsList = steps
        steps.orientation = .vertical; steps.alignment = .leading; steps.spacing = 29
        steps.distribution = .fill
        for step in state.steps {
            let row = SetupStepRow(title: step.title)
            rows.append(row); steps.addArrangedSubview(row)
        }
        steps.setAccessibilityElement(true)
        steps.setAccessibilityRole(.list)
        steps.setAccessibilityLabel(L("Fasi di preparazione"))
        fix(steps, width: 190)

        eyebrow.font = .systemFont(ofSize: 12, weight: .semibold); eyebrow.textColor = Self.ice
        headline.font = .systemFont(ofSize: 33, weight: .semibold)
        headline.setAccessibilityRole(.staticText)
        amount.font = .monospacedDigitSystemFont(ofSize: 17, weight: .regular)
        amount.textColor = NSColor(srgbRed: 0xd7 / 255.0, green: 0xe0 / 255.0, blue: 0xe8 / 255.0, alpha: 1)
        percentLabel.font = .monospacedDigitSystemFont(ofSize: 14, weight: .regular); percentLabel.textColor = Self.ice
        paceLabel.font = .monospacedDigitSystemFont(ofSize: 12, weight: .regular)
        paceLabel.textColor = NSColor(srgbRed: 0xba / 255.0, green: 0xc8 / 255.0, blue: 0xd8 / 255.0, alpha: 1)
        paceLabel.alignment = .right
        let meterTop = NSStackView(views: [percentLabel, NSView(), paceLabel])
        meterTop.orientation = .horizontal
        progressArea.orientation = .vertical; progressArea.alignment = .leading; progressArea.spacing = 12
        progressArea.addArrangedSubview(meterTop); progressArea.addArrangedSubview(meter)
        meterTop.widthAnchor.constraint(equalTo: progressArea.widthAnchor).isActive = true
        meter.widthAnchor.constraint(equalTo: progressArea.widthAnchor).isActive = true
        time.font = .monospacedDigitSystemFont(ofSize: 13, weight: .regular); time.textColor = Self.muted
        hint.font = .systemFont(ofSize: 13); hint.textColor = Self.muted
        quiet(retry); retry.target = self; retry.action = #selector(retryPressed); retry.keyEquivalent = "\r"; retry.bezelColor = EarendelPalette.ice
        quiet(report); report.target = self; report.action = #selector(showReport)
        let buttons = stack([retry, report], spacing: 10, horizontal: true)
        for button in [retry, report] { button.setContentHuggingPriority(.defaultHigh, for: .horizontal) }
        disclosure.target = self; disclosure.action = #selector(toggleDetails)
        // The snapshot's summary: plain text in #c0d2e1 (AA on the sky), not a greyed inline bezel.
        disclosure.isBordered = false; disclosure.font = .systemFont(ofSize: 13)
        showDisclosure(L("Dettagli tecnici"))
        logView.isEditable = false; logView.isSelectable = true
        logView.font = .monospacedSystemFont(ofSize: 11, weight: .regular)
        logView.backgroundColor = NSColor(srgbRed: 4 / 255.0, green: 10 / 255.0, blue: 20 / 255.0, alpha: 0.8)
        logView.textColor = NSColor(srgbRed: 0xc0 / 255.0, green: 0xd2 / 255.0, blue: 0xe1 / 255.0, alpha: 1)
        logView.textContainerInset = NSSize(width: 12, height: 12)
        logScroll.documentView = logView; logScroll.hasVerticalScroller = true; logScroll.isHidden = true
        logScroll.drawsBackground = false
        logScroll.heightAnchor.constraint(equalToConstant: 140).isActive = true

        download = stack([eyebrow, headline, amount, progressArea, time, hint, buttons, disclosure, logScroll], spacing: 0)
        download.setCustomSpacing(22, after: eyebrow)
        download.setCustomSpacing(20, after: headline)
        download.setCustomSpacing(25, after: amount)
        download.setCustomSpacing(17, after: progressArea)
        download.setCustomSpacing(34, after: time)
        download.setCustomSpacing(16, after: hint)
        download.setCustomSpacing(12, after: buttons)
        download.setCustomSpacing(8, after: disclosure)
        for view in [headline, amount, progressArea, logScroll] {
            view.widthAnchor.constraint(equalTo: download.widthAnchor).isActive = true
        }
        let main = stack([steps, download], spacing: 45, horizontal: true, alignment: .top)
        // The snapshot's .hint: max-width 520, otherwise the column's width.
        hint.widthAnchor.constraint(lessThanOrEqualToConstant: 520).isActive = true
        let hintWidth = hint.widthAnchor.constraint(equalTo: download.widthAnchor)
        hintWidth.priority = NSLayoutConstraint.Priority(490)  // below the window's own size (500)
        hintWidth.isActive = true
        disclosure.setContentHuggingPriority(.required, for: .horizontal)
        // The snapshot's grid: 190 pt of steps, 45 pt gap, the download takes the rest.
        download.widthAnchor.constraint(equalTo: main.widthAnchor, constant: -(190 + 45)).isActive = true

        // Bottom: Sfondo (cloud Nebulosa · sparkles Polvere stellare) … (pause) (Movimento ridotto),
        // then one caption line: lock Diagnostica locale … motion status.
        let legend = label(L("Sfondo"), size: 11, color: Self.soft)
        skyChoice.target = self; skyChoice.action = #selector(skyChanged)
        skyChoice.setAccessibilityLabel(L("Sfondo"))
        skyChoice.toolTip = L("Sfondo decorativo: non cambia il download")
        pause.target = self; pause.action = #selector(pausePressed)
        reduce.target = self; reduce.action = #selector(reduceChanged)
        reduce.toolTip = L("Ferma il movimento dello sfondo")
        let choice = stack([legend, skyChoice], spacing: 12, horizontal: true)
        let motionControls = stack([pause, reduce], spacing: 8, horizontal: true)
        let controls = NSStackView()
        controls.orientation = .horizontal
        controls.addView(choice, in: .leading)
        controls.addView(motionControls, in: .trailing)
        let lock = NSImageView(image: NSImage(systemSymbolName: "lock.fill", accessibilityDescription: nil) ?? NSImage())
        lock.symbolConfiguration = .init(pointSize: 9, weight: .regular)
        lock.contentTintColor = Self.soft.withAlphaComponent(0.75)
        let privacy = label(L("Diagnostica locale · nessun invio automatico"), size: 10, color: Self.soft.withAlphaComponent(0.85))
        motionStatus.font = .systemFont(ofSize: 11)
        motionStatus.textColor = Self.soft.withAlphaComponent(0.6)
        motionStatus.alignment = .right
        motionStatus.setAccessibilityRole(.staticText)
        let captions = NSStackView()
        captions.orientation = .horizontal
        captions.addView(stack([lock, privacy], spacing: 6, horizontal: true), in: .leading)
        captions.addView(motionStatus, in: .trailing)
        for row in [choice, motionControls, controls, captions] { row.setHuggingPriority(.defaultHigh, for: .horizontal) }
        controls.setHuggingPriority(.defaultLow, for: .horizontal)
        captions.setHuggingPriority(.defaultLow, for: .horizontal)
        let bottom = stack([controls, captions], spacing: 16)
        bottomBar = bottom
        captions.widthAnchor.constraint(equalTo: bottom.widthAnchor).isActive = true
        controls.widthAnchor.constraint(equalTo: bottom.widthAnchor).isActive = true

        let content = stack([identity, main, bottom], spacing: 0)
        content.setCustomSpacing(60, after: identity)
        content.setCustomSpacing(52, after: main)
        main.widthAnchor.constraint(equalTo: content.widthAnchor).isActive = true
        bottom.widthAnchor.constraint(equalTo: content.widthAnchor).isActive = true
        // Each block is exactly as tall as its content: the steps never spread out or slide under
        // the brand, and a short window scrolls instead of squeezing the column.
        for view in [identity, main, download!, bottom, content] {
            view.setHuggingPriority(.defaultLow, for: .horizontal)
        }
        content.translatesAutoresizingMaskIntoConstraints = false
        page.translatesAutoresizingMaskIntoConstraints = false
        page.addSubview(content)
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.scrollerStyle = .overlay
        scroll.contentView.drawsBackground = false
        scroll.documentView = page
        scroll.translatesAutoresizingMaskIntoConstraints = false
        addSubview(scroll)
        // The captions scroll with the column, so the column never slides under them.
        for view in [art, renderer] {
            view.translatesAutoresizingMaskIntoConstraints = false
            page.addSubview(view)
        }
        // The snapshot's .content: max-width 1140, side padding 48, top padding clamp(58px, 9.5vh, 120px), bottom 35.
        let width = content.widthAnchor.constraint(equalTo: page.widthAnchor, constant: -96)
        width.priority = NSLayoutConstraint.Priority(490)  // never resizes the window (its size holds at 500)
        topPadding = content.topAnchor.constraint(equalTo: page.topAnchor, constant: 58)
        let clip = scroll.contentView
        // As tall as the window, taller only when the column needs it (then it scrolls).
        let fitsWindow = page.heightAnchor.constraint(equalTo: clip.heightAnchor)
        fitsWindow.priority = .defaultLow
        NSLayoutConstraint.activate([
            backdrop.leadingAnchor.constraint(equalTo: leadingAnchor), backdrop.trailingAnchor.constraint(equalTo: trailingAnchor),
            backdrop.topAnchor.constraint(equalTo: topAnchor), backdrop.bottomAnchor.constraint(equalTo: bottomAnchor),
            scroll.topAnchor.constraint(equalTo: safeAreaLayoutGuide.topAnchor), scroll.bottomAnchor.constraint(equalTo: bottomAnchor),
            scroll.leadingAnchor.constraint(equalTo: leadingAnchor), scroll.trailingAnchor.constraint(equalTo: trailingAnchor),
            page.leadingAnchor.constraint(equalTo: clip.leadingAnchor), page.trailingAnchor.constraint(equalTo: clip.trailingAnchor),
            page.topAnchor.constraint(equalTo: clip.topAnchor),
            page.heightAnchor.constraint(greaterThanOrEqualTo: clip.heightAnchor),
            fitsWindow,
            art.trailingAnchor.constraint(equalTo: page.trailingAnchor, constant: -35), art.topAnchor.constraint(equalTo: page.topAnchor, constant: 30),
            renderer.trailingAnchor.constraint(equalTo: page.trailingAnchor, constant: -28), renderer.bottomAnchor.constraint(equalTo: page.bottomAnchor, constant: -12),
            content.centerXAnchor.constraint(equalTo: page.centerXAnchor), width,
            content.widthAnchor.constraint(lessThanOrEqualToConstant: 1140),
            content.widthAnchor.constraint(lessThanOrEqualTo: page.widthAnchor, constant: -96),
            topPadding,
            content.bottomAnchor.constraint(lessThanOrEqualTo: page.bottomAnchor, constant: -35),
            renderer.topAnchor.constraint(greaterThanOrEqualTo: content.bottomAnchor, constant: 8),
        ])
        // The sky runs under the transparent title bar; text starts below it (WindowChrome).
        dragArea = WindowChrome.addDragArea(to: self)

        backdrop.onMotionChange = { [weak self] _ in self?.renderMotion() }
        skyChoice.selectedSegment = SetupSky.allCases.firstIndex(of: backdrop.sky) ?? 0
        renderSky()
        renderMotion()
        reset()
    }
    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    override func layout() {
        // clamp(58px, 9.5vh, 120px), the snapshot's top padding.
        let padding = min(120, max(58, (bounds.height * 0.095).rounded()))
        if topPadding.constant != padding { topPadding.constant = padding }
        super.layout()
    }

    // MARK: Setup events (the same calls the window made on the earlier screen)

    func receive(_ line: String) {
        let parts = line.split(separator: " ", maxSplits: 1).map(String.init)
        guard parts.count == 2, let data = parts[1].data(using: .utf8),
              let event = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else {
            appendDetail(line); return
        }
        switch parts[0] {
        case "EARENDEL_SETUP", "EARENDEL_MODEL": apply(event)
        case "EARENDEL_HEARTBEAT": heartbeat(elapsed: event["elapsed_s"] as? Int ?? 0, quiet: event["quiet_s"] as? Int ?? 0)
        case "EARENDEL_DETAIL": appendDetail(event["text"] as? String ?? "")
        case "EARENDEL_DIAGNOSTIC":
            if let path = event["path"] as? String {
                setReport(URL(fileURLWithPath: path), uncompressed: event["uncompressed"] as? Bool ?? false)
                fail()
            }
        default: break
        }
    }

    func reset() {
        state = SetupState(); failed = false; reportURL = nil; lines = []; stalled = 0
        logView.string = ""; report.isHidden = true
        time.stringValue = L("Avvio in corso…")
        hint.stringValue = Self.resumeHint
        render()
    }

    /// The engine keeps partial files and resumes them with Range, so a quit loses nothing.
    static var resumeHint: String { L("Puoi chiudere l’app: alla prossima apertura il download riprende da dove era arrivato.") }

    func apply(_ event: [String: Any]) {
        state.apply(event, now: Date().timeIntervalSince1970)
        if state.error != nil { failed = true }
        if stalled > 0, reportURL == nil, !failed { hint.stringValue = Self.resumeHint }
        stalled = 0
        render()
    }

    func heartbeat(elapsed: Int, quiet: Int) {
        guard !failed else { return }
        time.stringValue = L("Tempo trascorso ") + String(format: "%d:%02d", elapsed / 60, elapsed % 60)
        if quiet >= 30 {
            time.stringValue += L(" · nessun aggiornamento da \(quiet) s")
            // A download without bytes is the network, not a macOS request.
            hint.stringValue = state.download != nil
                ? L("Il download non avanza da \(quiet) s. Controlla la connessione a internet: appena torna riprende da qui.")
                : L("Sto ancora lavorando. Se macOS mostra una richiesta, completala per proseguire.")
        }
        if state.download != nil, quiet >= 15 {
            stalled = quiet
            paceLabel.stringValue = L("Fermo da \(quiet) s")
        }
    }

    func appendDetail(_ line: String) {
        // The script's own notes are Italian; in English the known ones show translated, the rest as they came.
        lines.append(setupText(line))
        if lines.count > 150 { lines.removeFirst(lines.count - 150) }
        logView.string = lines.joined(separator: "\n")
        logView.scrollToEndOfDocument(nil)
    }

    func setReport(_ url: URL, uncompressed: Bool = false) {
        reportURL = url; report.isHidden = false
        hint.stringValue = uncompressed
            ? L("Il registro diagnostico è salvato. Mostra rapporto lo apre nel Finder.")
            : L("Ho salvato un rapporto diagnostico. Mostra rapporto lo apre nel Finder: puoi inviarcelo se vuoi.")
    }

    func fail() {
        failed = true
        if !state.steps.contains(where: { $0.state == .failed }) { state.fail() }
        if reportURL == nil { hint.stringValue = L("Puoi riprovare senza perdere i componenti già scaricati.") }
        render()
    }

    private func render() {
        eyebrow.stringValue = failed ? L("SERVE UN NUOVO TENTATIVO")
            : state.ready ? L("PRONTO") : L("PREPARAZIONE · \(min((state.current ?? 0) + 1, state.steps.count)) DI \(state.steps.count)")
        eyebrow.textColor = failed ? NSColor(srgbRed: 0xf1 / 255.0, green: 0xd2 / 255.0, blue: 0xbf / 255.0, alpha: 1) : Self.ice
        headline.attributedStringValue = NSAttributedString(string: state.heading, attributes: [
            .font: NSFont.systemFont(ofSize: 33, weight: .semibold), .kern: -1.1,
            .foregroundColor: failed ? NSColor(srgbRed: 0xf1 / 255.0, green: 0xd2 / 255.0, blue: 0xbf / 255.0, alpha: 1) : NSColor(white: 0.96, alpha: 1)])
        for (index, (row, step)) in zip(rows, state.steps).enumerated() {
            row.show(step, position: index + 1, of: state.steps.count)
        }
        if failed {
            amount.stringValue = state.error ?? ""
        } else if let download = state.download {
            amount.stringValue = download.amountText
        } else {
            amount.stringValue = state.detail
        }
        amount.isHidden = amount.stringValue.isEmpty
        if let download = state.download, !failed {
            progressArea.isHidden = false
            percentLabel.stringValue = download.percentText
            paceLabel.stringValue = !download.paceText.isEmpty ? download.paceText
                : download.resumedFrom.map { L("Riprendo da \(megabytes($0)) MB già scaricati…") } ?? L("Misuro la velocità…")
            meter.update(percent: download.percent, name: download.name)
        } else {
            progressArea.isHidden = true
            meter.update(percent: nil, name: "")
        }
        retry.isHidden = !failed
    }

    // MARK: Background controls: they change only the sky and its motion

    private func renderSky() {
        artName.attributedStringValue = NSAttributedString(string: backdrop.sky.caption, attributes: [
            .font: NSFont.systemFont(ofSize: 11), .kern: 1.2, .foregroundColor: artName.textColor ?? .white])
        artMood.stringValue = backdrop.sky.mood
    }

    private func renderMotion() {
        let motion = backdrop.motion
        pause.title = motion.pauseTitle
        pause.image = NSImage(systemSymbolName: motion.paused ? "play.fill" : "pause.fill", accessibilityDescription: nil)
        pause.isEnabled = motion.pauseEnabled
        skyChoice.animatesSelection = !motion.reduced
        reduce.state = motion.reduced ? .on : .off
        reduce.isEnabled = !motion.systemReduced
        motionStatus.stringValue = motion.status
        // The fallback is already said by the motion status; the corner note speaks only when the sky renders.
        renderer.stringValue = motion.renderer ? L("Rendering locale · nessun asset remoto") : ""
        renderer.isHidden = !motion.renderer
    }

    @objc private func skyChanged() {
        let sky = SetupSky.allCases[max(0, skyChoice.selectedSegment)]
        backdrop.choose(sky)
        sky.save(defaults)
        renderSky()
    }
    @objc private func pausePressed() { backdrop.setPaused(!backdrop.motion.paused) }
    @objc private func reduceChanged() { backdrop.setManualReduced(reduce.state == .on) }
    @objc private func retryPressed() { onRetry?() }
    @objc private func showReport() {
        if let url = reportURL { NSWorkspace.shared.activateFileViewerSelecting([url]) }
    }
    static let disclosureInk = NSColor(srgbRed: 0xc0 / 255.0, green: 0xd2 / 255.0, blue: 0xe1 / 255.0, alpha: 1)
    private func showDisclosure(_ text: String) {
        disclosure.attributedTitle = NSAttributedString(string: text, attributes: [
            .font: NSFont.systemFont(ofSize: 13), .foregroundColor: Self.disclosureInk,
            .underlineStyle: NSUnderlineStyle.single.rawValue])
        disclosure.setAccessibilityLabel(text)
    }
    @objc private func toggleDetails() {
        logScroll.isHidden.toggle()
        showDisclosure(logScroll.isHidden ? L("Dettagli tecnici") : L("Nascondi dettagli"))
    }

    // MARK: Small helpers

    private func label(_ text: String, size: CGFloat, color: NSColor) -> NSTextField {
        let field = NSTextField(labelWithString: text)
        field.font = .systemFont(ofSize: size); field.textColor = color
        return field
    }
    private func stack(_ views: [NSView], spacing: CGFloat, horizontal: Bool = false,
                       alignment: NSLayoutConstraint.Attribute? = nil) -> NSStackView {
        let stack = NSStackView(views: views)
        stack.orientation = horizontal ? .horizontal : .vertical
        stack.alignment = alignment ?? (horizontal ? .centerY : .leading)
        stack.spacing = spacing
        // Exact spacing: the default gravity areas only set a minimum, so a column could spread out.
        if !horizontal { stack.distribution = .fill }
        return stack
    }
    private func fix(_ view: NSView, width: CGFloat, height: CGFloat? = nil) {
        view.widthAnchor.constraint(equalToConstant: width).isActive = true
        if let height { view.heightAnchor.constraint(equalToConstant: height).isActive = true }
    }
    private func quiet(_ button: NSButton) {
        button.bezelStyle = .rounded
        button.font = .systemFont(ofSize: 12)
    }
}

/// The scrolling page: flipped, so a column shorter than the window sits at the top.
private final class SetupPage: NSView {
    override var isFlipped: Bool { true }
}

/// One step: the approved 15 pt mark (filled with a tick when done, a ring when current, hollow
/// when waiting) and its name.
private final class SetupStepRow: NSView {
    private let mark = SetupStepMark()
    private let title = NSTextField(labelWithString: "")

    init(title text: String) {
        super.init(frame: .zero)
        title.stringValue = text
        title.font = .systemFont(ofSize: 15, weight: .medium)
        title.lineBreakMode = .byTruncatingTail
        for view in [mark, title] {
            view.translatesAutoresizingMaskIntoConstraints = false
            addSubview(view)
        }
        NSLayoutConstraint.activate([
            mark.leadingAnchor.constraint(equalTo: leadingAnchor), mark.centerYAnchor.constraint(equalTo: centerYAnchor),
            mark.widthAnchor.constraint(equalToConstant: 15), mark.heightAnchor.constraint(equalToConstant: 15),
            title.leadingAnchor.constraint(equalTo: mark.trailingAnchor, constant: 14),
            title.trailingAnchor.constraint(lessThanOrEqualTo: trailingAnchor),
            title.topAnchor.constraint(equalTo: topAnchor), title.bottomAnchor.constraint(equalTo: bottomAnchor),
        ])
        setAccessibilityElement(true)
        setAccessibilityRole(.staticText)
    }
    required init?(coder: NSCoder) { fatalError() }

    func show(_ step: SetupStep, position: Int, of count: Int) {
        mark.state = step.state
        let word: String
        switch step.state {
        case .waiting: word = L("da fare"); title.textColor = NSColor(srgbRed: 0xb3 / 255.0, green: 0xc4 / 255.0, blue: 0xd3 / 255.0, alpha: 1)
        case .active: word = L("in corso"); title.textColor = .white
        case .done: word = L("fatto"); title.textColor = SetupView.ice
        case .warning: word = L("da controllare"); title.textColor = NSColor(srgbRed: 0xe9 / 255.0, green: 0xbb / 255.0, blue: 0xa3 / 255.0, alpha: 1)
        case .failed: word = L("interrotto"); title.textColor = NSColor(srgbRed: 0xf1 / 255.0, green: 0xd2 / 255.0, blue: 0xbf / 255.0, alpha: 1)
        }
        setAccessibilityLabel(L("Passo \(position) di \(count), \(title.stringValue): \(word)"))
    }
}

private final class SetupStepMark: NSView {
    var state: SetupStepState = .waiting { didSet { needsDisplay = true } }
    override func draw(_ dirtyRect: NSRect) {
        let ring = NSBezierPath(ovalIn: bounds.insetBy(dx: 0.65, dy: 0.65))
        let ink = NSColor(srgbRed: 0x0b / 255.0, green: 0x20 / 255.0, blue: 0x32 / 255.0, alpha: 1)
        switch state {
        case .waiting:
            NSColor(srgbRed: 0x95 / 255.0, green: 0xad / 255.0, blue: 0xbe / 255.0, alpha: 1).setStroke()
            ring.lineWidth = 1.3; ring.stroke()
        case .active:
            SetupView.ice.setFill(); ring.fill()
            NSColor(srgbRed: 0x10 / 255.0, green: 0x1f / 255.0, blue: 0x30 / 255.0, alpha: 1).setStroke()
            let inner = NSBezierPath(ovalIn: bounds.insetBy(dx: 2.8, dy: 2.8)); inner.lineWidth = 3; inner.stroke()
            SetupView.ice.setFill(); NSBezierPath(ovalIn: bounds.insetBy(dx: 4.3, dy: 4.3)).fill()
        case .done, .warning, .failed:
            let fill: NSColor = state == .done ? SetupView.ice
                : state == .warning ? NSColor(srgbRed: 0xe9 / 255.0, green: 0xbb / 255.0, blue: 0xa3 / 255.0, alpha: 1)
                : NSColor(srgbRed: 0xf1 / 255.0, green: 0xd2 / 255.0, blue: 0xbf / 255.0, alpha: 1)
            fill.setFill(); ring.fill()
            let glyph = state == .done ? "✓" : "!"
            let text = NSAttributedString(string: glyph, attributes: [.font: NSFont.systemFont(ofSize: 11, weight: .bold), .foregroundColor: ink])
            let size = text.size()
            text.draw(at: NSPoint(x: bounds.midX - size.width / 2, y: bounds.midY - size.height / 2))
        }
    }
}

/// The approved 5 pt meter. It moves only with measured bytes; without them it is hidden.
final class SetupMeter: NSView {
    private let fill = CALayer()
    private(set) var fraction: CGFloat = 0
    init() {
        super.init(frame: .zero)
        wantsLayer = true
        layer?.backgroundColor = NSColor(srgbRed: 174 / 255.0, green: 206 / 255.0, blue: 227 / 255.0, alpha: 0.25).cgColor
        layer?.cornerRadius = 2.5
        fill.backgroundColor = SetupView.ice.cgColor
        fill.cornerRadius = 2.5
        layer?.addSublayer(fill)
        heightAnchor.constraint(equalToConstant: 5).isActive = true
        setAccessibilityElement(true)
        setAccessibilityRole(.progressIndicator)
        setAccessibilityLabel(L("Download"))
    }
    required init?(coder: NSCoder) { fatalError() }
    func update(percent: Double?, name: String) {
        fraction = CGFloat(min(100, max(0, percent ?? 0)) / 100)
        setAccessibilityLabel(name.isEmpty ? L("Download") : L("Download di \(name)"))
        setAccessibilityValue(percent.map { L("\(Int($0.rounded(.down))) per cento") } ?? "")
        needsLayout = true
    }
    override func layout() {
        super.layout()
        CATransaction.begin(); CATransaction.setDisableActions(true)
        fill.frame = CGRect(x: 0, y: 0, width: bounds.width * fraction, height: bounds.height)
        CATransaction.commit()
    }
}
