# La presentazione: the first meeting with Arc

Once after the installation, when the chat first opens, Arc introduces itself and asks a few
things. Impostazioni › Generale › Presentazione › Rifai la presentazione shows it again, starting
from the saved answers.

## Steps

All questions are fixed text in `packaging/Onboarding.swift` (`OnboardingStep.question`), never
generated. Each step has its controls inside Arc's message, with Continua; Salta is always in the
bottom bar.

| Step | Control | Saved to |
|---|---|---|
| Name, and how Arc should call you | two fields (the name is required) | `EarendelPersonName` (Generale's name), `EarendelCallName`, memory |
| Accent | Aspetto's accents as dots, applied at once | Aspetto (`AppearanceSettings`) |
| Theme | Come il Mac, Chiaro, Scuro, applied at once | Aspetto (`EarendelAppearance`) |
| Window layout | Semplice, Sviluppo, Concentrato, drawn as small windows | the window's own state: `EarendelViewMode`, `EarendelSessionsHidden`, `EarendelRightColumn` (`LayoutPresets.swift`); applied after Salva; the same picker is Impostazioni › Aspetto › Finestra |
| Collega le tue app | first a yes or no to looking at the Mac, then a grid of the host's connectors | nothing: a tile opens the Connettori page (Keychain, consents) over the presentation |
| Language | Italiano, Inglese | `chatLocale` (Generale), memory |
| What you do and want from Earendel | up to 200 characters | `EarendelAbout`, memory |
| Projects folder | folder picker | `EarendelProjectsFolder` (where Progetti locali' import picker opens), memory |
| Voice (only when `Resources/voice/voice.json` exists) | Sì, No | `EarendelVoiceReadAloud`, `EarendelVoiceDictation`; Open WebUI's `ui.responseAutoPlayback`; Quick Entry's microphone |

The last step is an editable summary (Modifica on every line, then Salva).

## Rules

- **Salta saves nothing.** It puts back the saved accent and theme (they were only previewed) and
  records `EarendelOnboardingSeen` so the presentation does not come back by itself.
- **Salva** writes the settings, then the memory entries as confirmed (`POST /earendel/memory/entries`:
  the person typed them on purpose). One entry per subject, in the first person. The entry ids are
  kept in `EarendelOnboardingMemory`, so Rifai edits the same entries, writes again one the person
  deleted meanwhile, and removes one whose answer is now empty.
- **The model only greets.** The fixed line ("Piacere, Beppe. Quando vuoi, sono qui.") shows at
  once. If the Light model is already loaded (`/api/ps`), it is asked for one short line with only
  the name and the language, and that line replaces the fixed one if it comes in time and is clean.
  No model is loaded for this.

## Collega le tue app

Only after the person's yes, the app reads the names of the `.app` folders in /Applications,
/Applications/Utilities and ~/Applications, and whether git, gh and docker are installed (an
executable in Homebrew's, the Command Line Tools', Xcode's or Docker's folder). No file is opened, the
names stay in memory while the presentation is open, and nothing leaves the Mac. A connector is
suggested when a found name matches its id, a word of its title, or an alias (`ConnectorSuggestions`:
git, gh and GitHub Desktop for GitHub; Jira, Confluence and Sourcetree for Atlassian). The grid holds
only what `GET /earendel/connectors` lists; with no answer from the host it shows a line and no tiles.
The host's list itself looks for installed desktop apps (Blender, from ai/desktop-connectors), so it
is asked only after the answer, and its desktop rows (`"kind": "desktop"`) are shown only after a yes.
Continua goes on without connecting anything.

## Why native

The presentation is a native view over the chat (`OnboardingView.swift`), not a component inside
Open WebUI's page:

- it does not depend on the chat page being loaded, on Open WebUI's DOM or on its updates;
- it applies the accent and theme through Aspetto's own `applyEverywhere`, to the native views and
  the chat together;
- it uses the native folder picker and the host's memory routes with the app's own token;
- it is tested without the app (`OnboardingCheck.swift`, `tests/test_onboarding.py`).

It still reads as a conversation: Arc's avatar and messages on the left, your answers on the right.

## Live checks still to do

- Fresh install: the presentation appears over the chat after setup; on the second start it does not.
- The accent and theme change the sidebar and the chat at once; Salta restores them.
- After Salva, Impostazioni › Memoria shows the entries; Generale shows the name and language.
- Rifai from Generale: the answers come back; changing the name edits the memory entry.
- Voice: with the voice package, No hides Quick Entry's microphone and stops reading aloud.
