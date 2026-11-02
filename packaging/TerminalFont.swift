import Cocoa
import CoreText

/// The project panel's terminal font (Impostazioni › Spazio di lavoro › Terminale › Carattere del
/// terminale). Live on final25 a zsh theme drew its prompt with Powerline and Nerd Font glyphs and
/// the terminal showed "?": SF Mono has none of them. The app carries JetBrains Mono Nerd Font Mono
/// (packaging/fonts, OFL 1.1), registered for its own process only; the person may pick any Nerd Font
/// installed on the Mac, or a plain monospaced one. Whatever is chosen, a glyph it lacks is drawn
/// from the Nerd Font (a cascade list), so the prompt's symbols always show.
enum TerminalFont {
    static let key = "EarendelTerminalFont"
    static let changed = Notification.Name("EarendelTerminalFontChanged")
    static let bundledFamily = "JetBrainsMono Nerd Font Mono"
    static let size: CGFloat = 12
    /// A prompt the way a Powerline theme draws it: folder, git branch, arrows (U+E0B0, U+E0A0, …).
    static let samplePrompt = L("\u{F07C} ~/progetto \u{E0B0} \u{E0A0} main \u{E0B0} \u{276F} ls")
    /// Private-use glyphs a Nerd Font has and a plain one lacks: the prompt's arrows and branch.
    static let promptGlyphs = "\u{E0B0}\u{E0A0}\u{F07C}"

    private static var registered = false

    /// Registers the bundled faces for this process (once). True when the family is available.
    @discardableResult
    static func registerBundled(folder: URL? = Bundle.main.resourceURL?.appendingPathComponent("fonts")) -> Bool {
        if !registered, let folder,
           let files = try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil) {
            for file in files where file.pathExtension.lowercased() == "ttf" {
                CTFontManagerRegisterFontsForURL(file as CFURL, .process, nil)
            }
            registered = true
        }
        return NSFont(name: "JetBrainsMonoNFM-Regular", size: size) != nil
    }

    /// The families to choose from: the bundled Nerd Font, the Nerd Fonts installed on the Mac (their
    /// monospaced "Mono" families first), then the plain monospaced fonts macOS has.
    static func choices(installed: [String] = NSFontManager.shared.availableFontFamilies) -> [String] {
        let nerd = installed.filter { $0.localizedCaseInsensitiveContains("Nerd Font") && $0 != bundledFamily }
            .sorted { a, b in
                let (ma, mb) = (a.hasSuffix("Mono"), b.hasSuffix("Mono"))
                return ma != mb ? ma : a.localizedStandardCompare(b) == .orderedAscending
            }
        let plain = ["SF Mono", "Menlo", "Monaco"].filter { installed.contains($0) || $0 == "SF Mono" }
        return [bundledFamily] + nerd + plain
    }

    /// The saved family, else the bundled one.
    static func chosen(_ defaults: UserDefaults = .standard) -> String {
        defaults.string(forKey: key).flatMap { $0.isEmpty ? nil : $0 } ?? bundledFamily
    }

    static func choose(_ family: String, _ defaults: UserDefaults = .standard) {
        defaults.set(family == bundledFamily ? nil : family, forKey: key)
        NotificationCenter.default.post(name: changed, object: nil)
    }

    /// The font of `family` (SF Mono through the system's monospaced font), falling back to the
    /// bundled Nerd Font, then to any installed Nerd Font, for the glyphs it lacks.
    static func font(_ family: String = chosen(), weight: NSFont.Weight = .regular, size: CGFloat = size) -> NSFont {
        registerBundled()
        let bold = weight >= .semibold
        var base: NSFont?
        if family == "SF Mono" {
            base = .monospacedSystemFont(ofSize: size, weight: weight)
        } else {
            base = NSFontManager.shared.font(withFamily: family, traits: bold ? .boldFontMask : [], weight: bold ? 9 : 5, size: size)
        }
        let primary = base ?? NSFont(name: bold ? "JetBrainsMonoNFM-Bold" : "JetBrainsMonoNFM-Regular", size: size)
            ?? .monospacedSystemFont(ofSize: size, weight: weight)
        let fallbacks = ([bundledFamily] + NSFontManager.shared.availableFontFamilies.filter { $0.localizedCaseInsensitiveContains("Nerd Font") })
            .filter { $0 != primary.familyName }
            .map { NSFontDescriptor(fontAttributes: [.family: $0]) }
        let descriptor = primary.fontDescriptor.addingAttributes([.cascadeList: fallbacks])
        return NSFont(descriptor: descriptor, size: size) ?? primary
    }

    /// True when `font` itself (not a fallback) draws every character of `text`.
    static func covers(_ font: NSFont, _ text: String) -> Bool {
        let units = Array(text.utf16)
        var glyphs = [CGGlyph](repeating: 0, count: units.count)
        return CTFontGetGlyphsForCharacters(font as CTFont, units, &glyphs, units.count)
    }

    /// True when `font` draws `text` with its cascade list included (what the terminal shows).
    static func draws(_ font: NSFont, _ text: String) -> Bool {
        let string = text as NSString
        var index = 0
        while index < string.length {
            let range = string.rangeOfComposedCharacterSequence(at: index)
            let piece = string.substring(with: range)
            let used = CTFontCreateForString(font as CTFont, piece as CFString, CFRange(location: 0, length: (piece as NSString).length))
            if !covers(used as NSFont, piece) { return false }
            index = NSMaxRange(range)
        }
        return true
    }
}

/// The preview beside the choice: the sample prompt in the terminal's colours and the chosen font.
final class TerminalFontPreview: NSView {
    var family: String = TerminalFont.chosen() { didSet { needsDisplay = true; setAccessibilityLabel(L("Anteprima del prompt in \(family)")) } }

    override init(frame: NSRect) {
        super.init(frame: frame)
        translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([widthAnchor.constraint(equalToConstant: 260), heightAnchor.constraint(equalToConstant: 30)])
        setAccessibilityElement(true)
        setAccessibilityRole(.image)
        setAccessibilityLabel(L("Anteprima del prompt in \(family)"))
    }

    required init?(coder: NSCoder) { nil }

    override func draw(_ dirtyRect: NSRect) {
        let shape = NSBezierPath(roundedRect: bounds, xRadius: 6, yRadius: 6)
        EarendelPalette.night.setFill()
        shape.fill()
        let text = NSAttributedString(string: TerminalFont.samplePrompt, attributes: [.font: TerminalFont.font(family), .foregroundColor: EarendelPalette.paper])
        text.draw(at: NSPoint(x: 10, y: (bounds.height - text.size().height) / 2))
    }
}
