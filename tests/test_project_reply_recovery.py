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

    def lost_pair(self):
        """Live test 2026-11-30, item 8 redo (defect 13): the chat had an earlier answer `p`; the person's
        follow-up `u` and the job's reply `a` were saved by the job's admission and then lost from the
        chat's JSON (only the normalized rows kept them), so the cursor was back on `p`."""
        earlier = {'id': 'p', 'role': 'assistant', 'content': 'chart.jpg', 'parentId': 'q', 'childrenIds': []}
        first = {'id': 'q', 'role': 'user', 'content': 'Make a chart', 'parentId': None, 'childrenIds': ['p']}
        saved = {'title': 'Chart', 'history': {'currentId': 'p', 'messages': {'q': first, 'p': earlier}}}
        form = {**self.form, 'user_parent_id': 'p'}
        row = {'id': 'u', 'role': 'user', 'content': 'prova', 'parentId': 'p', 'timestamp': 1796007109}
        return saved, form, row

    def test_a_follow_up_lost_from_the_chat_comes_back_with_its_reply(self):
        saved, form, row = self.lost_pair()
        updated = repaired_chat(saved, 'a', form, row)
        messages = updated['history']['messages']
        self.assertEqual(updated['history']['currentId'], 'a')
        self.assertEqual(messages['u']['content'], 'prova')
        self.assertEqual((messages['u']['parentId'], messages['u']['childrenIds'], messages['u']['role']), ('p', ['a'], 'user'))
        self.assertEqual(messages['p']['childrenIds'], ['u'])
        self.assertEqual(messages['a'], form['reply'])
        self.assertEqual(saved['history']['messages']['p']['childrenIds'], [])

    def test_a_lost_follow_up_is_restored_only_from_its_own_record(self):
        saved, form, row = self.lost_pair()
        self.assertIsNone(repaired_chat(saved, 'a', form))
        for fields in [{'content': 'changed'}, {'parentId': 'other'}, {'role': 'assistant'}, {'id': 'wrong'}]:
            with self.subTest(fields=fields):
                self.assertIsNone(repaired_chat(saved, 'a', form, {**row, **fields}))
        # Another branch went on from the earlier answer meanwhile: nothing is written over it.
        branched = copy.deepcopy(saved)
        branched['history']['messages']['p']['childrenIds'] = ['other']
        self.assertIsNone(repaired_chat(branched, 'a', form, row))
        moved = copy.deepcopy(saved)
        moved['history']['currentId'] = 'q'
        self.assertIsNone(repaired_chat(moved, 'a', form, row))

    def test_existing_reply_and_changed_cursor_prevent_recovery(self):
        saved = copy.deepcopy(self.saved)
        saved['history']['currentId'] = 'another-branch'
        self.assertIsNone(repaired_chat(saved, 'a', self.form))
        saved = copy.deepcopy(self.saved)
        saved['history']['messages']['a'] = {'id': 'a', 'content': 'concurrent answer'}
        self.assertIsNone(repaired_chat(saved, 'a', self.form))

    def test_an_interrupted_bound_reply_is_closed_only_while_it_is_unfinished(self):
        saved = copy.deepcopy(self.saved)
        saved['history']['currentId'] = 'a'
        pending = {'id': 'a', 'role': 'assistant', 'parentId': 'u', 'childrenIds': [],
                   'content': 'Working', 'done': False}
        saved['history']['messages']['a'] = pending
        form = {**self.form, 'unfinished_content': 'Working', 'closing_project': True}
        self.assertEqual(repaired_chat(saved, 'a', form)['history']['messages']['a'], form['reply'])
        for changed in [{'done': True}, {'content': 'other'}, {'parentId': 'other'}, {'childrenIds': ['later']}]:
            saved['history']['messages']['a'] = {**pending, **changed}
            self.assertIsNone(repaired_chat(saved, 'a', form))

    def test_a_stop_that_marked_only_the_admission_placeholder_done_can_still_be_closed(self):
        saved = copy.deepcopy(self.saved)
        saved['history']['currentId'] = 'a'
        saved['history']['messages']['a'] = dict(self.form['reply'], done=True, files=[], content='Preparing')
        form = {**self.form, 'closing_project': True, 'placeholder': 'Preparing', 'unfinished_content': 'Preparing'}
        self.assertEqual(repaired_chat(saved, 'a', form)['history']['messages']['a'], form['reply'])
