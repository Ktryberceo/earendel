# Meeting Arc for the first time

When the chat first opens, the app can show a native introduction. Settings → General can replay it using saved answers. The app checks both its preferences and an `onboarding-seen` marker in the support folder, so losing preferences alone does not replay the introduction. [Flow and storage](../packaging/Onboarding.swift)

| Step | What the person chooses |
| --- | --- |
| Name | A name and an optional preferred form of address |
| Appearance | Accent, theme and a window layout preset |
| Connected apps | Whether to inspect installed names and suggest connectors |
| Language | English or Italian |
| About | A short description, limited to 200 characters |
| Projects | A folder to use as the starting point when choosing a project |
| Voice | Read-aloud and dictation preferences when the voice step is available |
| Summary | Review the answers, edit them and save |

The questions and controls are defined by the app. Previewing an accent or theme applies it immediately. Skipping restores the saved appearance and marks the introduction as seen. Saving writes the selected preferences and updates the corresponding personal-memory entries. Replaying the introduction can update an existing entry, recreate a deleted one or remove one for a cleared answer. An unchanged voice answer preserves separately configured read-aloud and dictation settings. [Native presentation](../packaging/OnboardingView.swift) · [Appearance](../packaging/OnboardingAppearance.swift)

With consent, the app reads installed application names and looks for the git, gh and Docker executables. The connector list comes from the host. Selecting a suggestion opens the normal connector configuration flow. [Connector suggestions](../packaging/OnboardingApps.swift)

The final greeting has a built-in fallback. An already loaded model can supply a short greeting without holding up completion of the introduction. The [onboarding checks](../packaging/OnboardingCheck.swift) exercise the flow independently of first-time engine setup.
