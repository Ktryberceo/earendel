import Foundation

/// Earendel's language: Impostazioni › Generale › «Lingua / Language» (docs/i18n.md).
/// Italian is the source language: every text is written in Italian in the code, through `L("…")`,
/// and the English comes from Resources/en.lproj/Localizable.strings, keyed by the Italian text.
/// The language is fixed for the process; a change takes effect when Earendel starts again.
enum AppLanguage: String, CaseIterable {
    case it, en, system

    /// The popup's rows, in the order of `allCases`; the same in both languages on purpose, so the
    /// person can find their own language whatever the window shows.
    var title: String {
        switch self {
        case .system: return L("Come il Mac")
        case .it: return "Italiano"
        case .en: return "English"
        }
    }
}

enum L10n {
    static let key = "appLanguage"
    /// The chat's language before this setting existed (Generale › Lingua della chat, onboarding).
    static let legacyKey = "chatLocale"

    /// The person's choice; an install that picked a chat language before keeps it.
    static func choice(_ defaults: UserDefaults = .standard) -> AppLanguage {
        if let saved = defaults.string(forKey: key).flatMap(AppLanguage.init(rawValue:)) { return saved }
        switch defaults.string(forKey: legacyKey) {
        case "it-IT": return .it
        case "en-US": return .en
        default: return .system
        }
    }

    /// "it" or "en": the choice, or for «Come il Mac» the first of the Mac's languages that is
    /// Italian or English, English when neither is (a German or French Mac reads English).
    static func resolve(_ choice: AppLanguage, preferred: [String] = macLanguages()) -> String {
        switch choice {
        case .it: return "it"
        case .en: return "en"
        case .system:
            for tag in preferred {
                let code = tag.lowercased().prefix(2)
                if code == "it" || code == "en" { return String(code) }
            }
            return "en"
        }
    }

    /// The Mac's preferred languages, not this app's override (AppleLanguages in its own defaults).
    static func macLanguages() -> [String] {
        CFPreferencesCopyValue("AppleLanguages" as CFString, kCFPreferencesAnyApplication,
                               kCFPreferencesCurrentUser, kCFPreferencesAnyHost) as? [String] ?? Locale.preferredLanguages
    }

    /// The language of this process: "it" or "en". `EARENDEL_LANGUAGE` overrides it (checks).
    static var language: String = {
        if let forced = ProcessInfo.processInfo.environment["EARENDEL_LANGUAGE"], ["it", "en"].contains(forced) { return forced }
        return resolve(choice())
    }() {
        didSet { table = loadTable() }
    }

    static var isEnglish: Bool { language == "en" }

    /// A number with `digits` decimals in the app's language: "36,0" in Italian, "36.0" in English,
    /// whatever the Mac's region says.
    static func number(_ value: Double, digits: Int) -> String {
        let text = String(format: "%.\(digits)f", value)
        return englishNumbers ? text : text.replacingOccurrences(of: ".", with: ",")
    }

    /// A measured whole number for display. A host reading outside Int's range is unavailable.
    static func measuredInteger(_ rounded: Double, field: String) -> Int? {
        guard let value = Int(exactly: rounded) else {
            NSLog("Earendel: unavailable %@ measurement (%g)", field, rounded)
            return nil
        }
        return value
    }

    /// A percentage needs a consistent pair of counters.
    static func downloadPercent(done: Int64, total: Int64) -> Int? {
        guard total > 0 else { return nil }
        guard (0...total).contains(done) else {
            NSLog("Earendel: inconsistent download byte counters (%lld of %lld)", done, total)
            return nil
        }
        if done == total { return 100 }
        return min(99, Int(Double(done) / Double(total) * 100))
    }

    /// A file size in decimal units (as Finder counts), in the app's language: "5,4 GB" / "5.4 GB".
    static func size(_ bytes: Int64) -> String {
        let b = Double(bytes)
        if b >= 1e9 { return number(b / 1e9, digits: 1) + " GB" }
        if b >= 1e6 { return number(b / 1e6, digits: 0) + " MB" }
        if b >= 1e3 { return number(b / 1e3, digits: 0) + " KB" }
        return bytes == 1 ? L("1 byte") : L("\(bytes) byte")
    }

    /// "it-IT" or "en-US", for Open WebUI's `locale` and the formatters.
    static var chatLocale: String { isEnglish ? "en-US" : "it-IT" }
    static var locale: Locale { Locale(identifier: englishNumbers ? "en_US" : "it_IT") }

    /// Numbers, dates and sizes follow the words: English only when the English texts are there
    /// (a check without the table keeps the Italian it asserts, whatever the Mac's language).
    static var englishNumbers: Bool { isEnglish && !table.isEmpty }

    /// Saves the choice, and the chat's locale as before, and tells macOS which language this app
    /// uses for its own texts (open and save panels, standard menus) from the next start.
    static func save(_ choice: AppLanguage, defaults: UserDefaults = .standard) {
        defaults.set(choice.rawValue, forKey: key)
        defaults.set(resolve(choice) == "en" ? "en-US" : "it-IT", forKey: legacyKey)
        applyToSystem(choice, defaults: defaults)
    }

    static func applyToSystem(_ choice: AppLanguage, defaults: UserDefaults = .standard) {
        if choice == .system { defaults.removeObject(forKey: "AppleLanguages") }
        else { defaults.set([choice.rawValue], forKey: "AppleLanguages") }
    }

    /// At launch: AppKit's texts follow the choice, and the host learns the language.
    static func bootstrap(defaults: UserDefaults = .standard) {
        applyToSystem(choice(defaults), defaults: defaults)
        writeHostFile()
    }

    /// `~/Library/Application Support/Earendel/language`: "it" or "en", for the host's texts.
    /// `EARENDEL_SUPPORT_DIR` when set and no home is given (checks; the host reads the same variable,
    /// earendel-i18n `support_dir`).
    static func hostFile(home: URL? = nil) -> URL {
        if home == nil, let support = ProcessInfo.processInfo.environment["EARENDEL_SUPPORT_DIR"], !support.isEmpty {
            return URL(fileURLWithPath: support).appendingPathComponent("language")
        }
        return (home ?? FileManager.default.homeDirectoryForCurrentUser).appendingPathComponent("Library/Application Support/Earendel/language")
    }

    /// Under `EARENDEL_TEST_ISOLATION=1` (scripts/check.sh) the account's own support folder is never
    /// written, whatever HOME says: `homeDirectoryForCurrentUser` is the real home even when HOME is not.
    static func refused(_ url: URL) -> Bool {
        guard ProcessInfo.processInfo.environment["EARENDEL_TEST_ISOLATION"] == "1" else { return false }
        let real = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/Earendel")
        let path = url.standardizedFileURL.resolvingSymlinksInPath().path
        let own = real.standardizedFileURL.resolvingSymlinksInPath().path
        return path == own || path.hasPrefix(own + "/")
    }

    @discardableResult
    static func writeHostFile(_ value: String? = nil, home: URL? = nil) -> Bool {
        let url = hostFile(home: home)
        if refused(url) { return false }
        do {
            try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            try Data(((value ?? language) + "\n").utf8).write(to: url, options: .atomic)
            return true
        } catch { return false }
    }

    /// The English texts: `EARENDEL_L10N_DIR` (a folder holding Localizable.strings, for checks) or
    /// the app's en.lproj. Empty in Italian.
    static var table: [String: String] = loadTable()

    static func loadTable() -> [String: String] {
        guard isEnglish else { return [:] }
        let url: URL?
        if let dir = ProcessInfo.processInfo.environment["EARENDEL_L10N_DIR"] {
            url = URL(fileURLWithPath: dir).appendingPathComponent("Localizable.strings")
        } else {
            url = Bundle.main.url(forResource: "Localizable", withExtension: "strings", subdirectory: nil, localization: "en")
        }
        guard let url, let dictionary = NSDictionary(contentsOf: url) as? [String: String] else { return [:] }
        return dictionary
    }

    /// The chat page's English (Resources/en.lproj/Loader.strings) as a JSON object, in both
    /// languages: the page picks it only when the chat is English, which can happen before a restart.
    static func loaderTableJSON() -> String {
        let url = ProcessInfo.processInfo.environment["EARENDEL_L10N_DIR"].map { URL(fileURLWithPath: $0).appendingPathComponent("Loader.strings") }
            ?? Bundle.main.url(forResource: "Loader", withExtension: "strings", subdirectory: nil, localization: "en")
        guard let url, let table = NSDictionary(contentsOf: url) as? [String: String],
              let data = try? JSONSerialization.data(withJSONObject: table, options: [.sortedKeys]),
              let json = String(data: data, encoding: .utf8) else { return "{}" }
        // In a <script> nothing may close the tag.
        return json.replacingOccurrences(of: "</", with: "<\\/")
    }

    /// The text in this process's language: the English entry for `text.key`, its `%@` / `%1$@`
    /// filled with the interpolated values; the Italian text when Italian or when there is no entry.
    static func text(_ text: LocalText) -> String {
        guard isEnglish, let english = table[text.key] else { return text.italian }
        return fill(english, text.values)
    }

    static func fill(_ format: String, _ values: [String]) -> String {
        var result = ""
        var next = 0
        var index = format.startIndex
        while index < format.endIndex {
            let char = format[index]
            guard char == "%" else { result.append(char); index = format.index(after: index); continue }
            let rest = format[format.index(after: index)...]
            if rest.hasPrefix("%") { result.append("%"); index = format.index(index, offsetBy: 2); continue }
            if rest.hasPrefix("@") {
                result += next < values.count ? values[next] : ""
                next += 1
                index = format.index(index, offsetBy: 2)
                continue
            }
            let digits = rest.prefix { $0.isNumber }
            if !digits.isEmpty, rest.dropFirst(digits.count).hasPrefix("$@"), let position = Int(digits) {
                result += position >= 1 && position <= values.count ? values[position - 1] : ""
                index = format.index(index, offsetBy: 1 + digits.count + 2)
                continue
            }
            result.append(char)
            index = format.index(after: index)
        }
        return result
    }
}

/// A text written in Italian, with its interpolations kept apart: the key is the literal with
/// `%@` where each value goes (and `%%` for a literal %), the Italian is the text as Swift builds it.
struct LocalText: ExpressibleByStringInterpolation {
    var key: String
    var italian: String
    var values: [String]

    init(stringLiteral value: String) {
        key = value.replacingOccurrences(of: "%", with: "%%")
        italian = value
        values = []
    }

    init(stringInterpolation: Interpolation) {
        key = stringInterpolation.key
        italian = stringInterpolation.italian
        values = stringInterpolation.values
    }

    struct Interpolation: StringInterpolationProtocol {
        var key = ""
        var italian = ""
        var values: [String] = []

        init(literalCapacity: Int, interpolationCount: Int) {}

        mutating func appendLiteral(_ literal: String) {
            key += literal.replacingOccurrences(of: "%", with: "%%")
            italian += literal
        }

        mutating func appendInterpolation<T>(_ value: T) {
            let text = "\(value)"
            key += "%@"
            italian += text
            values.append(text)
        }
    }
}

/// A text the person reads, in Earendel's language. Write it in Italian: `L("Chiudi")`,
/// `L("Elimina «\(name)»?")`.
func L(_ text: LocalText) -> String { L10n.text(text) }

/// The same, for an Italian word with two meanings in English: the key is the text, then " #" and
/// the context (`L("Annulla", context: "undo")` looks up `Annulla #undo`).
func L(_ text: LocalText, context: String) -> String {
    var keyed = text
    keyed.key += " #" + context
    return L10n.text(keyed)
}

/// A level's name as the engine and the setup write it (engine catalog.rs `Role::label`,
/// setup prepare_models.rs `label`): «Arc Light», «Arc Heavy»… are names; «Immagini» and
/// «Documenti» are Italian words, shown in the app's language.
func engineLabel(_ label: String) -> String {
    switch label {
    case "Immagini": return L("Immagini")
    case "Documenti": return L("Documenti")
    default: return label
    }
}

/// A text of the engine's catalog (a model's description, a badge) in the app's language: the
/// catalog writes them in Italian, the app's English table has each one.
func catalogText(_ italian: String) -> String {
    if let match = italian.range(of: "^Contesto fino a ([0-9]+)K$", options: .regularExpression) {
        let number = String(italian[match]).replacingOccurrences(of: "Contesto fino a ", with: "").replacingOccurrences(of: "K", with: "") // i18n: keep (parses the catalog's Italian)
        return L("Contesto fino a \(number)K")
    }
    return L10n.text(LocalText(stringLiteral: italian))
}
