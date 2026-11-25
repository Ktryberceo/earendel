# Impostazioni: the design rules

One window (⌘,), one look. Every rule below is a component in `packaging/SettingsKit.swift`; a
section never sets a font, a colour or a spacing of its own. `SettingsCheck.swift` measures them.

## Structure

- **Window**: as large as the work window less 50 pt on each side (the screen's size less the same
  margin when it opens alone), at least 1100 × 760 pt, never more than the screen; it opens centred
  over the work window and cannot be resized by hand (`SettingsWindowController.size`). It opens
  with the cursor in the search field. ⌘W and the ✕ at the top right close it, not the chat behind.
- **Sidebar** (232 pt): search field on top, then the sections with their icon; the open section
  shows its subsections indented below it. At the bottom, apart: Esporta…, Importa…, Ripristina i
  predefiniti (in red). Esporta and Importa are a full row each, 10 pt apart, Ripristina 18 pt
  below them.
- **Breadcrumb** at the top of the page, below the title bar: `Impostazioni › Modelli › Nel cloud`.
  Earlier parts are links (quiet), the last one is the text colour.
- **Page**: title (22 pt semibold), one line of what the section is for (13 pt, quiet), then groups.
  Content is a centred column at most 860 pt wide (`SettingsStyle.contentWidth`), at least 32 pt
  from the edges; the breadcrumb starts where the column does.
- **One page per subsection**, never a long page of several groups. A section's page is written as
  groups, one per subsection; `SettingsPageView.split` makes a page of each (a slot filled later,
  such as the archived sessions, counts when its first view is a group or its identifier names the
  subsection). The subsection's name is the page title, the group's footnote becomes the line
  under it, and the group header is not repeated. The embedded pages (Nel cloud, Connettori, App
  collegate, Memoria) are pages of their own too.

## Groups and rows

- **Provider cards** (Fornitori, t3code proposal 2026-11-23): `SettingsProviderCard` in a card group,
  one per provider: its icon (`ProviderIcon`: the official logos of OpenAI, also ChatGPT, and Anthropic, unmodified, since
  2026-11-25 by founder decision, sources in `packaging/provider-icons/SOURCES.md`; xAI a monogram until an
  official file is recorded there), its name, a
  chip for how it is reached (piano, chiave API), one line of state and one action (a switch or a
  button) beside a chevron; the chevron opens the provider's rows under its name. `SettingsRow`
  takes `image:` for such an icon.
- **List groups** (Modelli › Sul Mac and Nel cloud, the catalog pages): `SettingsGroup(style: .list)`,
  a symbol and a title (14 pt semibold, text colour), an optional tag (a count, a version) and one
  action at the right of the title, the note under the title; the rows have no card and no
  hairlines and their words line up with the group's symbol. A row may carry a badge beside its
  title (`accessory`: Consigliato, Collegato) and a line of badges under its description (`below`,
  `SettingsBadge`): green when it fits this Mac, red when it does not, quiet for facts. One action
  at the right; a download says its size (`Scarica · 17,3 GB`). The page title is not shown: the
  breadcrumb names it. 32 pt between groups.

- **Group**: a header in small caps (11 pt semibold, 1.2 kern, accent), an optional footnote below the
  card (12 pt quiet), the rows in a card (radius 10, 1 pt edge), separated by hairlines inset 16 pt.
  24 pt between groups.
- **Row**: at least 44 pt high, 16 pt inside left and right, 10 pt top and bottom. Left: title (13 pt
  medium, text colour) and an optional one-sentence description (12 pt, quiet, wraps). Right: one
  control, vertically centred, in a fixed 240 pt column: the words of every row stop 16 pt before
  it and wrap there, whatever the control's width. A setting with two parts (Quick Entry: on/off,
  then the combination) is two rows, never a control with its own label. Rows have an id: search lands on it and the row
  flashes in the selection colour.
- **Controls** (`SettingsControl`), Impostazioni's own, never macOS's look: on/off is a
  `SettingsSwitch` (a pill in the accent's fill), never a checkbox; two to four short choices are
  `SettingsPills`; a longer choice is a `SettingsPopUp` (a pill with a chevron; the list that opens is
  the system menu); text is a `SettingsField` (own fill, the accent's edge while typing), 220 pt
  (72 pt for short codes); an action is a `SettingsButton` pill. The pop-up and the pills are
  subclasses of AppKit's, drawn by us, so keyboard, menus and accessibility stay the system's; the
  switch is its own control (Space toggles). Every one draws a 2 pt focus ring in the accent.
  SettingsCheck fails on any native-looking control on a page. Also own: `SettingsNumberField`
  (a whole number with − and +), `SettingsTextArea` (several lines, monospaced: the terminal's
  variables), `SettingsLabeledSwitch` (a small switch with its words, for lists of things to allow:
  a connector's tools), `SettingsSecureField` (a token) and the `.link` button role (the accent's
  text, no pill). They live in `SettingsControls.swift`, which needs only Palette, SidebarControls
  and CapabilitiesPage, so the pages embedded in Impostazioni use them too: Connettori, Memoria
  and App collegate have no macOS control left (their "Torna alla conversazione", hidden in
  Impostazioni, and the system alerts they open stay macOS's). Primary buttons are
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
secrets, and never the terminal's variables (a file from elsewhere must not choose what the shell
runs); those refuse names that look like secrets or make the shell run code (DYLD_*, ZDOTDIR, EDITOR…). Importa reads only the listed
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
| Sicurezza | command approval (Mai / Solo rischiosi / Sempre), commands always allowed, approval wait, Oscura i segreti | sandbox `command_risk.rs` classifies; host `command_approval.rs` keeps the requests (`/earendel/commands`); job `tool_loop` run_command and chat `sandbox.rs` wait; the work window's card (Nega is the default); connectors.rs `pending_ttl` (never above 30 min); engine `cloud/redact.rs` before a cloud request |
| Modelli › Sotto-agenti e Riserva | reserve model, subagents | engine `cloud.json` `fallback_model`; `tl.parallel` capped in runtime_env.rs |
| Avanzate › Limiti di Arc | steps, retries, file read, command output | `construct_job` (`init_tool_loop`, `ToolsConfig`) |
| Voce | dictation on/off, language, max length, read aloud, voice | QuickEntryDictation; Open WebUI user settings (`responseAutoPlayback`, `audio.tts.voice`) |

## Aspetto: the theme rules

Impostazioni › Aspetto (`packaging/AppearanceSettings.swift`, the page in `SettingsWindow.swift`,
the preview `AppearancePreview` in `SettingsKit.swift`; checked by `AppearanceCheck.swift`). Every
choice is saved at once in UserDefaults and applied at once, to the app and to the open chat.

| Choice | Values (default first) | Key |
|---|---|---|
| Chiaro o scuro | Scuro, Chiaro, Sistema (pills above the gallery) | `EarendelAppearance` (also View › Aspetto) |
| Tema | A gallery of 11 cards (`ThemeGallery`, four to a row), each a small window in the theme, its name and one line: Earendel (default), Notte, Carta, Ardesia, Catppuccin, Solarized, Everforest, Nord, Rosé Pine, Tokyo Night, One | `EarendelTheme` |
| Colore d'accento | Earendel, Indaco, Salvia, Prugna, Grafite | `EarendelAccent` |
| Carattere dell'interfaccia | SF Pro, SF Pro Rounded, New York, Avenir Next, Charter (all with macOS) | `EarendelInterfaceFont` |
| Scala dell'interfaccia | 100 %; 90, 110, 125, 150, 175 (⌘+, ⌘−, ⌘0 in View) | `EarendelInterfaceScale` |
| Testo della chat | 100 %; 85, 115, 130, 150 (messages only, on top of the scale) | `EarendelChatTextSize` |
| Interlinea della chat | Normale 1.75, Stretta 1.5, Ariosa 2.0 | `EarendelLineSpacing` |
| Carattere del codice | SF Mono, Menlo, Monaco, Courier New | `EarendelCodeFont` |
| Dimensione del codice | 14 pt; 12, 13, 15, 16, 18 | `EarendelCodeSize` |
| Densità | Comoda, Compatta | `EarendelDensity` |
| Larghezza dei messaggi | Media 58 rem (Open WebUI's), Stretta 44 rem, Piena | `EarendelChatWidth` |
| Mostra il ragionamento aperto | off | `EarendelReasoningOpen` |
| Chiamate degli strumenti | Tecnica (Open WebUI's input and output), Prodotto (only the line of what Arc used) | `EarendelToolView` |
| Diff dei file | Aperti, Chiusi (name and +N −M), Nascosti (the "N file cambiati" card stays) | `EarendelDiffView` |
| Riduci le animazioni | off (the Mac's Reduce motion counts too) | `EarendelReduceMotion` |

The defaults are the look Earendel had before the section existed. Esporta, Importa and Ripristina
carry every key (`SettingsArchive.keys`).

**Accents.** Each has a light value (a dark tone, for light surfaces) and a dark one (a pale wash,
for dark surfaces), plus a fill for filled buttons with Paper or Night text. Earendel's is the logo's
(petrol `#1f5f7a` / Ice `#c7e6f3`, fill Night / Ice). Every accent is AA (≥ 4.5:1) on every light
(`#ffffff #f5f5f7 #ececee #f2f5f7`) and dark (`#171717 #1c1c1e #262626 #081321 #0f2236`) surface,
and its fill text is AA too: the check measures all of them. A new accent goes in `AccentChoice`
(Palette.swift) and must pass the same check. No custom colours.

**Themes.** `ThemeChoice` (Palette.swift) holds, for light and dark, the chat's page and side, the
native pages' panel and card, text, quiet text, accent and the text on an accent fill. The free
palettes keep their upstream colours, from repositories with a licence file: Catppuccin, Solarized,
Everforest, Rosé Pine, One (MIT), Nord (MIT), Tokyo Night (Apache-2.0); Gruvbox was left out (its
licence is only a line in the README). Where an upstream text, quiet or accent colour was under AA on
its theme's surfaces, it was moved toward the text colour just enough to pass (Solarized's blue,
Tokyo Night Day, Everforest light, and a few quiet greys). "Earendel" in the accent menu reads "Del
tema" on another theme: the theme's own accent. A chosen accent is used only where it is AA on all
of the theme's surfaces, otherwise the theme's own stays (`EarendelLook.resolve`). On a theme other
than Earendel's the chat gets Open WebUI's whole grey scale (`--color-white`, `--color-gray-50…950`,
its own variables) from the theme, page to text, and chat.css's `--earendel-page`. The native pages
(`CapabilitiesPalette`, so Impostazioni too) take the theme's panel, card, text and quiet text. The
sessions sidebar takes the theme's side as its fill, its text and quiet text, and a wash of its
accent for the selected session (`SidebarPalette`); on Earendel's theme it keeps macOS's sidebar
material and system text, the look it had. The terminal at the bottom follows `EarendelPalette.page`.

**Native.** `EarendelLook` (Palette.swift) holds what the native views read while drawing:
`EarendelPalette.accent` and `.fill` resolve to the chosen accent at draw time; the sessions sidebar
takes `EarendelLook.font` (the interface font, scaled by the interface scale) and `rowPadding` (8 comoda,
4 compatta); pulsing dots and the sidebar's slide stop when `EarendelLook.reducesMotion`. A change
calls `applyEverywhere`: it sets `EarendelLook`, `NSApp.appearance` (the work window sets its own),
redraws every view, then posts `EarendelLook.changed`; the sidebar rebuilds its rows.

**Chat.** The app never changes Open WebUI's bundle. `AppearanceSettings.pageScript` puts one
`<style id="earendel-appearance">` in the page, at document start (the workspace script, so every
load and reload has it) and again after every change (evaluated in the open page, no reload). It
sets chat.css's own variables with `!important` (`--earendel-accent`, `--earendel-fill`,
`--earendel-on-fill`; `html.dark:root` is more specific, so each theme keeps its value) and adds
`--earendel-font`, `--earendel-mono`, `--earendel-code-size`, `--earendel-line`,
`--earendel-chat-width`, used by a few rules on Open WebUI's classes: `.markdown-prose` line height, `pre`/`code`/`.cm-editor` font, `.max-w-[58rem]` (the message
column). Compatta, reduced motion and a chat text other than 100 % (`#messages-container`'s prose and the
person's own text, in rem) add their rules only when chosen. The interface scale is not CSS: it is
the web view's `pageZoom`, set when the view is made and on every change, so the whole page scales
as one, as ⌘+ does in a browser. Reduced motion ends
animations at once (`.01ms`, their end events still fire) and turns transitions off (`0s`): a tiny
transition duration would make every later style change animate, this sheet's own included. Tool
calls and diff cards are drawn or marked by loader.js: the script sets `data-earendel-tools`
(`technical`/`product`) and `data-earendel-diffs` (`open`/`closed`/`hidden`) on `<html>` and sends
the `earendel-appearance` event. loader.js marks Open WebUI's tool box (the `rounded-2xl space-y-2`
that holds `.tool-call-body` or the input rows) as `.earendel-tool-detail`, hidden in Prodotto; a
new diff card opens or not by the attribute, and on the event every card the person has not opened
or closed follows the new choice. The theme: the page follows the window (`prefers-color-scheme`), and the script keeps Open WebUI's
`dark` class on it when the window changes, without a reload. The reasoning choice is Open WebUI's
own "expand details" setting, saved through its route `/api/v1/users/user/settings/update` when
that choice changes, then the page reloads once.

**What stays fixed.** Impostazioni keeps the system font, its sizes and spacings (this document's
rules above), whatever the type and density chosen: the window that changes the look must stay
readable; it does take the theme's colours. Also fixed: the title bar, the menus, macOS's own
panels and sheets, the status colours (green, orange, red), the danger and warning reds of Impostazioni,
and the setup screen.
