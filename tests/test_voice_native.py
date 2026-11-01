"""Native app side of dictation and voice conversation: the chat page gets the microphone and no
other origin does (packaging/ChatPolicyCheck.swift), macOS is told why, and the hardened runtime
carries the audio-input entitlement, without which the WebView's microphone stays silent."""
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'


class VoiceNativeTests(unittest.TestCase):
    def test_microphone_policy_checks_pass(self):
        swiftc = shutil.which('swiftc')
        if not swiftc:
            self.skipTest('swiftc missing')
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'chat-policy-check'
            built = subprocess.run(
                [swiftc, '-parse-as-library', str(PACKAGING / 'ChatPolicy.swift'),
                 str(PACKAGING / 'ChatPolicyCheck.swift'), '-o', str(binary)],
                capture_output=True, text=True, timeout=300)
            self.assertEqual(built.returncode, 0, built.stderr)
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=30)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'ok')

    def test_the_app_asks_for_the_microphone_and_is_signed_to_use_it(self):
        info = plistlib.loads((PACKAGING / 'Info.plist').read_bytes())
        self.assertIn('microfono', info['NSMicrophoneUsageDescription'])
        entitlements = plistlib.loads((PACKAGING / 'Earendel.entitlements').read_bytes())
        self.assertIs(entitlements.get('com.apple.security.device.audio-input'), True)
        build = (ROOT / 'scripts/build-mac-app.sh').read_text()
        self.assertIn('--entitlements packaging/Earendel.entitlements --sign "$IDENTITY" "${APP}"', build)
        swift = (PACKAGING / 'EarendelWindow.swift').read_text()
        self.assertIn('requestMediaCapturePermissionFor', swift)
        self.assertIn('chatMicrophoneDecision(', swift)


if __name__ == '__main__':
    unittest.main()
