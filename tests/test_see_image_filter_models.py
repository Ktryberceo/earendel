"""Which chat models get a photo directly, without the vision model's description.

Since 2026-11-29 Arc's Heavy (caller name `qwen3.6:35b-coding`) is Inkling 2 Mini, pinned in the
engine as a Hugging Face GGUF without its image projector (catalog.rs): a photo sent to it as an image
would reach a model that cannot read it. Until the projector is pinned, every chat level gets the
vision model's description (Light and Medium already did since 2026-11-25).
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import see_image_filter as f  # noqa: E402


class VisionChatModels(unittest.TestCase):
    def test_no_level_without_a_projector_gets_the_photo_directly(self):
        for level in ('qwen3.5:9b', 'qwen3.8:27b', 'qwen3.6:35b-coding'):
            self.assertNotIn(level, f.VISION_CHAT)


if __name__ == '__main__':
    unittest.main()
