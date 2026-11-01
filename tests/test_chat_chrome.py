"""The chat page's chrome after the live test on final5: the header is solid with a hairline once
messages scroll under it, the window shows no band above the chat (the native strip and the web
view use the page's colour), and the Italian page has no English left in the + menu and around the
chat. The behaviour of loader.js is in tests/test_chat_italian.cjs; the native strip's geometry is in
WindowChromeCheck.swift (tests/test_setup_screen.py). No app launch."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'


class ChatChrome(unittest.TestCase):
    def test_the_page_colour_is_one_value_on_both_sides(self):
        css = (PACKAGING / 'brand/chat.css').read_text()
        palette = (PACKAGING / 'Palette.swift').read_text()
        light = re.search(r':root \{ --earendel-page: #([0-9a-f]{6}); \}', css).group(1)
        dark = re.search(r'html\.dark \{ --earendel-page: #([0-9a-f]{6}); \}', css).group(1)
        # The native page is the theme's (Impostazioni › Aspetto); Earendel's theme, the default, has
        # chat.css's values, and another theme sends its own --earendel-page to the chat.
        self.assertIn('static let page = NSColor(name: nil) { rgb(EarendelLook.colors(dark: $0.isDarkLook).page) }', palette)
        self.assertIn(f'case (.earendel, false): return ThemeColors(page: 0x{light},', palette)
        self.assertIn(f'case (.earendel, true): return ThemeColors(page: 0x{dark},', palette)
        self.assertIn('--earendel-page:', (PACKAGING / 'AppearanceSettings.swift').read_text())
        self.assertIn('html, body { background-color: var(--earendel-page); }', css)
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        self.assertIn('view.underPageBackgroundColor = EarendelPalette.page', window)
        self.assertIn('let strip = ChatTitleStrip()', (PACKAGING / 'WorkspaceViews.swift').read_text())

    def test_the_header_is_solid(self):
        css = (PACKAGING / 'brand/chat.css').read_text()
        self.assertIn('nav.sticky.top-0.z-30 { background-color: var(--earendel-page) !important; margin-bottom: 0 !important; }', css)
        self.assertIn('nav.sticky.top-0.z-30 #navbar-bg-gradient-to-b { display: none !important; }', css)
        self.assertRegex(css, r'nav\.sticky\.top-0\.z-30\.earendel-scrolled \{ box-shadow: 0 1px 0 ')

    def test_the_plus_menu_has_no_english_left(self):
        # Open WebUI 0.11.4's + menu: the entries its it-IT file leaves empty.
        loader = (PACKAGING / 'loader.js').read_text()
        for key in ('Attach Notes', 'Full access', 'Ask for approval', 'Tool Permissions',
                    'Run tools without asking for approval.', 'Stop before each tool call until you allow or deny it.',
                    'You do not have permission to upload web content.'):
            self.assertRegex(loader, r'\n    "' + re.escape(key) + r'": "[^"]+",?\n', key)

    def test_the_open_webui_pin_is_the_one_the_strings_were_read_from(self):
        # The Italian list and the header selectors were read from this build; a new Open WebUI
        # needs them read again.
        requirements = (PACKAGING / 'open-webui/requirements.txt').read_text()
        self.assertRegex(requirements, r'(?m)^open-webui==0\.11\.4\b')


if __name__ == '__main__':
    unittest.main()
