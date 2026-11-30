import Cocoa
import WebKit

// Routines: a saved request that Arc runs on a project at set times (host: routines/ in
// earendel-host, `/earendel/routines*`). This file holds the page in the work window, its editor
// and the runner that opens each due run as a new chat the way a person would. Colours are the
// logo's only (Night, Ice, Paper, Palette.swift); RoutinesCheck.swift checks AA contrast.

// MARK: - Data

struct RoutineRun: Equatable {
    var due: Double
    var started: Double
    var manual: Bool
    var late: Bool
    var chatID: String?
    var outcome: String
    var detail: String?

    init?(_ value: Any?) {
        guard let row = value as? [String: Any], let due = row["due"] as? Double ?? (row["due"] as? Int).map(Double.init),
              let outcome = row["outcome"] as? String else { return nil }
        self.due = due
        started = row["started"] as? Double ?? (row["started"] as? Int).map(Double.init) ?? due
        manual = row["manual"] as? Bool ?? false
        late = row["late"] as? Bool ?? false
        chatID = row["session_id"] as? String
        self.outcome = outcome
        detail = row["detail"] as? String
    }
}

/// How a routine repeats: what the editor shows and the host's `schedule` object.
enum RoutineFrequency: Equatable {
    case daily(minute: Int)
    case weekdays(minute: Int)
    case weekly(weekday: Int, minute: Int)
    case hours(Int)

    init?(_ value: Any?) {
        guard let row = value as? [String: Any], let kind = row["kind"] as? String else { return nil }
        let minute: Int? = (row["time"] as? String).flatMap { text in
            let parts = text.split(separator: ":").compactMap { Int($0) }
            return parts.count == 2 ? parts[0] * 60 + parts[1] : nil
        }
        switch kind {
        case "daily": guard let minute else { return nil }; self = .daily(minute: minute)
        case "weekdays": guard let minute else { return nil }; self = .weekdays(minute: minute)
        case "weekly":
            guard let minute, let day = row["weekday"] as? Int, (0..<7).contains(day) else { return nil }
            self = .weekly(weekday: day, minute: minute)
        case "hours": guard let hours = row["hours"] as? Int, (1...168).contains(hours) else { return nil }; self = .hours(hours)
        default: return nil
        }
    }

    var json: [String: Any] {
        func time(_ m: Int) -> String { String(format: "%02d:%02d", m / 60, m % 60) }
        switch self {
        case .daily(let m): return ["kind": "daily", "time": time(m)]
        case .weekdays(let m): return ["kind": "weekdays", "time": time(m)]
        case .weekly(let d, let m): return ["kind": "weekly", "weekday": d, "time": time(m)]
        case .hours(let h): return ["kind": "hours", "hours": h]
        }
    }
}

struct RoutineItem: Equatable {
    var id: String
    var name: String
    var request: String
    var projectID: String
    var frequency: RoutineFrequency
    var scheduleText: String
    var enabled: Bool
    var nextRun: Double?
    var lastRun: RoutineRun?
    var history: [RoutineRun]
    var waiting: Bool
    /// The routine's notepad, sent with each run.
    var notes: String
    /// Monitor mode: the command whose output decides whether the model runs.
    var monitorCommand: String?
    var failuresInRow: Int
    /// Three failures in a row: the card invites to pause.
    var suggestPause: Bool

    init?(_ value: Any?) {
        guard let row = value as? [String: Any], let id = row["id"] as? String, let name = row["name"] as? String,
              let request = row["request"] as? String, let project = row["project_id"] as? String,
              let frequency = RoutineFrequency(row["schedule"]) else { return nil }
        self.id = id
        self.name = name
        self.request = request
        projectID = project
        self.frequency = frequency
        scheduleText = row["schedule_text"] as? String ?? ""
        enabled = row["enabled"] as? Bool ?? true
        nextRun = row["next_run"] as? Double ?? (row["next_run"] as? Int).map(Double.init)
        lastRun = RoutineRun(row["last_run"])
        history = (row["history"] as? [Any] ?? []).compactMap(RoutineRun.init)
        waiting = row["pending"] is [String: Any]
        notes = row["notes"] as? String ?? ""
        monitorCommand = ((row["monitor"] as? [String: Any])?["command"] as? String).flatMap { $0.isEmpty ? nil : $0 }
        failuresInRow = row["failures_in_row"] as? Int ?? 0
        suggestPause = row["suggest_pause"] as? Bool ?? false
    }
}

/// Ready-made routines for work (Hermes study, point 7): each one fills the editor, the person
/// picks the project and may change anything before saving.
struct RoutineTemplate: Equatable {
    let name: String
    let request: String
    let frequency: RoutineFrequency
    let monitor: String?

    static let all: [RoutineTemplate] = [
        RoutineTemplate(name: L("Test di ogni mattina"),
                        request: L("Esegui i test del progetto. Se qualcuno fallisce, trova la causa e correggila, poi dimmi cosa hai cambiato."),
                        frequency: .weekdays(minute: 8 * 60), monitor: nil),
        RoutineTemplate(name: L("Riepilogo delle modifiche del giorno"),
                        request: L("Riassumi in poche righe cosa è cambiato oggi nei file del progetto e cosa resta da fare. Non modificare file."),
                        frequency: .weekdays(minute: 18 * 60), monitor: nil),
        RoutineTemplate(name: L("Avvisa se i test cambiano esito"),
                        request: L("L’esito dei test è cambiato: dimmi quali test sono cambiati e perché, senza modificare file."),
                        frequency: .hours(2), monitor: "python3 -m unittest"),
        RoutineTemplate(name: L("Avvisa se cambiano i file"),
                        request: L("L’elenco dei file del progetto è cambiato: dimmi cosa è stato aggiunto, tolto o modificato, senza modificare file."),
                        frequency: .hours(1), monitor: "ls -lR"),
        RoutineTemplate(name: L("TODO aperti"),
                        request: L("Elenca i TODO e i FIXME nel codice del progetto con file e riga, dal più importante. Non modificare file."),
                        frequency: .weekly(weekday: 0, minute: 9 * 60), monitor: nil),
        RoutineTemplate(name: L("Pulizia del venerdì"),
                        request: L("Cerca codice duplicato o non usato e togli solo quello che è sicuro togliere, con i test che passano prima e dopo. Dimmi cosa hai tolto."),
                        frequency: .weekly(weekday: 4, minute: 16 * 60), monitor: nil),
    ]
}

/// The page's Italian wording, kept apart so RoutinesCheck.swift can check it.
enum RoutineText {
    static let weekdays = [L("lunedì"), L("martedì"), L("mercoledì"), L("giovedì"), L("venerdì"), L("sabato"), L("domenica")]

    static func outcome(_ code: String) -> String {
        switch code {
        case "running": return L("In corso")
        case "verified": return L("Verificato")
        case "reserved": return L("Consegnato con riserve")
        case "delivered": return L("Consegnato")
        case "answered": return L("Risposto in chat")
        case "failed": return L("Non riuscito")
        case "stopped": return L("Arrestato")
        case "not_started": return L("Non partito")
        case "unchanged": return L("Nessun cambiamento")
        default: return L("Sconosciuto")
        }
    }

    static func symbol(_ code: String) -> String {
        switch code {
        case "running": return "clock.arrow.circlepath"
        case "verified": return "checkmark.seal"
        case "reserved", "answered", "delivered": return "checkmark.circle"
        case "stopped": return "stop.circle"
        case "unchanged": return "equal.circle"
        default: return "exclamationmark.triangle"
        }
    }

    static func detail(_ code: String?) -> String? {
        switch code {
        case "app_not_open"?: return L("Earendel non era aperto con l'accesso")
        case "app_could_not_start"?: return L("la chat non si è aperta")
        case "timeout"?: return L("oltre sei ore")
        case "expired"?: return L("la richiesta è scaduta senza una risposta")
        case "baseline"?: return L("prima lettura salvata")
        case let code? where code.hasPrefix("monitor_failed: "):
            let reason = String(code.dropFirst("monitor_failed: ".count))
            return L("il comando di controllo non ha risposto (\(reason))")
        case nil: return nil
        default: return nil
        }
    }

    /// "oggi alle 09:00", "domani alle 09:00", "venerdì 6 novembre alle 18:00".
    static func when(_ time: Double, now: Date = Date(), calendar: Calendar = .current) -> String {
        let date = Date(timeIntervalSince1970: time)
        let clock = String(format: "%02d:%02d", calendar.component(.hour, from: date), calendar.component(.minute, from: date))
        if calendar.isDate(date, inSameDayAs: now) { return L("oggi alle \(clock)") }
        if let tomorrow = calendar.date(byAdding: .day, value: 1, to: now), calendar.isDate(date, inSameDayAs: tomorrow) {
            return L("domani alle \(clock)")
        }
        if let yesterday = calendar.date(byAdding: .day, value: -1, to: now), calendar.isDate(date, inSameDayAs: yesterday) {
            return L("ieri alle \(clock)")
        }
        let months = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre", "novembre", "dicembre"]
        let weekday = (calendar.component(.weekday, from: date) + 5) % 7  // Calendar: Sunday = 1
        let day = calendar.component(.day, from: date)
        let month = months[calendar.component(.month, from: date) - 1]
        let year = calendar.component(.year, from: date) == calendar.component(.year, from: now) ? "" : " \(calendar.component(.year, from: date))"
        return L("\(weekdays[weekday]) \(day) \(month)\(year) alle \(clock)")
    }

    static func run(_ run: RoutineRun, now: Date = Date(), calendar: Calendar = .current) -> String {
        var parts = [outcome(run.outcome), when(run.started, now: now, calendar: calendar)]
        if run.manual { parts.append(L("eseguita a mano")) }
        if run.late { parts.append(L("in ritardo")) }
        if let detail = detail(run.detail) { parts.append(detail) }
        return parts.joined(separator: " · ")
    }

    static func failure(_ reason: String?) -> String {
        switch reason {
        case "invalid_routine_name"?: return L("Scrivi un nome (al massimo 80 caratteri).")
        case "invalid_routine_request"?: return L("Scrivi la richiesta da ripetere.")
        case "invalid_project"?, "project_missing"?: return L("Scegli un progetto esistente.")
        case "invalid_schedule_time"?: return L("L'orario non è valido.")
        case "invalid_schedule_hours"?: return L("Scegli da 1 a 168 ore.")
        case "too_many_routines"?: return L("Questo progetto ha già 50 routine.")
        case "routine_missing"?: return L("La routine non esiste più.")
        case "invalid_monitor_command"?: return L("Il comando di controllo va su una riga sola, al massimo 500 caratteri.")
        case "invalid_routine_notes"?: return L("Le note possono avere al massimo 2000 caratteri.")
        default: return L("Non è stato possibile salvare. Riprova tra poco.")
        }
    }
}

// MARK: - Colours (logo only)

enum RoutinePalette {
    /// The page: Paper in light, Night in dark.
    static let page = EarendelPalette.dynamic(light: 0xf2f5f7, dark: 0x081321)
    /// A card: a wash of Ice over the page.
    static let card = NSColor(name: nil) { $0.isDark ? EarendelPalette.ice.withAlphaComponent(0.07) : EarendelPalette.ice.withAlphaComponent(0.42) }
    static let edge = NSColor(name: nil) { $0.isDark ? EarendelPalette.ice.withAlphaComponent(0.16) : EarendelPalette.night.withAlphaComponent(0.12) }
    /// Text fields: Paper's white edge in light, a deeper Ice wash over Night in dark (solid, so
    /// native fields draw it as is).
    static let field = EarendelPalette.dynamic(light: 0xfbfcfd, dark: 0x1a2735)
    /// Text: Night on light, Paper on dark.
    static let text = EarendelPalette.dynamic(light: 0x081321, dark: 0xf2f5f7)
    /// Secondary text: Night and Paper, softened, still AA on page and card.
    static let quiet = NSColor(name: nil) { $0.isDark ? EarendelPalette.paper.withAlphaComponent(0.74) : EarendelPalette.night.withAlphaComponent(0.74) }
    static let accent = EarendelPalette.accent
    /// Text on a filled button.
    static let onFill = EarendelPalette.dynamic(light: 0xf2f5f7, dark: 0x081321)
}

/// A filled or plain button drawn in the logo's colours.
final class RoutineButton: NSButton {
    let filled: Bool

    init(_ title: String, filled: Bool = false, symbol: String? = nil) {
        self.filled = filled
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        isBordered = false
        wantsLayer = true
        layer?.cornerRadius = 7
        font = .systemFont(ofSize: 13, weight: filled ? .semibold : .medium)
        if let symbol, let image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil) {
            self.image = image
            imagePosition = .imageLeading
            imageHugsTitle = true
        }
        setTitle(title)
        heightAnchor.constraint(equalToConstant: filled ? 30 : 26).isActive = true
        setAccessibilityLabel(title)
    }

    required init?(coder: NSCoder) { nil }

    func setTitle(_ text: String) {
        let color = filled ? RoutinePalette.onFill : RoutinePalette.accent
        attributedTitle = NSAttributedString(string: text, attributes: [.foregroundColor: color, .font: font ?? .systemFont(ofSize: 13)])
        contentTintColor = color
        title = text
        attributedTitle = NSAttributedString(string: text, attributes: [.foregroundColor: color, .font: font ?? .systemFont(ofSize: 13)])
        invalidateIntrinsicContentSize()
    }

    override var intrinsicContentSize: NSSize {
        let size = super.intrinsicContentSize
        return NSSize(width: size.width + (filled ? 28 : 12), height: size.height)
    }

    override func updateLayer() {
        layer?.backgroundColor = filled ? EarendelPalette.fill.resolved(for: effectiveAppearance).cgColor : NSColor.clear.cgColor
    }

    override var wantsUpdateLayer: Bool { true }
}

private func label(_ text: String, size: CGFloat, weight: NSFont.Weight = .regular, color: NSColor = RoutinePalette.text) -> NSTextField {
    let field = NSTextField(wrappingLabelWithString: text)
    field.font = .systemFont(ofSize: size, weight: weight)
    field.textColor = color
    field.translatesAutoresizingMaskIntoConstraints = false
    field.isSelectable = false
    return field
}

// MARK: - A routine as a card

final class RoutineCardView: NSView {
    let item: RoutineItem
    let runNow = RoutineButton(L("Esegui ora"), symbol: "play")
    let pause: RoutineButton
    let edit = RoutineButton(L("Modifica"), symbol: "pencil")
    let remove = RoutineButton(L("Elimina"), symbol: "trash")
    let historyToggle: RoutineButton
    private let historyStack = NSStackView()
    private(set) var historyShown = false

    init(_ item: RoutineItem, project: String, running: Bool, now: Date = Date()) {
        self.item = item
        pause = RoutineButton(item.enabled ? L("Metti in pausa") : L("Riprendi"), symbol: item.enabled ? "pause" : "playpause")
        historyToggle = RoutineButton(L("Storico (\(item.history.count))"), symbol: "list.bullet")
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        wantsLayer = true
        layer?.cornerRadius = 10
        layer?.borderWidth = 1

        let title = label(item.name, size: 15, weight: .semibold)
        title.setAccessibilityIdentifier("routine-name")
        let paused = item.enabled ? "" : L(" · in pausa")
        let subtitle = label("\(item.scheduleText) · \(project)\(paused)", size: 12.5, color: RoutinePalette.quiet)
        let next: String
        if running {
            next = L("In corso adesso")
        } else if item.waiting {
            next = L("In coda: parte appena Arc è libero")
        } else if let at = item.nextRun {
            next = L("Prossima: \(RoutineText.when(at, now: now))")
        } else {
            next = L("Nessuna esecuzione prevista")
        }
        let nextLabel = label(next, size: 13, weight: .medium, color: RoutinePalette.accent)
        nextLabel.setAccessibilityIdentifier("routine-next")
        let last: NSView
        if let run = item.lastRun {
            let icon = NSImageView(image: NSImage(systemSymbolName: RoutineText.symbol(run.outcome), accessibilityDescription: nil) ?? NSImage())
            icon.contentTintColor = RoutinePalette.accent
            icon.translatesAutoresizingMaskIntoConstraints = false
            let text = label(L("Ultima: ") + RoutineText.run(run, now: now), size: 12.5, color: RoutinePalette.quiet)
            text.setAccessibilityIdentifier("routine-last")
            let row = NSStackView(views: [icon, text])
            row.spacing = 6
            last = row
        } else {
            last = label(L("Non è ancora stata eseguita."), size: 12.5, color: RoutinePalette.quiet)
        }
        let watch = item.monitorCommand.map { label(L("Controlla: \($0)"), size: 12, color: RoutinePalette.quiet) }
        let invite = item.suggestPause
            ? label(L("Non è riuscita \(item.failuresInRow) volte di fila: vuoi metterla in pausa?"), size: 12.5, weight: .medium, color: RoutinePalette.accent)
            : nil
        invite?.setAccessibilityIdentifier("routine-suggest-pause")
        let request = label(item.request, size: 12.5, color: RoutinePalette.text)
        request.maximumNumberOfLines = 2
        request.lineBreakMode = .byTruncatingTail
        request.cell?.truncatesLastVisibleLine = true

        let actions = NSStackView(views: [runNow, pause, edit, historyToggle, NSView(), remove])
        actions.spacing = 4
        actions.distribution = .fill
        historyStack.orientation = .vertical
        historyStack.alignment = .leading
        historyStack.spacing = 4
        historyStack.isHidden = true
        for run in item.history.reversed().prefix(10) {
            historyStack.addArrangedSubview(label("• " + RoutineText.run(run, now: now), size: 12, color: RoutinePalette.quiet))
        }
        historyToggle.isEnabled = !item.history.isEmpty
        historyToggle.target = self
        historyToggle.action = #selector(toggleHistory(_:))
        runNow.isEnabled = !running && !item.waiting

        let column = NSStackView(views: [title, subtitle, request] + [watch, invite].compactMap { $0 } + [nextLabel, last, historyStack, actions])
        column.orientation = .vertical
        column.alignment = .leading
        column.spacing = 6
        column.setCustomSpacing(10, after: last)
        column.translatesAutoresizingMaskIntoConstraints = false
        addSubview(column)
        NSLayoutConstraint.activate([
            column.topAnchor.constraint(equalTo: topAnchor, constant: 14),
            column.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 16),
            column.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -12),
            column.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -10),
            actions.widthAnchor.constraint(equalTo: column.widthAnchor),
            title.widthAnchor.constraint(lessThanOrEqualTo: column.widthAnchor),
            subtitle.widthAnchor.constraint(lessThanOrEqualTo: column.widthAnchor),
            request.widthAnchor.constraint(lessThanOrEqualTo: column.widthAnchor),
        ])
        setAccessibilityElement(true)
        setAccessibilityRole(.group)
        setAccessibilityLabel(item.name)
    }

    required init?(coder: NSCoder) { nil }

    @objc private func toggleHistory(_ sender: Any?) {
        historyShown.toggle()
        historyStack.isHidden = !historyShown
    }

    override var wantsUpdateLayer: Bool { true }

    override func updateLayer() {
        layer?.backgroundColor = RoutinePalette.card.resolved(for: effectiveAppearance).cgColor
        layer?.borderColor = RoutinePalette.edge.resolved(for: effectiveAppearance).cgColor
    }
}

/// A text field drawn in the page's colours (the system bezel is grey in dark).
final class RoutineField: NSTextField {
    override init(frame: NSRect) {
        super.init(frame: frame)
        isBezeled = false
        drawsBackground = true
        backgroundColor = RoutinePalette.field
        textColor = RoutinePalette.text
        font = .systemFont(ofSize: 13)
        focusRingType = .exterior
        wantsLayer = true
        layer?.cornerRadius = 6
        layer?.borderWidth = 1
        translatesAutoresizingMaskIntoConstraints = false
        heightAnchor.constraint(equalToConstant: 26).isActive = true
        (cell as? NSTextFieldCell)?.usesSingleLineMode = true
    }

    required init?(coder: NSCoder) { nil }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        layer?.borderColor = RoutinePalette.edge.resolved(for: effectiveAppearance).cgColor
    }

    override func layout() {
        super.layout()
        layer?.borderColor = RoutinePalette.edge.resolved(for: effectiveAppearance).cgColor
    }
}

/// "9", "09:30", "9.30" → minutes after midnight; nil when it is not a time.
func routineMinute(_ text: String) -> Int? {
    let parts = text.trimmingCharacters(in: .whitespaces).split(whereSeparator: { $0 == ":" || $0 == "." }).map(String.init)
    guard (1...2).contains(parts.count), parts.allSatisfy({ !$0.isEmpty && $0.count <= 2 && $0.allSatisfy(\.isNumber) }),
          let hour = Int(parts[0]), hour < 24 else { return nil }
    let minute = parts.count == 2 ? Int(parts[1]) ?? 99 : 0
    return minute < 60 ? hour * 60 + minute : nil
}

// MARK: - The editor

final class RoutineEditorView: NSView, NSTextFieldDelegate {
    let heading = label(L("Nuova routine"), size: 22, weight: .bold)
    let name = RoutineField()
    let request = NSTextView()
    let project = NSPopUpButton()
    let frequency = NSPopUpButton()
    let weekday = NSPopUpButton()
    let time = RoutineField()
    let hours = RoutineField()
    let hoursStepper = NSStepper()
    let preview = label("", size: 12.5, color: RoutinePalette.quiet)
    let error = label("", size: 12.5, weight: .medium, color: RoutinePalette.text)
    /// «Parti da un modello»: the ready-made routines (new routines only).
    let templates = NSPopUpButton()
    /// The routine's notepad: what each run should keep in mind.
    let notes = NSTextView()
    /// Monitor mode: a command; the model runs only when its output changes.
    let monitor = RoutineField()
    private var templateRow: NSView!
    let cancel = RoutineButton(L("Annulla"))
    let save = RoutineButton(L("Salva"), filled: true)
    private var weekdayRow: NSView!
    private var timeRow: NSView!
    private var hoursRow: NSView!
    private(set) var editing: RoutineItem?
    var onPreview: ((RoutineFrequency) -> Void)?

    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        // Typing a time updates the preview (live test final17: it stayed "alle 09:00").
        time.delegate = self
        name.placeholderString = L("Per esempio: Test di ogni mattina")
        name.setAccessibilityLabel(L("Nome"))
        let requestScroll = NSScrollView()
        requestScroll.documentView = request
        requestScroll.hasVerticalScroller = true
        requestScroll.borderType = .bezelBorder
        requestScroll.translatesAutoresizingMaskIntoConstraints = false
        request.isRichText = false
        // The request is sent as typed: no smart quotes, dashes or text replacement (live test
        // final20: "--" became "—" and quotes turned typographic in a command).
        request.isAutomaticQuoteSubstitutionEnabled = false
        request.isAutomaticDashSubstitutionEnabled = false
        request.isAutomaticTextReplacementEnabled = false
        request.isAutomaticSpellingCorrectionEnabled = false
        request.drawsBackground = true
        request.backgroundColor = RoutinePalette.field
        request.insertionPointColor = RoutinePalette.text
        requestScroll.drawsBackground = true
        requestScroll.backgroundColor = RoutinePalette.field
        request.font = .systemFont(ofSize: 13)
        request.textColor = RoutinePalette.text
        request.minSize = NSSize(width: 0, height: 90)
        request.isVerticallyResizable = true
        request.autoresizingMask = [.width]
        request.textContainer?.widthTracksTextView = true
        request.setAccessibilityLabel(L("Richiesta"))
        let notesScroll = NSScrollView()
        notesScroll.documentView = notes
        notesScroll.hasVerticalScroller = true
        notesScroll.borderType = .bezelBorder
        notesScroll.translatesAutoresizingMaskIntoConstraints = false
        notesScroll.drawsBackground = true
        notesScroll.backgroundColor = RoutinePalette.field
        notes.isRichText = false
        notes.isAutomaticQuoteSubstitutionEnabled = false
        notes.isAutomaticDashSubstitutionEnabled = false
        notes.isAutomaticTextReplacementEnabled = false
        notes.drawsBackground = true
        notes.backgroundColor = RoutinePalette.field
        notes.insertionPointColor = RoutinePalette.text
        notes.font = .systemFont(ofSize: 13)
        notes.textColor = RoutinePalette.text
        notes.isVerticallyResizable = true
        notes.autoresizingMask = [.width]
        notes.textContainer?.widthTracksTextView = true
        notes.setAccessibilityLabel(L("Note della routine"))
        monitor.placeholderString = L("Facoltativo: per esempio python3 -m unittest")
        monitor.setAccessibilityLabel(L("Comando di controllo"))
        templates.addItem(withTitle: L("Scegli un modello…"))
        templates.addItems(withTitles: RoutineTemplate.all.map(\.name))
        templates.target = self
        templates.action = #selector(templateChosen(_:))
        templates.setAccessibilityLabel(L("Parti da un modello"))
        frequency.addItems(withTitles: [L("Ogni giorno"), L("Dal lunedì al venerdì"), L("Ogni settimana"), L("Ogni tot ore")])
        // The rows' titles are separate labels: VoiceOver gave these menus no name (final27).
        for (menu, name) in [(project, L("Progetto")), (frequency, L("Frequenza")), (weekday, L("Giorno"))] { menu.setAccessibilityLabel(name) }
        weekday.addItems(withTitles: RoutineText.weekdays.map { $0.prefix(1).uppercased() + $0.dropFirst() })
        // Typed as HH:MM, 24-hour, whatever the Mac's region (the schedule is local wall time).
        time.placeholderString = "09:00"
        time.alignment = .center
        time.setAccessibilityLabel(L("Ora"))
        hours.stringValue = "4"
        hours.alignment = .right
        hoursStepper.minValue = 1
        hoursStepper.maxValue = 168
        hoursStepper.integerValue = 4
        hoursStepper.target = self
        hoursStepper.action = #selector(stepped(_:))
        [frequency, weekday, time].forEach { $0.target = self; $0.action = #selector(changed(_:)) }
        time.widthAnchor.constraint(equalToConstant: 64).isActive = true
        hours.target = self
        hours.action = #selector(changed(_:))
        error.isHidden = true

        func row(_ title: String, _ views: [NSView]) -> NSStackView {
            let caption = label(title, size: 12.5, weight: .semibold, color: RoutinePalette.text)
            caption.widthAnchor.constraint(equalToConstant: 96).isActive = true
            let stack = NSStackView(views: [caption] + views)
            stack.spacing = 8
            stack.alignment = .firstBaseline
            return stack
        }
        let hoursUnit = label("ore", size: 13)
        hours.widthAnchor.constraint(equalToConstant: 48).isActive = true
        weekdayRow = row(L("Giorno"), [weekday])
        timeRow = row(L("Ora"), [time, label(L("24 ore, per esempio 08:30"), size: 12, color: RoutinePalette.quiet)])
        hoursRow = row(L("Ogni"), [hours, hoursStepper, hoursUnit])
        let requestRow = NSStackView(views: [label(L("Richiesta"), size: 12.5, weight: .semibold), requestScroll])
        requestRow.orientation = .vertical
        requestRow.alignment = .leading
        requestRow.spacing = 6
        let note = label(L("Arc la esegue sul progetto come una tua richiesta, con le stesse verifiche, una alla volta. ")
                         + L("Se il Mac dorme o Earendel è chiuso, parte una volta sola alla riapertura, segnata «in ritardo». ")
                         + L("Con un comando di controllo, Arc lavora solo quando la sua uscita cambia."),
                         size: 12, color: RoutinePalette.quiet)
        templateRow = row(L("Modello"), [templates])
        let buttons = NSStackView(views: [NSView(), cancel, save])
        buttons.spacing = 8
        let form = NSStackView(views: [heading, templateRow, row(L("Nome"), [name]), requestRow, row(L("Progetto"), [project]),
                                       row(L("Frequenza"), [frequency]), weekdayRow, timeRow, hoursRow, preview,
                                       row(L("Controllo"), [monitor]), row("Note", [notesScroll]), note, error, buttons])
        form.orientation = .vertical
        form.alignment = .leading
        form.spacing = 12
        form.setCustomSpacing(18, after: heading)
        form.translatesAutoresizingMaskIntoConstraints = false
        addSubview(form)
        NSLayoutConstraint.activate([
            form.topAnchor.constraint(equalTo: topAnchor),
            form.leadingAnchor.constraint(equalTo: leadingAnchor),
            form.trailingAnchor.constraint(equalTo: trailingAnchor),
            form.bottomAnchor.constraint(lessThanOrEqualTo: bottomAnchor),
            name.widthAnchor.constraint(equalToConstant: 360),
            requestScroll.widthAnchor.constraint(equalTo: form.widthAnchor),
            requestScroll.heightAnchor.constraint(equalToConstant: 72),
            monitor.widthAnchor.constraint(equalToConstant: 360),
            notesScroll.widthAnchor.constraint(equalToConstant: 452),
            notesScroll.heightAnchor.constraint(equalToConstant: 44),
            project.widthAnchor.constraint(greaterThanOrEqualToConstant: 240),
            buttons.widthAnchor.constraint(equalTo: form.widthAnchor),
            note.widthAnchor.constraint(lessThanOrEqualTo: form.widthAnchor),
        ])
        load(nil, projects: [])
    }

    required init?(coder: NSCoder) { nil }

    func load(_ item: RoutineItem?, projects: [(id: String, name: String)]) {
        editing = item
        heading.stringValue = item == nil ? L("Nuova routine") : L("Modifica routine")
        name.stringValue = item?.name ?? ""
        request.string = item?.request ?? ""
        project.removeAllItems()
        for entry in projects {
            project.addItem(withTitle: entry.name)
            project.lastItem?.representedObject = entry.id
        }
        if let item, let index = projects.firstIndex(where: { $0.id == item.projectID }) {
            project.selectItem(at: index)
        }
        project.isEnabled = item == nil && !projects.isEmpty  // a routine stays on its project
        if projects.isEmpty { project.addItem(withTitle: L("Nessun progetto: importane uno da Progetti")); project.isEnabled = false }
        set(item?.frequency ?? .daily(minute: 9 * 60))
        notes.string = item?.notes ?? ""
        monitor.stringValue = item?.monitorCommand ?? ""
        templates.selectItem(at: 0)
        templateRow.isHidden = item != nil  // templates start a new routine
        error.isHidden = true
    }

    /// A ready-made routine fills the editor; the project stays the person's choice.
    func apply(_ template: RoutineTemplate) {
        name.stringValue = template.name
        request.string = template.request
        monitor.stringValue = template.monitor ?? ""
        set(template.frequency)
    }

    @objc private func templateChosen(_ sender: Any?) {
        let index = templates.indexOfSelectedItem - 1
        guard RoutineTemplate.all.indices.contains(index) else { return }
        apply(RoutineTemplate.all[index])
    }

    /// What Salva sends besides the id or the project.
    func body() -> [String: Any] {
        ["name": name.stringValue, "request": request.string, "schedule": value.json,
         "notes": notes.string, "monitor_command": monitor.stringValue.trimmingCharacters(in: .whitespaces)]
    }

    func set(_ value: RoutineFrequency) {
        var minute = 9 * 60
        switch value {
        case .daily(let m): frequency.selectItem(at: 0); minute = m
        case .weekdays(let m): frequency.selectItem(at: 1); minute = m
        case .weekly(let d, let m): frequency.selectItem(at: 2); weekday.selectItem(at: d); minute = m
        case .hours(let h): frequency.selectItem(at: 3); hours.integerValue = h; hoursStepper.integerValue = h
        }
        time.stringValue = String(format: "%02d:%02d", minute / 60, minute % 60)
        refresh()
    }

    /// The schedule as typed; the time falls back to 09:00 only when the field is not a time
    /// (`timeValid` says so and Save refuses it).
    var value: RoutineFrequency {
        let minute = routineMinute(time.stringValue) ?? 9 * 60
        switch frequency.indexOfSelectedItem {
        case 1: return .weekdays(minute: minute)
        case 2: return .weekly(weekday: max(0, weekday.indexOfSelectedItem), minute: minute)
        case 3: return .hours(min(168, max(1, hours.integerValue)))
        default: return .daily(minute: minute)
        }
    }

    var projectID: String? { project.selectedItem?.representedObject as? String }

    var timeValid: Bool { frequency.indexOfSelectedItem == 3 || routineMinute(time.stringValue) != nil }

    func showError(_ text: String?) {
        error.stringValue = text ?? ""
        error.isHidden = text == nil
    }

    @objc private func stepped(_ sender: Any?) {
        hours.integerValue = hoursStepper.integerValue
        refresh()
    }

    @objc private func changed(_ sender: Any?) {
        // The field shows what the schedule uses (B-043: 200 read 200 and ran every 168 hours).
        let kept = min(168, max(1, hours.integerValue))
        if hours.integerValue != kept { hours.integerValue = kept }
        hoursStepper.integerValue = kept
        refresh()
    }

    func controlTextDidChange(_ notification: Notification) {
        if (notification.object as? NSTextField) === time {
            refresh()
        }
    }

    private func refresh() {
        let kind = frequency.indexOfSelectedItem
        weekdayRow.isHidden = kind != 2
        timeRow.isHidden = kind == 3
        hoursRow.isHidden = kind != 3
        onPreview?(value)
    }
}

// MARK: - The page

final class RoutinesView: NSView {
    var onReload: (() -> Void)?
    var onAction: ((String, [String: Any]) -> Void)?
    var onSave: ((RoutineItem?, [String: Any]) -> Void)?
    var onPreview: ((RoutineFrequency) -> Void)?

    let heading = label(L("Routine"), size: 26, weight: .bold)
    let intro = label(L("Richieste salvate che Arc ripete da solo sui tuoi progetti, a orari fissi e una alla volta. ")
                      + L("Ogni esecuzione è una sessione e arriva con la solita notifica."), size: 13, color: RoutinePalette.quiet)
    let create = RoutineButton(L("Nuova routine"), filled: true, symbol: "plus")
    let editor = RoutineEditorView(frame: .zero)
    private let list = NSStackView()
    private let scroll = NSScrollView()
    private let empty = NSStackView()
    private let status = label("", size: 12.5, color: RoutinePalette.quiet)
    private(set) var items: [RoutineItem] = []
    private(set) var projects: [(id: String, name: String)] = []
    private var running: String?

    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        wantsLayer = true
        create.target = self
        create.action = #selector(newRoutine(_:))
        editor.cancel.target = self
        editor.cancel.action = #selector(closeEditor(_:))
        editor.save.target = self
        editor.save.action = #selector(saveEditor(_:))
        editor.onPreview = { [weak self] value in self?.onPreview?(value) }
        editor.isHidden = true

        let symbol = NSImageView(image: NSImage(systemSymbolName: "clock.arrow.circlepath", accessibilityDescription: nil) ?? NSImage())
        symbol.symbolConfiguration = .init(pointSize: 34, weight: .light)
        symbol.contentTintColor = RoutinePalette.accent
        let emptyTitle = label(L("Nessuna routine"), size: 17, weight: .semibold)
        let emptyText = label(L("Salva una richiesta e scegli quando ripeterla: per esempio i test ogni mattina alle 8 ")
                              + L("o un controllo del progetto ogni venerdì."), size: 13, color: RoutinePalette.quiet)
        emptyText.alignment = .center
        emptyText.preferredMaxLayoutWidth = 380
        let emptyButton = RoutineButton(L("Crea la prima routine"), filled: true)
        emptyButton.target = self
        emptyButton.action = #selector(newRoutine(_:))
        [symbol, emptyTitle, emptyText, emptyButton].forEach(empty.addArrangedSubview)
        empty.orientation = .vertical
        empty.alignment = .centerX
        empty.spacing = 10
        empty.setCustomSpacing(18, after: emptyText)
        empty.translatesAutoresizingMaskIntoConstraints = false
        empty.setAccessibilityIdentifier("routines-empty")

        list.orientation = .vertical
        list.alignment = .leading
        list.spacing = 12
        list.translatesAutoresizingMaskIntoConstraints = false
        let document = RoutinesFlippedView()
        document.translatesAutoresizingMaskIntoConstraints = false
        document.addSubview(list)
        scroll.documentView = document
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.translatesAutoresizingMaskIntoConstraints = false

        let top = NSStackView(views: [heading, NSView(), create])
        top.alignment = .centerY
        top.translatesAutoresizingMaskIntoConstraints = false
        [top, intro, status, scroll, empty, editor].forEach(addSubview)
        let content = layoutMarginsGuide
        NSLayoutConstraint.activate([
            top.topAnchor.constraint(equalTo: safeAreaLayoutGuide.topAnchor, constant: 28),
            top.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 36),
            top.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -36),
            intro.topAnchor.constraint(equalTo: top.bottomAnchor, constant: 6),
            intro.leadingAnchor.constraint(equalTo: top.leadingAnchor),
            intro.trailingAnchor.constraint(lessThanOrEqualTo: top.trailingAnchor),
            intro.widthAnchor.constraint(lessThanOrEqualToConstant: 640),
            status.topAnchor.constraint(equalTo: intro.bottomAnchor, constant: 4),
            status.leadingAnchor.constraint(equalTo: top.leadingAnchor),
            scroll.topAnchor.constraint(equalTo: status.bottomAnchor, constant: 14),
            scroll.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 24),
            scroll.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -24),
            scroll.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -12),
            document.leadingAnchor.constraint(equalTo: scroll.contentView.leadingAnchor),
            document.trailingAnchor.constraint(equalTo: scroll.contentView.trailingAnchor),
            document.topAnchor.constraint(equalTo: scroll.contentView.topAnchor),
            list.topAnchor.constraint(equalTo: document.topAnchor),
            list.leadingAnchor.constraint(equalTo: document.leadingAnchor, constant: 12),
            list.trailingAnchor.constraint(equalTo: document.trailingAnchor, constant: -12),
            list.bottomAnchor.constraint(equalTo: document.bottomAnchor, constant: -12),
            empty.centerXAnchor.constraint(equalTo: centerXAnchor),
            empty.centerYAnchor.constraint(equalTo: centerYAnchor, constant: 20),
            empty.widthAnchor.constraint(lessThanOrEqualToConstant: 420),
            editor.topAnchor.constraint(equalTo: intro.bottomAnchor, constant: 24),
            editor.leadingAnchor.constraint(equalTo: top.leadingAnchor),
            editor.widthAnchor.constraint(equalToConstant: 560),
            editor.trailingAnchor.constraint(lessThanOrEqualTo: top.trailingAnchor),
            editor.bottomAnchor.constraint(lessThanOrEqualTo: bottomAnchor, constant: -16),
        ])
        _ = content
        // Until the host has answered nothing is known: no "Nessuna routine" for routines that exist
        // (final22: the first visit showed the empty state, the routines came only later).
        empty.isHidden = true
        scroll.isHidden = true
        showStatus(RoutinesView.loadingText)
    }

    static let loadingText = L("Carico le routine…")
    /// The host answered with the list at least once.
    private(set) var loaded = false

    required init?(coder: NSCoder) { nil }

    override var wantsUpdateLayer: Bool { true }

    override func updateLayer() {
        layer?.backgroundColor = RoutinePalette.page.resolved(for: effectiveAppearance).cgColor
    }

    func show(routines: [RoutineItem], projects: [(id: String, name: String)], running: String?, now: Date = Date()) {
        loaded = true
        items = routines
        self.projects = projects
        self.running = running
        list.arrangedSubviews.forEach { $0.removeFromSuperview() }
        for item in routines {
            let name = projects.first(where: { $0.id == item.projectID })?.name ?? item.projectID
            let card = RoutineCardView(item, project: name, running: running == item.id, now: now)
            card.runNow.target = self
            card.runNow.action = #selector(cardAction(_:))
            card.pause.target = self
            card.pause.action = #selector(cardAction(_:))
            card.edit.target = self
            card.edit.action = #selector(cardAction(_:))
            card.remove.target = self
            card.remove.action = #selector(cardAction(_:))
            list.addArrangedSubview(card)
            card.widthAnchor.constraint(equalTo: list.widthAnchor, constant: -0).isActive = true
        }
        let editing = !editor.isHidden
        empty.isHidden = editing || !routines.isEmpty
        scroll.isHidden = editing || routines.isEmpty
        create.isHidden = editing
    }

    /// The status line as shown (the check reads it).
    var statusText: String { status.stringValue }

    func showStatus(_ text: String?) {
        status.stringValue = text ?? ""
        status.isHidden = text == nil
    }

    func openEditor(_ item: RoutineItem?) {
        editor.load(item, projects: projects)
        editor.isHidden = false
        show(routines: items, projects: projects, running: running)
        window?.makeFirstResponder(editor.name)
    }

    func closeEditorNow() {
        editor.isHidden = true
        show(routines: items, projects: projects, running: running)
    }

    @objc private func newRoutine(_ sender: Any?) { openEditor(nil) }

    @objc private func closeEditor(_ sender: Any?) { closeEditorNow() }

    @objc private func saveEditor(_ sender: Any?) {
        guard editor.timeValid else { editor.showError(RoutineText.failure("invalid_schedule_time")); return }
        var body = editor.body()
        if let item = editor.editing {
            body["id"] = item.id
        } else {
            guard let project = editor.projectID else { editor.showError(RoutineText.failure("invalid_project")); return }
            body["project_id"] = project
        }
        onSave?(editor.editing, body)
    }

    @objc private func cardAction(_ sender: NSButton) {
        guard let card = sequence(first: sender as NSView, next: { $0.superview }).first(where: { $0 is RoutineCardView }) as? RoutineCardView else { return }
        let item = card.item
        switch sender {
        case card.runNow: onAction?("run", ["id": item.id])
        case card.pause: onAction?("pause", ["id": item.id, "paused": item.enabled])
        case card.edit: openEditor(item)
        case card.remove:
            let alert = NSAlert()
            alert.messageText = L("Eliminare la routine «\(item.name)»?")
            alert.informativeText = L("Le sessioni già eseguite restano nella barra laterale.")
            alert.addButton(withTitle: L("Elimina"))
            alert.addButton(withTitle: L("Annulla"))
            if let window {
                alert.beginSheetModal(for: window) { [weak self] answer in
                    if answer == .alertFirstButtonReturn { self?.onAction?("delete", ["id": item.id]) }
                }
            }
        default: break
        }
    }
}

final class RoutinesFlippedView: NSView {
    override var isFlipped: Bool { true }
}

// MARK: - Talking to the host

final class RoutinesClient {
    var token = ""
    private let session: URLSession = {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.connectionProxyDictionary = [:]
        // Never an earlier answer: the list after Salva or Metti in pausa must be the host's own now
        // (live test final17: the page kept the old list until it changed).
        configuration.urlCache = nil
        configuration.requestCachePolicy = .reloadIgnoringLocalCacheData
        return URLSession(configuration: configuration)
    }()

    /// The session's cache rules, for the check.
    var cachesAnswers: Bool { session.configuration.urlCache != nil || session.configuration.requestCachePolicy != .reloadIgnoringLocalCacheData }

    func call(_ method: String, _ path: String, body: [String: Any]? = nil, completion: @escaping (Int, [String: Any]) -> Void) {
        guard !token.isEmpty else { DispatchQueue.main.async { completion(401, [:]) }; return }
        var request = URLRequest(url: URL(string: "http://127.0.0.1:47321/earendel/routines" + path)!)
        request.httpMethod = method
        request.timeoutInterval = 15
        request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try? JSONSerialization.data(withJSONObject: body)
        }
        session.dataTask(with: request) { data, response, _ in
            let value = data.flatMap { bytes -> [String: Any]? in
                bytes.count <= 1_048_576 ? (try? JSONSerialization.jsonObject(with: bytes) as? [String: Any]) : nil
            } ?? [:]
            let code = (response as? HTTPURLResponse)?.statusCode ?? 0
            DispatchQueue.main.async { completion(code, value) }
        }.resume()
    }
}

/// The list after a save: the routine the host answered with, in place of the one with its id or
/// added at the end. The page shows it at once (live test final17: "Nessuna routine" after Salva
/// until the page changed, though routines.json was written), then reloads from the host.
func routinesAfterSave(_ items: [RoutineItem], saved: RoutineItem?) -> [RoutineItem] {
    guard let saved else { return items }
    var out = items
    if let i = out.firstIndex(where: { $0.id == saved.id }) {
        out[i] = saved
    } else {
        out.append(saved)
    }
    return out
}

/// Whether the page must ask the host again soon: a run waits, runs, or its last outcome is still
/// "running" (live test final20: cards stayed "In coda" or "Ultima: In corso" after the run ended).
func routinesNeedWatch(_ items: [RoutineItem], running: String?, starting: String?) -> Bool {
    running != nil || starting != nil || items.contains { $0.waiting || $0.lastRun?.outcome == "running" }
}

/// Wires the page to the host: list, save, actions, the editor's preview.
final class RoutinesController {
    /// Seconds between two looks while a run is under way.
    static let watchSeconds = 5.0
    /// Tries before the first list, two seconds apart.
    static let firstLoadRetries = 5
    private var watching = false
    private var retries = 0
    let view = RoutinesView(frame: .zero)
    let client = RoutinesClient()
    /// The person's projects (id, name), from `/earendel/projects`.
    var loadProjects: ((@escaping ([(id: String, name: String)]) -> Void) -> Void)?
    private var projects: [(id: String, name: String)] = []
    /// The run under way in the last list, for a redraw with new project names.
    private var running: String?

    init() {
        view.onAction = { [weak self] action, body in
            self?.client.call("POST", "/" + action, body: body) { code, value in
                if code != 200 { self?.view.showStatus(RoutineText.failure(value["reason"] as? String)) }
                self?.reload()
            }
        }
        view.onSave = { [weak self] item, body in
            self?.client.call("POST", item == nil ? "/create" : "/edit", body: body) { code, value in
                guard let self else { return }
                if code == 200 {
                    self.view.closeEditorNow()
                    let saved = RoutineItem(value["routine"])
                    self.view.show(routines: routinesAfterSave(self.view.items, saved: saved), projects: self.projects, running: nil)
                    self.reload()
                }
                else { self.view.editor.showError(RoutineText.failure(value["reason"] as? String)) }
            }
        }
        view.onPreview = { [weak self] frequency in
            self?.client.call("POST", "/parse", body: ["schedule": frequency.json]) { code, value in
                guard let self else { return }
                let text = value["schedule_text"] as? String ?? ""
                let next = (value["next_run"] as? Double ?? (value["next_run"] as? Int).map(Double.init)).map { RoutineText.when($0) }
                self.view.editor.preview.stringValue = code == 200 ? L("\(text). Prossima esecuzione: \(next ?? "—").") : ""
            }
        }
    }

    /// The routines at once, with the project names known so far; the names, when they come, redraw
    /// the cards only if they changed (live pass 4: a card lagged until /earendel/projects answered).
    func reload() {
        list()
        loadProjects? { [weak self] projects in
            guard let self else { return }
            let changed = projects.map(\.id) != self.projects.map(\.id) || projects.map(\.name) != self.projects.map(\.name)
            self.projects = projects
            if changed && self.view.loaded { self.view.show(routines: self.view.items, projects: projects, running: self.running) }
        }
    }

    private func list() {
        client.call("GET", "") { [weak self] code, value in
            guard let self else { return }
            guard code == 200 else {
                self.view.showStatus(code == 403 || code == 401 ? L("Accedi alla chat per vedere le routine.") : L("Il modulo di Earendel non risponde."))
                // Before the first list the page asks again by itself (the sign-in may still be on its way).
                if !self.view.loaded && self.retries < RoutinesController.firstLoadRetries {
                    self.retries += 1
                    DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [weak self] in self?.reload() }
                }
                return
            }
            self.retries = 0
            let routines = (value["routines"] as? [Any] ?? []).compactMap(RoutineItem.init)
            let damaged = (value["damaged"] as? [String] ?? []).count
            self.view.showStatus(damaged > 0 ? L("Le routine di \(damaged) progetto non si leggono: il file è danneggiato.") : nil)
            self.running = value["running"] as? String
            self.view.show(routines: routines, projects: self.projects, running: self.running)
            // While a run is under way the cards follow it until it ends.
            if !self.watching && routinesNeedWatch(routines, running: value["running"] as? String, starting: value["starting"] as? String) {
                self.watching = true
                DispatchQueue.main.asyncAfter(deadline: .now() + RoutinesController.watchSeconds) { [weak self] in
                    self?.watching = false
                    self?.reload()
                }
            }
        }
    }
}

// MARK: - Running a due routine

/// Claims a run the host has admitted and opens it as a new chat in a web view the person does
/// not see (same sign-in, same page scripts as the window), so the chat on screen is untouched.
/// The text names the project: the host takes the project path, with its checks and labels.
/// The unseen run page carries the login: it may only show the local chat, never another site,
/// a download or a new window.
func routineNavigationAllowed(_ url: URL?) -> Bool {
    guard let url else { return false }
    if url.absoluteString == "about:blank" { return true }
    return url.scheme == "http" && url.host == "127.0.0.1" && url.port == 47321 && url.user == nil && url.password == nil
}

/// What a claimed run does before its chat exists, at each check.
enum RoutineStartStep: Equatable {
    case wait
    /// Fill the box and send once (the `q` parameter did not send by itself).
    case nudge
    /// The page could not load: tell the host at once and close it.
    case fail
    /// The host no longer waits for this run (it ended it and recorded why): close the page.
    case close
}

/// Before the chat exists no clock fails the run (work-swift-app-2: the page's address became
/// /c/<id> only after the answer, so the old 90 s cut slow models): a page that could not load fails
/// at once, and otherwise the page stays while the host still lists this run as starting.
/// `starting` is the host's answer (nil when it did not answer, .some(nil) when nothing starts).
func routineStartStep(pageFailed: Bool, starting: String??, routine: String, age: Double, nudged: Bool) -> RoutineStartStep {
    if pageFailed { return .fail }
    if case .some(let id) = starting, id == nil || (!routine.isEmpty && id != routine) { return .close }
    return age > 25 && !nudged ? .nudge : .wait
}

/// Whether a failed load of the run page means the run cannot start: a network error, not a load
/// cancelled or refused by the page's own policy (routineNavigationAllowed).
func routineLoadFailed(_ error: Error) -> Bool {
    let error = error as NSError
    return error.domain == NSURLErrorDomain && error.code != NSURLErrorCancelled
}

/// The chat a run's completion request names (RoutineRunner.chatScript posts the request's body):
/// the run's chat exists from that moment, long before the page's address shows it.
func routineChatID(in body: String) -> String? {
    guard let value = try? JSONSerialization.jsonObject(with: Data(body.utf8)) as? [String: Any],
          let chat = value["chat_id"] as? String,
          chat.range(of: "^[0-9A-Za-z-]{1,64}$", options: .regularExpression) != nil else { return nil }
    return chat
}

final class RoutineRunner: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
    /// The message the run page sends with its completion request's body.
    static let chatMessage = "earendelRoutineChat"
    /// Added to the run page only (ChatWindow.makeRoutineWebView), after the window's scripts.
    static let chatScript = """
    (function() {
      const before = window.fetch;
      window.fetch = function(input, init) {
        try {
          const url = new URL(input instanceof Request ? input.url : input, location.href);
          const method = String((init && init.method) || (input instanceof Request ? input.method : 'GET')).toUpperCase();
          if (method === 'POST' && url.origin === location.origin && url.pathname.endsWith('/chat/completions')) {
            const post = (body) => { if (typeof body === 'string') window.webkit.messageHandlers.\(RoutineRunner.chatMessage).postMessage(body); };
            // Its body as a string, or a Request the page built: read from a copy, the request goes out as it is.
            if (init && typeof init.body === 'string') post(init.body);
            else if (input instanceof Request) input.clone().text().then(post, () => {});
          }
        } catch (e) {}
        return before.apply(this, arguments);
      };
    })();
    """

    let client = RoutinesClient()
    /// A web view like the window's (its user scripts), added hidden to the window.
    var makeWebView: (() -> WKWebView?)?
    var onStarted: (() -> Void)?
    private var timer: Timer?
    private var claiming = false
    private var web: WKWebView?
    private var observation: NSKeyValueObservation?
    private var token: String?
    private var opened: Date?
    private var chatReported = false
    private var nudged = false
    private var routine = ""
    private var pageFailed = false
    private var asking = false

    deinit { timer?.invalidate() }

    func start(token: String) {
        client.token = token
        guard timer == nil else { return }
        timer = Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { [weak self] _ in self?.tick() }
    }

    private func tick() {
        if web != nil { watch(); return }
        guard !claiming, !client.token.isEmpty else { return }
        claiming = true
        client.call("POST", "/claim", body: [:]) { [weak self] code, value in
            guard let self else { return }
            self.claiming = false
            guard code == 200, let run = value["run"] as? [String: Any], let token = run["token"] as? String,
                  let text = run["text"] as? String else { return }
            self.open(token: token, text: text, routine: run["routine_id"] as? String ?? "")
        }
    }

    private func open(token: String, text: String, routine: String) {
        guard let view = makeWebView?(),
              var parts = URLComponents(string: "http://127.0.0.1:47321/") else {
            client.call("POST", "/failed", body: ["token": token]) { _, _ in }
            return
        }
        parts.queryItems = [URLQueryItem(name: "q", value: text)]
        view.navigationDelegate = self
        view.uiDelegate = self
        self.token = token
        self.routine = routine
        web = view
        opened = Date()
        chatReported = false
        nudged = false
        pageFailed = false
        observation = view.observe(\.url, options: [.new]) { [weak self] view, _ in
            DispatchQueue.main.async { self?.urlChanged(view.url, text: text) }
        }
        view.load(URLRequest(url: parts.url!))
    }

    private func urlChanged(_ url: URL?, text: String) {
        guard let path = url?.path, path.range(of: "^/c/[0-9A-Za-z-]{1,64}$", options: .regularExpression) != nil else { return }
        report(chat: String(path.dropFirst(3)))
    }

    /// The page's completion request: the run's chat exists now, whatever the model's speed.
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.name == Self.chatMessage, message.webView === web, let body = message.body as? String,
              let chat = routineChatID(in: body) else { return }
        report(chat: chat)
    }

    private func report(chat: String) {
        guard !chatReported, let token else { return }
        chatReported = true
        client.call("POST", "/started", body: ["token": token, "chat_id": chat]) { [weak self] _, _ in self?.onStarted?() }
    }

    /// Before the chat exists: the page stays while the host still waits for this run (one nudge
    /// after 25 s), and fails at once when it could not load (routineStartStep). After: keep the
    /// page until the host says the run ended.
    private func watch() {
        guard let opened, let web else { return }
        let age = Date().timeIntervalSince(opened)
        if !chatReported {
            if pageFailed { return decide(starting: nil, age: age, web: web) }
            guard !asking else { return }
            asking = true
            client.call("GET", "") { [weak self] code, value in
                guard let self else { return }
                self.asking = false
                guard self.web === web, !self.chatReported else { return }
                let starting: String?? = code == 200 ? .some(value["starting"] as? String) : nil
                self.decide(starting: starting, age: age, web: web)
            }
            return
        }
        client.call("GET", "") { [weak self] code, value in
            guard let self, code == 200 else { return }
            if value["running"] is NSNull || value["running"] == nil || age > 6 * 3600 { self.close() }
        }
    }

    private func decide(starting: String??, age: Double, web: WKWebView) {
        switch routineStartStep(pageFailed: pageFailed, starting: starting, routine: routine, age: age, nudged: nudged) {
        case .wait: break
        case .nudge:
            nudged = true
            web.evaluateJavaScript(RoutineRunner.sendScript, completionHandler: nil)
        case .fail:
            if let token { client.call("POST", "/failed", body: ["token": token]) { _, _ in } }
            close()
        case .close:
            close()
        }
    }

    /// The run page could not load (the host stopped, the page refused): the run fails at once.
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        guard webView === web, routineLoadFailed(error) else { return }
        pageFailed = true
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        guard webView === web, routineLoadFailed(error) else { return }
        pageFailed = true
    }

    /// The page's process ended (memory pressure). Before the chat exists the run cannot start; after,
    /// the host carries the turn and the page is not loaded again: its address is still /?q=<text>,
    /// so a reload would send the request a second time.
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        guard webView === web, !chatReported else { return }
        pageFailed = true
    }

    private func close() {
        web?.configuration.userContentController.removeScriptMessageHandler(forName: Self.chatMessage)
        observation = nil
        web?.stopLoading()
        web?.removeFromSuperview()
        web = nil
        token = nil
        opened = nil
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        decisionHandler(!action.shouldPerformDownload && routineNavigationAllowed(action.request.url) ? .allow : .cancel)
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        decisionHandler(response.canShowMIMEType && routineNavigationAllowed(response.response.url) ? .allow : .cancel)
    }

    /// No popups, no new windows: the run page never opens anything else.
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? { nil }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping () -> Void) { completionHandler() }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping (Bool) -> Void) { completionHandler(false) }

    /// The page's own send button, after the prompt is in the box (the `q` parameter fills it).
    static let sendScript = """
    (function() {
      var button = document.getElementById('send-message-button');
      if (button && !button.disabled) { button.click(); return true; }
      return false;
    })();
    """
}
