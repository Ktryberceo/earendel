import Foundation

/// The chat's composer sends what the person typed. WebKit takes its smart dashes and quotes from the
/// system («Use smart quotes and dashes», on by default) unless the app's own defaults say otherwise,
/// and they are read when the first web view is made: `--help` became `—help` and straight quotes
/// curly ones (live, 2026-11-26). Registered, not written, so nothing is stored in the person's
/// preferences. Spelling, text replacement and the rest stay as macOS has them.
enum ChatTyping {
    static let keys = ["WebAutomaticDashSubstitutionEnabled", "WebAutomaticQuoteSubstitutionEnabled"]

    /// Before any WKWebView exists (AppDelegate.main).
    static func typeAsWritten(_ defaults: UserDefaults = .standard) {
        defaults.register(defaults: Dictionary(uniqueKeysWithValues: keys.map { ($0, false) }))
    }
}
