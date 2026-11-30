# Settings

Open Settings with Command-comma. The window remembers the last section. Its sidebar lists the sections and subsections, with a search field for finding individual settings. Multiple subsections of a section can each have a page. The [section definitions](../packaging/SettingsSections.swift) contain the titles, order, search entries and destinations shared with the app menu.

| To change or inspect | Where to look |
| --- | --- |
| App language, user and Arc avatars, Quick Entry, introduction | General |
| Theme, accent, fonts, density, motion and layout | Appearance |
| Provider configuration and model choices | Providers and Models |
| Local projects and workspace preferences | Projects and Workspace |
| Connected services and approved external clients | Connections |
| Personal memory and backups | Memory and backup |
| Backend verification and runtime diagnostic export | Diagnostics |

## Controls and behavior

[SettingsWindow.swift](../packaging/SettingsWindow.swift) handles navigation, searching and actions. [SettingsKit.swift](../packaging/SettingsKit.swift) defines reusable page, group and row styles. [AppearanceSettings.swift](../packaging/AppearanceSettings.swift) connects appearance preferences to the native window and the chat. Provider controls and local model rows can show setup actions when a provider or model is unavailable.

Open is the default when no terminal level is saved. Arc runs commands with the permissions of the macOS account. Select Protected to restrict commands to the sandbox, or Ask to request approval when a command needs wider access. An existing explicit choice is preserved. The [native settings](../packaging/ArcSettings.swift) and [host settings](../host/crates/host/src/arc_settings.rs) define how saved choices and missing values are interpreted.

## Export, import and reset

The settings archive uses an explicit list of preference keys and expected types. Settings export and import concern preferences. Credentials, avatar image files, projects and chat histories have different storage. Use the dedicated backup controls for user data. See [SettingsArchive](../packaging/SettingsSections.swift) for the exact allowlist and [SettingsCheck](../packaging/SettingsCheck.swift) for navigation, hooks and layout checks.

## Adding a setting

Use the existing section and subsection identifiers to place the control. Add a corresponding search entry when the setting needs to be discoverable from the sidebar. Command-F and Command-K focus search. Pressing Return opens the first matching result. Navigation hooks in the window connect embedded pages and native actions such as verification, backup and diagnostic export.

Use the shared group, row and control styles so the label, secondary text and associated control stay readable in both appearances. Where a preference is exported, declare its key and expected type in the settings archive. Add keys for translated native and chat UI text in the appropriate tables. [Window navigation](../packaging/SettingsWindow.swift) · [Shared controls](../packaging/SettingsControls.swift) · [Languages](i18n.md)
