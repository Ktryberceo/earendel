import Cocoa

/// The list grammar of Impostazioni's catalog pages (Fornitori › Arc and Account): groups with a
/// symbol and a title, rows without a card, short coloured badges under a row's description.
/// SettingsGroup(style: .list) and SettingsRow(below:) use these; rules: docs/ui-settings.md.

/// What a badge says about its row: good (it fits), bad (it does not), accent (recommended),
/// neutral (a fact).
enum SettingsTone { case good, bad, accent, neutral }

extension SettingsPalette {
    /// Green for «Ci sta», readable on the page in both appearances (AA on the badge's tint).
    static let good = EarendelPalette.dynamic(light: 0x1d6b35, dark: 0x7ed492)

    static func tone(_ tone: SettingsTone) -> NSColor {
        switch tone {
        case .good: return good
        case .bad: return danger
        case .accent: return accent
        case .neutral: return quiet
        }
    }
}

/// A short label in a rounded tint of its colour, an optional symbol before it.
final class SettingsBadge: NSView {
    let tone: SettingsTone
    let label: NSTextField

    init(_ text: String, tone: SettingsTone = .neutral, symbol: String? = nil) {
        self.tone = tone
        label = SettingsText.label(text, font: .systemFont(ofSize: 11, weight: .medium), color: SettingsPalette.tone(tone))
        super.init(frame: .zero)
        wantsLayer = true
        translatesAutoresizingMaskIntoConstraints = false
        let parts = NSStackView()
        parts.spacing = 4
        parts.translatesAutoresizingMaskIntoConstraints = false
        if let symbol, let image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil) {
            let mark = NSImageView(image: image)
            mark.symbolConfiguration = .init(pointSize: 10, weight: .semibold)
            mark.contentTintColor = SettingsPalette.tone(tone)
            parts.addArrangedSubview(mark)
        }
        parts.addArrangedSubview(label)
        addSubview(parts)
        NSLayoutConstraint.activate([
            parts.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 7),
            parts.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -7),
            parts.topAnchor.constraint(equalTo: topAnchor, constant: 3),
            parts.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -3),
        ])
        setContentHuggingPriority(.required, for: .horizontal)
        setAccessibilityElement(true)
        setAccessibilityRole(.staticText)
        setAccessibilityLabel(text)
    }

    required init?(coder: NSCoder) { nil }

    var text: String { label.stringValue }

    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() {
        effectiveAppearance.performAsCurrentDrawingAppearance {
            layer?.backgroundColor = (tone == .neutral ? SettingsControlPalette.fill : SettingsPalette.tone(tone).withAlphaComponent(0.13)).cgColor
            layer?.cornerRadius = 5
        }
    }

    /// Badges side by side, for a row's `below`.
    static func row(_ badges: [SettingsBadge]) -> NSStackView {
        // The room left goes to a spacer, never to a badge.
        let spacer = NSView()
        spacer.setContentHuggingPriority(.init(1), for: .horizontal)
        let line = NSStackView(views: badges + [spacer])
        line.spacing = 6
        line.alignment = .centerY
        line.setHuggingPriority(.required, for: .horizontal)
        return line
    }
}
