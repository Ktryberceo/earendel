"""The host may complete its own missing reply without overwriting another branch."""
import copy
import hashlib
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from earendel_project_reply import repaired_chat


class ProjectReplyRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.user = {'id': 'u', 'role': 'user', 'content': 'prova', 'parentId': None, 'childrenIds': ['a']}
        self.saved = {'title': 'Titolo', 'history': {'currentId': 'u', 'messages': {'u': self.user}}}
        self.form = {
            'user_message_id': 'u',
            'user_parent_id': None,
            'user_message_sha256': hashlib.sha256(b'prova').hexdigest(),
            'reply': {'id': 'a', 'role': 'assistant', 'parentId': 'u', 'childrenIds': [], 'done': True,
                      'content': 'Fatto', 'files': [{'id': 'f'}]},
        }

    def test_restore_keeps_the_exact_archive_and_advances_the_same_branch(self):
        updated = repaired_chat(self.saved, 'a', self.form)
        self.assertEqual(updated['history']['currentId'], 'a')
        self.assertEqual(updated['history']['messages']['a'], self.form['reply'])
        self.assertEqual(updated['history']['messages']['u'], self.user)
        self.assertEqual(self.saved['history']['currentId'], 'u')

    def test_changed_parent_or_sibling_prevents_recovery(self):
        for fields in [{'content': 'changed'}, {'parentId': 'other'}, {'role': 'assistant'}, {'id': 'wrong'},
                       {'childrenIds': ['a', 'sibling']}, {'childrenIds': []}]:
            with self.subTest(fields=fields):
                saved = copy.deepcopy(self.saved)
                saved['history']['messages']['u'].update(fields)
                self.assertIsNone(repaired_chat(saved, 'a', self.form))

    def test_existing_reply_and_changed_cursor_prevent_recovery(self):
        saved = copy.deepcopy(self.saved)
        saved['history']['currentId'] = 'another-branch'
        self.assertIsNone(repaired_chat(saved, 'a', self.form))
        saved = copy.deepcopy(self.saved)
        saved['history']['messages']['a'] = {'id': 'a', 'content': 'concurrent answer'}
        self.assertIsNone(repaired_chat(saved, 'a', self.form))
