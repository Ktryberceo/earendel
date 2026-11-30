"""The work window's layout (2026-11-01): session tabs in the title bar, draggable column edges, the
project panel with the file tree and the terminals, the sessions filter menu. ProjectPanelCheck.swift
drives the panel without the app: the terminal screen fed with escape sequences, a real /bin/sh in a
pseudo-terminal in a temporary folder, the tree of a temporary project, the terminal tabs. The tabs,
edges and filter menu are checked by WindowChromeCheck.swift, SidebarCheck.swift and
WorkspaceCheck.swift; the wiring tests here read the sources. No app launch, no host, no model."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'
NEW = ('TerminalScreen.swift', 'TerminalFont.swift', 'ShellTerminal.swift', 'CodeEditor.swift', 'ProjectPanel.swift')


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc not installed')
class ProjectPanel(unittest.TestCase):
    def test_terminal_shell_tree_and_tabs(self):
        sources = [str(PACKAGING / name) for name in
                   ('WindowChrome.swift', 'Palette.swift', 'SidebarControls.swift', 'Workspace.swift', 'Downloads.swift', 'Avatars.swift',
                    'CloudModels.swift', 'WorkspaceViews.swift', 'CapabilitiesPage.swift', 'SettingsControls.swift', 'AgentsPanel.swift', 'WorkspaceLocal.swift',
                    'TerminalPage.swift', 'MemoryPage.swift', 'ArcSettings.swift', 'DeveloperWindow.swift', 'VerificationWindow.swift', 'UndoJob.swift',
                    'EngineAddress.swift', 'ChatPanelHost.swift', *NEW, 'QuickEntry.swift', 'AppShortcuts.swift', 'L10n.swift', 'ProjectPanelCheck.swift')]
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'project-panel-check'
            built = subprocess.run(['swiftc', '-parse-as-library', '-target', 'arm64-apple-macosx13.0', '-o', str(binary),
                                    *sources, '-framework', 'Cocoa', '-framework', 'WebKit', '-framework', 'Carbon'],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            # Run the released page action and its window-header wrapper in the panel's fake chat.
            window = (PACKAGING / 'EarendelWindow.swift').read_text().split('private func startupScript(', 1)[1]
            script = window.split('let source = """', 1)[1].split('"""', 1)[0]
            script = script.replace(r'\(windowSessionID)', 'test-window').replace(r'\(tokenLine)', '')
            script = script.replace(r'\(L10n.loaderTableJSON())', '{}')
            script = re.sub(r'\\\((?:[^()]|\([^()]*\))*\)', 'test-label', script).replace('\\\\', '\\')
            (Path(directory) / 'chat-startup.js').write_text(script)
            env = dict(os.environ, EARENDEL_LANGUAGE='it', EARENDEL_L10N_DIR=str(PACKAGING / 'en.lproj'), EARENDEL_CODE_EDITOR_DIR=str(PACKAGING / 'code-editor'))
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=180, cwd=directory, env=env)
        self.assertEqual(ran.returncode, 0, ran.stderr[-4000:])
        self.assertEqual(ran.stdout.strip(), 'PASS')


class Wiring(unittest.TestCase):
    def setUp(self):
        self.window = (PACKAGING / 'EarendelWindow.swift').read_text()
        self.views = (PACKAGING / 'WorkspaceViews.swift').read_text()

    def test_quitting_hangs_up_every_shell(self):
        # final26: the terminal's shells end explicitly when the app quits, not only with the window.
        quit_handler = re.search(r'func applicationShouldTerminate\(.*?\n    \}\n', self.window, re.S).group(0)
        self.assertIn('chat.stopShells()', quit_handler)
        self.assertIn('rightColumn.terminals.closeAll()', self.window)

    def test_the_build_compiles_the_new_sources(self):
        sources = re.findall(r'^\s+(packaging/\w+\.swift) \\$', (ROOT / 'scripts/build-mac-app.sh').read_text(), re.M)
        for name in NEW:
            self.assertIn('packaging/' + name, sources)
            self.assertLess(sources.index('packaging/' + name), sources.index('packaging/EarendelWindow.swift'))
        self.assertNotIn('packaging/ProjectPanelCheck.swift', sources)  # its own @main
        self.assertLess(sources.index('packaging/TerminalPage.swift'), sources.index('packaging/ProjectPanel.swift'))

    def test_the_window_uses_the_panel_the_tabs_and_the_filters(self):
        self.assertIn('private let rightColumn = ProjectPanelView(frame: .zero)', self.window)
        self.assertNotIn('RightColumnView', self.window + self.views)
        # The panel opens in both views now (it was Advanced only, and the founder could not find the
        # terminal); the button in the bar and ⌥⌘B toggle it.
        toggle = self.window[self.window.index('@objc func toggleRightColumn'):]
        toggle = toggle[:toggle.index('\n    }\n')]
        self.assertNotIn('advanced', toggle)
        # The three toggles at the bar's right end, as before c685963c (founder, 2026-11-30).
        self.assertIn('layout.panelToggle.action = #selector(toggleRightColumn(_:))', self.window)
        self.assertIn('layout.bottomToggle.action = #selector(toggleTerminal(_:))', self.window)
        self.assertIn('layout.sessionsToggle.action = #selector(toggleSessions(_:))', self.window)
        self.assertIn('action: #selector(ChatWindow.toggleTerminal(_:)), keyEquivalent: "t"', self.window)
        self.assertIn('layout.toggle.action = #selector(toggleSessions(_:))', self.window)
        # ⌃⌘T is the bottom section: the terminals across the window, taken out of the Terminal tab.
        terminal = self.window[self.window.index('@objc func toggleTerminal'):]
        terminal = terminal[:terminal.index('\n    }\n')]
        self.assertNotIn('toggleRightColumn', terminal)
        self.assertIn('prefs.terminalShown = true', terminal)
        self.assertIn('panelTabs.close(.terminal)', terminal)
        self.assertIn('rightColumn.moveTerminals(toBottom: true, deck: layout.deck)', self.window)
        # The «+» of the panel's tabs, and View › ⌥⌘1…5, open a section beside the others.
        self.assertIn('panelHost.onMenu = { [weak self] view in self?.showPanelMenu(view) }', self.window)
        self.assertIn('#selector(ChatWindow.openPanelSection(_:))', self.window)
        # Background activity in the panel is the open chat's; the sidebar's page keeps every chat's.
        changed = self.window[self.window.index('private func chatChanged'):]
        self.assertIn('panelActivity.view.chatFilter = chat', changed[:changed.index('\n    }\n')])
        self.assertIn('.terminal: { [weak self] in if let self, let chat = self.webView { self.terminal.show(over: chat, token: self.client.token) } }', self.window)
        self.assertIn('workspaceLayout?.showPanel(prefs.rightColumnOpen)', self.window)
        # The panel's «Comandi di Arc» tab follows the session's project; the sidebar's «Attività di
        # Arc» page keeps every session's history and opens a job's chat.
        self.assertIn('rightColumn.terminals.arcView = panelArc.embed(token: client.token)', self.window)
        self.assertIn('panelArc.project = project', self.window)
        self.assertIn('terminal.view.onOpenChat = { [weak self] chat in self?.switchChat(to: "/c/" + chat) }', self.window)
        # No shell starts by itself in Arc's folder: only "+" opens one (security review 2026-11-01).
        self.assertNotIn('openShell()', self.window)
        # The page's address decides the shown tab; ⌘W closes it, ⌘N opens one.
        self.assertIn('tabs.follow(chat)', self.window[self.window.index('private func chatChanged'):])
        self.assertIn('action: #selector(ChatWindow.closeTab(_:)), keyEquivalent: "w"', self.window)
        self.assertIn('layout.tabs.onNew = { [weak self] in self?.newConversation(nil) }', self.window)
        # Widths refit when the window changes size.
        self.assertIn('NSWindow.didResizeNotification', self.window)
        # Archive and mark read go to Open WebUI's and the host's own routes.
        self.assertIn('"/api/v1/chats/\\(chat)/archive"', self.window)
        self.assertIn('"/api/v1/chats/archived?page=1"', self.window)
        self.assertIn('"/earendel/sessions/\\(chat)/seen"', self.window)

    def test_every_chat_switch_asks_first_about_an_unsaved_file(self):
        # Tester 2026-11-30 (C4): switching chat with an unsaved file asked nothing visible (an app-modal
        # alert from the panel, after the header already said «Nessun progetto»); tabs, chat and Files
        # then disagreed. Every path that changes the shown chat goes through leaveShownChat, whose
        # question is a sheet on the window, before tabs or page change.
        body = lambda name: self.window[self.window.index(name):][:self.window[self.window.index(name):].index('\n    }\n')]
        self.assertEqual(self.window.count('navigate(to:'), 2)  # switchChat, and chatChanged's way back
        self.assertIn('self.navigate(to: path)', body('private func switchChat('))
        self.assertIn('fileEditor.confirmSwitch(stay: stay, go)', body('private func leaveShownChat('))
        self.assertIn('ConfirmAction.present(FileEditor.leaveAlert(name, cancellable: true), on: self.window)', self.window)
        for wired in ('sidebar.onOpen = { [weak self] chat in self?.switchChat(to: "/c/" + chat) }',
                      'sidebar.onNew = { [weak self] in self?.switchChat(to: "/") }',
                      'artifactsPage?.onOpenChat = { [weak self] chat in self?.switchChat(to: "/c/" + chat) }'):
            self.assertIn(wired, self.window)
        self.assertIn('leaveShownChat(open)', body('private func openChat('))
        # The tabs change only once the person goes: no `tabs.` mutation outside switchChat's `go`.
        self.assertEqual(re.findall(r'\btabs\.(?:select|openNew|close|cycle|forget)\(', self.window), [])
        changed = body('private func chatChanged(')
        self.assertLess(changed.index('if fileEditor.dirty {'), changed.index('shownChat = chat'))
        self.assertIn('self?.navigate(to: back)', changed)
        # The header, tree and editor keep the edited file's project while the panel asks.
        show = (PACKAGING / 'ProjectPanel.swift').read_text()
        show = show[show.index('    func show(folder: URL?, name: String?)'):]
        self.assertLess(show.index('confirmLeave(cancellable: false)'), show.index('self.folder = folder'))

    def test_the_panel_never_leaves_the_account_folder(self):
        panel = self.window[self.window.index('private func showPanelProject'):]
        panel = panel[:panel.index('\n    }\n')]
        self.assertIn('WorkspaceLocal.accountFolder(userID: id)', panel)
        self.assertIn('hasPrefix(account.standardizedFileURL.path + "/")', panel)
        tree = (PACKAGING / 'ProjectPanel.swift').read_text()
        self.assertIn('values?.isDirectory == true && values?.isSymbolicLink != true', tree)

    def test_the_shell_is_the_persons_without_earendels_variables(self):
        shell = (PACKAGING / 'ShellTerminal.swift').read_text()
        self.assertIn('!$0.key.hasPrefix("EARENDEL_")', shell)
        self.assertIn('forkpty(&fd, nil, nil, &size)', shell)
        # After the fork the child only changes folder and execs: nothing that allocates.
        child = shell[shell.index('if child == 0 {'):]
        child = child[:child.index('\n        }\n')]
        self.assertEqual(re.findall(r'\b(\w+)\(', child), ['chdir', 'execve', '_exit'])


if __name__ == '__main__':
    unittest.main()
