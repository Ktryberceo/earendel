import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import literal_input


class LiteralInputTests(unittest.TestCase):
    def test_unknown_build_is_not_guessed(self):
        with self.assertRaisesRegex(ValueError, 'Unsupported'):
            literal_input.patch_chunk(b'changed upstream bundle')

    def test_versioned_graph_and_only_static_routes(self):
        original = b'<script>import("/_app/immutable/entry/app.js")</script>'
        changed = literal_input.html(original)
        self.assertIn(literal_input.PREFIX.encode(), changed)
        route = literal_input.PREFIX + literal_input.CHUNK
        self.assertEqual(literal_input.asset_path(route), literal_input.CHUNK)
        self.assertEqual(literal_input.asset_path(literal_input.PREFIX+'/static/loader.js'), '/static/loader.js')
        for route in ('/api/chat/completions', '/api/v1/files/a/content', '/c/a', literal_input.PREFIX+'/api/config'):
            self.assertEqual(literal_input.asset_path(route), route)
