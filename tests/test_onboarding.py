"""La presentazione: the first meeting with Arc (packaging/Onboarding.swift, OnboardingView.swift,
OnboardingAppearance.swift). OnboardingCheck.swift drives it without the app and without a model:
the first launch shows it and the second does not, Salta saves nothing, the answers reach the
settings and the memory (a fake host answering like personal_memory.rs), Rifai edits the same
entries, the voice step only with the voice package, every layout sets its zones and stays after a
restart, the Mac is looked at only after a yes and the grid holds only the host's connectors. Set EARENDEL_ONBOARDING_RENDER to a directory
to also get PNGs of the steps. The wiring tests read the sources."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'
SOURCES = ('WindowChrome.swift', 'Palette.swift', 'SidebarControls.swift', 'Workspace.swift', 'Downloads.swift',
           'CloudModels.swift', 'WorkspaceViews.swift', 'CapabilitiesPage.swift', 'SettingsControls.swift', 'AgentsPanel.swift', 'Avatars.swift',
           'WorkspaceLocal.swift', 'MemoryPage.swift', 'ConnectorsPage.swift', 'SettingsSections.swift', 'AppearanceSettings.swift',
           'SettingsKit.swift', 'SettingsList.swift', 'QuickEntry.swift', 'LayoutPresets.swift', 'AppShortcuts.swift', 'ArcSettings.swift', 'ArcActivity.swift', 'TerminalFont.swift', 'SettingsArcPages.swift', 'VoicePreview.swift', 'Onboarding.swift', 'OnboardingApps.swift',
           'OnboardingView.swift', 'OnboardingAppearance.swift', 'EngineAddress.swift', 'L10n.swift', 'OnboardingCheck.swift')


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc not installed')
class Presentation(unittest.TestCase):
    def test_launches_skip_saving_memory_redo_and_voice(self):
        render = os.environ.get('EARENDEL_ONBOARDING_RENDER')
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'onboarding-check'
            built = subprocess.run(['swiftc', '-parse-as-library', '-target', 'arm64-apple-macosx13.0', '-o', str(binary),
                                    *[str(PACKAGING / name) for name in SOURCES], '-framework', 'Cocoa', '-framework', 'WebKit', '-framework', 'Carbon'],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            for language in ('it', 'en'):
                # Italian: every behaviour; English: every step's texts (OnboardingCheck.inEnglish).
                # Never the person's support folder (2026-11-26: a check rewrote the live `language` file).
                env = dict(os.environ, EARENDEL_LANGUAGE=language, EARENDEL_L10N_DIR=str(PACKAGING / 'en.lproj'),
                           EARENDEL_TEST_ISOLATION='1', EARENDEL_SUPPORT_DIR=str(Path(directory) / f'support-{language}'),
                           **({'EARENDEL_ONBOARDING_RENDER': render} if render else {}))
                ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=120, env=env)
                self.assertEqual(ran.returncode, 0, f'{language}: {ran.stderr}')
                self.assertEqual(ran.stdout.strip(), 'PASS', language)


class Wiring(unittest.TestCase):
    def setUp(self):
        self.window = (PACKAGING / 'EarendelWindow.swift').read_text()
        self.settings = (PACKAGING / 'SettingsWindow.swift').read_text()
        self.model = (PACKAGING / 'Onboarding.swift').read_text()

    def test_the_build_compiles_it(self):
        sources = re.findall(r'^\s+(packaging/\w+\.swift) \\$', (ROOT / 'scripts/build-mac-app.sh').read_text(), re.M)
        for name in ('LayoutPresets.swift', 'Onboarding.swift', 'OnboardingApps.swift', 'OnboardingView.swift',
                     'OnboardingAppearance.swift', 'AppearanceSettings.swift'):
            self.assertIn('packaging/' + name, sources)
        self.assertNotIn('packaging/OnboardingCheck.swift', sources)  # its own @main

    def test_shown_once_after_the_installation(self):
        # The chat opens only once setup is done; the presentation follows it while never seen.
        self.assertIn('startWorkspace(view)\n        // The first meeting with Arc', self.window)
        self.assertIn('if OnboardingStore.app().showAtLaunch() { startOnboarding() }', self.window)
        # Salta and Salva write the marker beside the data through the same store (not only macOS prefs).
        self.assertIn('let store = OnboardingStore.app()', self.window)

    def test_redo_from_generale(self):
        self.assertIn('settings.onRedoOnboarding = { [weak self] in self?.startOnboarding() }', self.window)
        self.assertIn('SettingsRow("redoOnboarding", control: redoOnboarding)', self.settings)
        self.assertIn('onRedoOnboarding?()', self.settings)

    def test_accent_and_theme_are_aspettos(self):
        appearance = (PACKAGING / 'OnboardingAppearance.swift').read_text()
        for use in ('AppearanceSettings(defaults)', 'AccentChoice.allCases', 'applyEverywhere(', 'chosen.save(defaults)'):
            self.assertIn(use, appearance)
        self.assertNotIn('EarendelAccent', self.model + (PACKAGING / 'OnboardingView.swift').read_text())

    def test_questions_are_written_by_the_app(self):
        # Every question is a fixed string; the model is asked only for the last line, and only
        # when it is already loaded.
        questions = self.model.split('var question: String {')[1].split('var label: String {')[0]
        self.assertEqual(len(re.findall(r'case \.\w+: return L\("[^"\\]+"\)', questions)), 10)
        self.assertEqual(self.model.count('api/chat'), 1)
        self.assertIn('guard loaded.contains(model) else { return finish(nil) }', self.model)

    def test_voice_is_honoured(self):
        self.assertIn('if OnboardingStore.dictation() { QuickEntryDictation.attach(to: quickEntry) }', self.window)
        self.assertIn('ui["responseAutoPlayback"] = on', self.window)
        self.assertIn('voice/voice.json', self.window)

    def test_the_projects_folder_opens_the_import_picker(self):
        developer = (PACKAGING / 'DeveloperWindow.swift').read_text()
        # Impostazioni › Sessioni (ai/settings-complete) names the same key the presentation writes.
        self.assertIn('UserDefaults.standard.string(forKey: SessionSettings.projectsFolderKey)', developer)
        self.assertIn('static let projectsFolderKey = "EarendelProjectsFolder"', (PACKAGING / 'ArcSettings.swift').read_text())
        self.assertIn('static let projectsFolderKey = "EarendelProjectsFolder"', self.model)

    def test_layout_uses_the_windows_own_state(self):
        presets = (PACKAGING / 'LayoutPresets.swift').read_text()
        self.assertIn('prefs.rightColumnOpen = panel', presets)
        self.assertIn('static let sessionsHiddenKey = "EarendelSessionsHidden"', presets)
        self.assertIn('forKey: "EarendelSessionsHidden"', self.window)  # the sidebar toggle's own key
        self.assertIn('view.onLayout = { [weak self] in self?.applyLayoutPreset() }', self.window)
        self.assertIn('settings.onLayout = { [weak self] _ in self?.applyLayoutPreset() }', self.window)
        self.assertIn('applyLayout(animated: true)', self.window.split('func applyLayoutPreset')[1][:200])
        settings = (PACKAGING / 'SettingsWindow.swift').read_text()
        self.assertIn('preset.save(self.defaults)', settings)
        self.assertIn('layoutPicker.select(LayoutPreset.current(defaults))', settings)

    def test_nothing_reaches_the_chat_while_shown(self):
        # final25 live: a click went through to the chat's suggestion.
        self.assertIn('view.cover(chat, in: root)', self.window)
        self.assertIn('return view.swallows(event, chat: chat) ? nil : event', self.window)
        self.assertIn('view.uncover(chat)', self.window)

    def test_the_previewed_look_reaches_the_window(self):
        # final25 live: colour and theme showed only after Salva (the observer read the saved look).
        self.assertIn('note.userInfo?["settings"] as? AppearanceSettings ?? AppearanceSettings(.standard)', self.window)
        self.assertIn('"settings": settings]', (PACKAGING / 'AppearanceSettings.swift').read_text())

    def test_apps_open_the_existing_connector_flow(self):
        # final26 (E-038): the tile's service, not the generic page.
        self.assertIn('self.onboardingConnectors.show(over: view, focus: id)', self.window)
        self.assertIn('"/earendel/connectors"', self.window.split('view.loadConnectors')[1][:300])
        apps = (PACKAGING / 'OnboardingApps.swift').read_text()
        # Names only: no file is opened or read, nothing goes out.
        for gone in ('contentsOf:', 'Data(contentsOf', 'URLSession', 'Process(', 'String(contentsOf'):
            self.assertNotIn(gone, apps)

    def test_the_presentations_name_renames_the_chat_account(self):
        # The chat account is named from macOS at the first start; the name written in la
        # presentazione renames it (Open WebUI's own profile route, its picture kept).
        block = self.window.split('view.onName = {', 1)[1][:900]
        self.assertIn('"/api/v1/auths/"', block)
        self.assertIn('"/api/v1/auths/update/profile"', block)
        self.assertIn('"profile_image_url"', block)

    def test_new_settings_are_exported(self):
        sections = (PACKAGING / 'SettingsSections.swift').read_text()
        for key in ('EarendelCallName', 'EarendelAbout', 'EarendelProjectsFolder', 'EarendelVoiceReadAloud', 'EarendelVoiceDictation'):
            self.assertIn(f'"{key}"', sections)
        self.assertNotIn('"EarendelOnboardingSeen"', sections)


if __name__ == '__main__':
    unittest.main()
