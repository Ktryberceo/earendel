import Cocoa

/// The presentation's colour and theme are Impostazioni › Aspetto's own (AppearanceSettings.swift):
/// the same accents, the same keys, the same way of applying them everywhere. Nothing of its own.
extension OnboardingLook {
    static func app(_ defaults: UserDefaults = .standard) -> OnboardingLook {
        let saved = AppearanceSettings(defaults)
        func settings(_ accent: String, _ theme: OnboardingTheme) -> AppearanceSettings {
            var settings = AppearanceSettings(defaults)
            settings.accent = AccentChoice(rawValue: accent) ?? settings.accent
            settings.theme = Appearance(rawValue: theme.rawValue) ?? settings.theme
            return settings
        }
        return OnboardingLook(
            accents: AccentChoice.allCases.map { OnboardingAccent(id: $0.rawValue, title: $0.title, light: $0.light, dark: $0.dark) },
            accent: saved.accent.rawValue,
            theme: OnboardingTheme(rawValue: saved.theme.rawValue) ?? .dark,
            preview: { accent, theme in applyEverywhere(settings(accent, theme), syncReasoning: false) },
            restore: { applyEverywhere(AppearanceSettings(defaults), syncReasoning: false) },
            save: { accent, theme in
                let chosen = settings(accent, theme)
                chosen.save(defaults)
                applyEverywhere(chosen, syncReasoning: false)
            })
    }
}
