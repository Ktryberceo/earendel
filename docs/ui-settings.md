# Impostazioni: the design rules

One window (⌘,), one look. Every rule below is a component in `packaging/SettingsKit.swift`; a
section never sets a font, a colour or a spacing of its own. `SettingsCheck.swift` measures them.

## Structure

- **Sidebar** (232 pt): search field on top, then the sections with their icon; the open section
  shows its subsections indented below it. At the bottom, apart: Esporta…, Importa…, Ripristina i
  predefiniti (in red).
- **Breadcrumb** at the top of the page, below the title bar: `Impostazioni › Modelli › Nel cloud`.
  Earlier parts are links (quiet), the last one is the text colour.
- **Page**: title (22 pt semibold), one line of what the section is for (13 pt, quiet), then groups.
  Content is at most 640 pt wide, 32 pt from the edges.
- A subsection is either a group of the page (choosing it scrolls there) or, for the embedded
  pages (Nel cloud, Connettori, App collegate, Memoria), a page of its own under the breadcrumb.

## Groups and rows

- **Group**: a header in small caps (11 pt semibold, 1.2 kern, accent), an optional footnote below the
  card (12 pt quiet), the rows in a card (radius 10, 1 pt edge), separated by hairlines inset 16 pt.
  24 pt between groups.
- **Row**: at least 44 pt high, 16 pt inside left and right, 10 pt top and bottom. Left: title (13 pt
  medium, text colour) and an optional one-sentence description (12 pt, quiet, wraps). Right: one
  control, vertically centred, 16 pt from the text. Rows have an id: search lands on it and the row
  flashes in the selection colour.
- **Controls** (`SettingsControl`): on/off is a switch, never a checkbox; a choice is a pop-up menu;
  text is a 220 pt field (72 pt for short codes); an action is a rounded button. Primary buttons are
  the accent; dangerous ones are red text and always ask first (`SettingsConfirm`: a sheet with the
  consequence in one sentence and the red button named for what it does).
- **States**: an empty or error state is a row with an icon (`info.circle` quiet, or
  `exclamationmark.triangle` orange) and one sentence that says what to do. Messages after an action
  appear as the row's description, not as alerts.

## Search (⌘F or ⌘K)

Every row is in `settingsIndex` (SettingsSections.swift) with keywords. Words match title,
description, keywords and section, without accents or case; every word must match. Results replace
the section list (title, and `Sezione › Sottosezione` below it); Invio opens the first.

## Colours

Earendel's palette, light and dark (`SettingsPalette`, from Palette.swift): page `paper`/`night`,
card white/`#0f2236`, text `night`/`paper`, quiet `#3f4f5c`/`#b7cbd6`, accent petrol `#1f5f7a`/Ice
`#c7e6f3`, selection the logo's Ice wash, danger `#b3261e`/`#ff8a80`. Text pairs are AA (≥ 4.5:1),
checked in both appearances.

## Export, import, reset

Esporta writes a JSON of the app's own preferences (a fixed list of keys: avatars except the image,
language, notifications, view, panels, filters, shortcuts, sessions, workspace, voice, the project
engine) and, as `arc`, the host's choices of `arc-settings.json`. Never keys, tokens or cloud
secrets; the terminal's variables refuse names that look like secrets. Importa reads only the listed
keys with the right type (and `arc` with the host's own checks) and says how many it applied.
Ripristina asks first, then removes those keys, empties `arc-settings.json` and the engine choice.

## Where each setting acts

App choices live in UserDefaults; the host's in `~/Library/Application Support/Earendel/arc-settings.json`
(`packaging/ArcSettings.swift` writes only what differs from today; `host/crates/host/src/arc_settings.rs`
reads it with the same ranges; the chat's filter `scripts/context_budget.py` reads the chat's two).
A missing key is today's behaviour.

| Page | Setting | Acts in |
|---|---|---|
| Notifiche | main switch, five kinds, Prova notifica | `ArcActivityWatcher` (EarendelWindow.swift): jobs by result, sessions waiting for an answer, connector writes waiting for a yes, models ready |
| Scorciatoie | every menu key, dictation key, Ripristina tutte | `AppShortcuts.apply` on the main menu; Quick Entry's panel (dictation) |
| Chat | personality, time zone | chat filter (`arc_system`), job context (`today_and_person`), file answers |
| Sessioni | auto-archive, archived list, projects folder | `autoArchive` in refreshSessions; Open WebUI archive toggle; DeveloperWindow's import panel |
| Spazio di lavoro | work folder, repository search, terminal variables | ProjectPanel's shell; `WorkspaceSettings.repositories` → DeveloperWindow import |
| Sicurezza | approval wait, Oscura i segreti | connectors.rs `pending_ttl` (never above 30 min); engine `cloud/redact.rs` before a cloud request |
| Modelli › Riserva e aiutanti | reserve model, helpers | engine `cloud.json` `fallback_model`; `tl.parallel` capped in runtime_env.rs |
| Avanzate › Limiti di Arc | steps, retries, file read, command output | `construct_job` (`init_tool_loop`, `ToolsConfig`) |
| Voce | dictation on/off, language, max length, read aloud, voice | QuickEntryDictation; Open WebUI user settings (`responseAutoPlayback`, `audio.tts.voice`) |
