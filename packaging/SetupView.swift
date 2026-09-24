import Cocoa

/// The first-launch surface. Only measured byte progress gets a percentage.
final class SetupView: NSView {
    static let stages = [("check", "Questo Mac"), ("docker", "Servizi locali"),
                         ("ollama", "Motore AI"), ("models", "Light e Medium"), ("chat", "La tua chat")]
    private let ice = NSColor(calibratedRed: 0.66, green: 0.87, blue: 0.96, alpha: 1)
    private let muted = NSColor(calibratedRed: 0.57, green: 0.64, blue: 0.72, alpha: 1)
    private let heading = NSTextField(wrappingLabelWithString: "Prepariamo Earendel.")
    private let subtitle = NSTextField(wrappingLabelWithString: "Controllo i componenti necessari su questo Mac.")
    private let phaseLabel = NSTextField(labelWithString: "PRIMO AVVIO")
    private let timing = NSTextField(labelWithString: "Avvio in corso…")
    private let hint = NSTextField(wrappingLabelWithString: "Puoi chiudere l’app e riprendere in seguito. I download completati vengono conservati.")
    private let meter = SetupMeter(frame: .zero)
    private let spinner = NSProgressIndicator()
    private let percentLabel = NSTextField(labelWithString: "")
    private let action = NSButton(title: "Riprova", target: nil, action: nil)
    private let report = NSButton(title: "Mostra rapporto", target: nil, action: nil)
    private let disclosure = NSButton(title: "Dettagli tecnici", target: nil, action: nil)
    private let logView = NSTextView()
    private let logScroll = NSScrollView()
    private var steps: [(NSImageView, NSTextField)] = []
    private var stage = "check"
    private var lines: [String] = []
    private var failed = false
    private var failureMessage: String?
    private var reportURL: URL?
    var onRetry: (() -> Void)?

    override init(frame frameRect: NSRect) {
        super.init(frame: frameRect)
        appearance = NSAppearance(named: .darkAqua)
        wantsLayer = true
        layer?.backgroundColor = NSColor(calibratedRed: 0.045, green: 0.068, blue: 0.105, alpha: 1).cgColor
        let wordmark = NSTextField(labelWithString: "earendel")
        wordmark.font = .systemFont(ofSize: 30, weight: .medium)
        wordmark.textColor = .white
        let symbol = NSImageView()
        if let resource = Bundle.main.resourceURL {
            symbol.image = NSImage(contentsOf: resource.appendingPathComponent("SetupSymbol.png"))
        }
        symbol.imageScaling = .scaleProportionallyUpOrDown
        symbol.widthAnchor.constraint(equalToConstant: 48).isActive = true
        symbol.heightAnchor.constraint(equalToConstant: 48).isActive = true
        let brand = NSStackView(views: [symbol, wordmark])
        brand.orientation = .horizontal; brand.spacing = 12
        let intro = NSTextField(labelWithString: "Il tuo spazio AI, su questo Mac.")
        intro.font = .systemFont(ofSize: 14); intro.textColor = muted
        let brandColumn = NSStackView(views: [brand, intro])
        brandColumn.orientation = .vertical; brandColumn.alignment = .leading; brandColumn.spacing = 10
        brandColumn.heightAnchor.constraint(equalToConstant: 76).isActive = true

        let stages = NSStackView()
        stages.orientation = .vertical; stages.alignment = .leading; stages.spacing = 27
        for (_, title) in Self.stages {
            let icon = NSImageView()
            icon.widthAnchor.constraint(equalToConstant: 20).isActive = true
            icon.heightAnchor.constraint(equalToConstant: 20).isActive = true
            let label = NSTextField(labelWithString: title)
            label.font = .systemFont(ofSize: 14, weight: .medium)
            let row = NSStackView(views: [icon, label])
            row.orientation = .horizontal; row.spacing = 12
            stages.addArrangedSubview(row)
            steps.append((icon, label))
        }
        stages.widthAnchor.constraint(equalToConstant: 185).isActive = true
        heading.font = .systemFont(ofSize: 31, weight: .semibold); heading.textColor = .white
        subtitle.font = .systemFont(ofSize: 16); subtitle.textColor = NSColor(calibratedWhite: 0.82, alpha: 1)
        phaseLabel.font = .systemFont(ofSize: 11, weight: .semibold); phaseLabel.textColor = ice
        timing.font = .monospacedDigitSystemFont(ofSize: 12, weight: .regular); timing.textColor = muted
        hint.font = .systemFont(ofSize: 12); hint.textColor = muted
        percentLabel.font = .monospacedDigitSystemFont(ofSize: 14, weight: .medium); percentLabel.textColor = ice
        spinner.style = .spinning; spinner.controlSize = .regular
        spinner.widthAnchor.constraint(equalToConstant: 28).isActive = true
        spinner.heightAnchor.constraint(equalToConstant: 28).isActive = true
        spinner.startAnimation(nil)
        let live = NSStackView(views: [spinner, percentLabel])
        live.orientation = .horizontal; live.spacing = 12
        meter.isHidden = true
        action.target = self; action.action = #selector(retryPressed)
        action.bezelStyle = .rounded; action.contentTintColor = ice; action.isHidden = true
        report.target = self; report.action = #selector(showReport)
        report.bezelStyle = .rounded; report.isHidden = true
        let buttons = NSStackView(views: [action, report]); buttons.orientation = .horizontal; buttons.spacing = 10
        disclosure.target = self; disclosure.action = #selector(toggleDetails)
        disclosure.bezelStyle = .inline; disclosure.contentTintColor = muted
        logView.isEditable = false; logView.isSelectable = true
        logView.font = .monospacedSystemFont(ofSize: 11, weight: .regular)
        logView.backgroundColor = NSColor(calibratedWhite: 0.08, alpha: 1)
        logView.textColor = .lightGray; logView.textContainerInset = NSSize(width: 10, height: 10)
        logScroll.documentView = logView; logScroll.hasVerticalScroller = true; logScroll.isHidden = true
        logScroll.heightAnchor.constraint(equalToConstant: 130).isActive = true
        let detailButton = NSStackView(views: [disclosure]); detailButton.orientation = .horizontal
        let body = NSStackView(views: [phaseLabel, heading, subtitle, live, meter, timing, buttons, hint, detailButton, logScroll])
        body.orientation = .vertical; body.alignment = .leading; body.spacing = 16
        for view in [heading, subtitle, meter, hint, logScroll] {
            view.widthAnchor.constraint(equalTo: body.widthAnchor).isActive = true
        }
        let main = NSView()
        main.translatesAutoresizingMaskIntoConstraints = false
        stages.translatesAutoresizingMaskIntoConstraints = false
        body.translatesAutoresizingMaskIntoConstraints = false
        main.addSubview(stages); main.addSubview(body)
        NSLayoutConstraint.activate([
            stages.leadingAnchor.constraint(equalTo: main.leadingAnchor),
            stages.topAnchor.constraint(equalTo: main.topAnchor),
            stages.heightAnchor.constraint(equalToConstant: 208),
            body.leadingAnchor.constraint(equalTo: stages.trailingAnchor, constant: 46),
            body.trailingAnchor.constraint(equalTo: main.trailingAnchor),
            body.topAnchor.constraint(equalTo: main.topAnchor),
            body.bottomAnchor.constraint(equalTo: main.bottomAnchor),
            main.heightAnchor.constraint(greaterThanOrEqualToConstant: 208)
        ])
        let footer = NSTextField(labelWithString: "Diagnostica locale · nessun invio automatico")
        footer.font = .systemFont(ofSize: 11); footer.textColor = muted
        let layout = NSStackView(views: [brandColumn, main, footer])
        layout.orientation = .vertical; layout.alignment = .leading; layout.spacing = 44
        layout.translatesAutoresizingMaskIntoConstraints = false
        addSubview(layout)
        let preferredWidth = layout.widthAnchor.constraint(equalTo: widthAnchor, constant: -96)
        preferredWidth.priority = .defaultHigh
        NSLayoutConstraint.activate([
            layout.centerXAnchor.constraint(equalTo: centerXAnchor),
            layout.centerYAnchor.constraint(equalTo: centerYAnchor),
            layout.topAnchor.constraint(greaterThanOrEqualTo: topAnchor, constant: 24),
            layout.bottomAnchor.constraint(lessThanOrEqualTo: bottomAnchor, constant: -24),
            layout.widthAnchor.constraint(lessThanOrEqualToConstant: 960), preferredWidth,
            main.widthAnchor.constraint(equalTo: layout.widthAnchor)
        ])
        updateSteps()
    }
    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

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
        failed = false; failureMessage = nil; reportURL = nil; stage = "check"; lines = []
        action.isHidden = true; report.isHidden = true; meter.isHidden = true
        spinner.isHidden = false; spinner.startAnimation(nil); logView.string = ""
        heading.stringValue = "Prepariamo Earendel."
        subtitle.stringValue = "Controllo i componenti necessari su questo Mac."
        hint.stringValue = "Puoi chiudere l’app e riprendere in seguito. I download completati vengono conservati."
        timing.stringValue = "Avvio in corso…"; percentLabel.stringValue = ""
        phaseLabel.textColor = ice; updateSteps()
    }

    func apply(_ event: [String: Any]) {
        if let next = event["stage"] as? String { stage = next }
        if let message = event["message"] as? String { heading.stringValue = message }
        let detail = event["detail"] as? String ?? ""
        subtitle.stringValue = detail.isEmpty ? stageDescription() : detail
        if let percent = event["percent"] as? Double {
            meter.isHidden = false; spinner.isHidden = true; spinner.stopAnimation(nil)
            percentLabel.stringValue = String(format: "%.0f%%", min(100, max(0, percent)))
            meter.setProgress(percent)
        } else {
            meter.isHidden = true; percentLabel.stringValue = ""
            spinner.isHidden = false; spinner.startAnimation(nil)
        }
        if event["phase"] as? String == "error" {
            if failureMessage == nil { failureMessage = event["message"] as? String }
            spinner.stopAnimation(nil); spinner.isHidden = true
        }
        updateSteps()
    }

    func heartbeat(elapsed: Int, quiet: Int) {
        guard !failed else { return }
        let duration = String(format: "%d:%02d", elapsed / 60, elapsed % 60)
        timing.stringValue = "Tempo trascorso  \(duration)"
        if quiet >= 30 {
            timing.stringValue += "  ·  Nessun aggiornamento da \(quiet) s"
            hint.stringValue = "L’operazione è ancora in corso. Se macOS o Docker mostrano una richiesta, completala per proseguire."
        }
    }

    func appendDetail(_ line: String) {
        lines.append(line)
        if lines.count > 150 { lines.removeFirst(lines.count - 150) }
        logView.string = lines.joined(separator: "\n")
        logView.scrollToEndOfDocument(nil)
    }

    func setReport(_ url: URL, uncompressed: Bool = false) {
        reportURL = url; report.isHidden = false
        hint.stringValue = uncompressed
            ? "Il registro diagnostico è salvato. Premi Mostra rapporto per trovarlo e condividerlo."
            : "Rapporto diagnostico salvato automaticamente. Premi Mostra rapporto: puoi inviarci lo ZIP per capire il problema."
    }

    func fail() {
        failed = true
        spinner.stopAnimation(nil); spinner.isHidden = true; meter.isHidden = true
        percentLabel.stringValue = ""
        heading.stringValue = "Preparazione interrotta."
        let label = Self.stages.first(where: { $0.0 == stage })?.1 ?? "Avvio"
        subtitle.stringValue = failureMessage ?? "Non ho completato la fase «\(label)». Puoi riprovare senza perdere i componenti già scaricati."
        action.isHidden = false
        phaseLabel.textColor = .systemOrange
        if reportURL == nil { hint.stringValue = "Il rapporto non è disponibile. Apri i dettagli tecnici per vedere l’errore." }
        updateSteps()
    }

    private func stageDescription() -> String {
        switch stage {
        case "docker": return "Installo o avvio i servizi che custodiscono chat e documenti. macOS può chiederti l’autorizzazione."
        case "ollama": return "Preparo il programma che esegue i modelli sul Mac. Se è già presente, lo riutilizzo."
        case "models": return "I modelli vengono scaricati una volta. Poi li preparo in memoria, in base alle risorse disponibili."
        case "chat": return "Collego la chat ai servizi locali e completo la configurazione."
        case "ready": return "La preparazione è terminata. Apro il tuo spazio."
        default: return "Controllo sistema, spazio disponibile e componenti già installati."
        }
    }

    private func updateSteps() {
        let current = Self.stages.firstIndex(where: { $0.0 == stage }) ?? (stage == "ready" ? 5 : 0)
        phaseLabel.stringValue = failed ? "SERVE UN NUOVO TENTATIVO" : "PREPARAZIONE  ·  \(min(current + 1, 5)) DI 5"
        for (index, pair) in steps.enumerated() {
            let done = index < current
            let active = index == current
            let name = done ? "checkmark.circle.fill" : (active && failed ? "exclamationmark.circle" : (active ? "circle.inset.filled" : "circle"))
            pair.0.image = NSImage(systemSymbolName: name, accessibilityDescription: done ? "Completato" : (active ? (failed ? "Interrotto" : "In corso") : "Da preparare"))
            let color = active && failed ? NSColor.systemOrange : (done || active ? ice : muted)
            pair.0.contentTintColor = color; pair.1.textColor = active ? .white : color
        }
    }

    @objc private func retryPressed() { onRetry?() }
    @objc private func showReport() {
        if let url = reportURL { NSWorkspace.shared.activateFileViewerSelecting([url]) }
    }
    @objc private func toggleDetails() {
        logScroll.isHidden.toggle()
        if !logScroll.isHidden, let window, window.contentView?.bounds.height ?? 0 < 760 {
            window.setContentSize(NSSize(width: window.contentView?.bounds.width ?? 1100, height: 760))
        }
        disclosure.title = logScroll.isHidden ? "Dettagli tecnici" : "Nascondi dettagli"
    }
}

private final class SetupMeter: NSView {
    private let fill = CALayer()
    private var fraction: CGFloat = 0
    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.backgroundColor = NSColor(calibratedRed: 0.13, green: 0.19, blue: 0.25, alpha: 1).cgColor
        layer?.cornerRadius = 3
        fill.backgroundColor = NSColor(calibratedRed: 0.66, green: 0.87, blue: 0.96, alpha: 1).cgColor
        fill.cornerRadius = 3; fill.anchorPoint = .zero
        layer?.addSublayer(fill)
        heightAnchor.constraint(equalToConstant: 6).isActive = true
        setAccessibilityElement(true)
        setAccessibilityRole(.progressIndicator)
        setAccessibilityLabel("Avanzamento download")
    }
    required init?(coder: NSCoder) { fatalError() }
    func setProgress(_ percent: Double) {
        fraction = CGFloat(min(100, max(0, percent)) / 100)
        setAccessibilityValue(percent)
        CATransaction.begin()
        CATransaction.setAnimationDuration(NSWorkspace.shared.accessibilityDisplayShouldReduceMotion ? 0 : 0.25)
        fill.bounds = CGRect(x: 0, y: 0, width: bounds.width * fraction, height: 6)
        CATransaction.commit()
    }
    override func layout() {
        super.layout()
        CATransaction.begin(); CATransaction.setDisableActions(true)
        fill.frame = CGRect(x: 0, y: 0, width: bounds.width * fraction, height: 6)
        CATransaction.commit()
    }
}
