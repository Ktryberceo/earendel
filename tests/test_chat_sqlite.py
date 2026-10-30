"""The chat without Docker keeps Open WebUI's data in SQLite: the three settings pin-chat-models
wrote through `docker exec psql` must land in that file, with the same meaning, and never reach
Docker."""
import importlib.util
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('pin_sqlite', ROOT / 'scripts/pin-chat-models.py')
pin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pin)


def make_db(path, users):
    # The two tables as Open WebUI 0.11.4 creates them in SQLite (JSON columns, NUMERIC affinity).
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE config ("key" TEXT NOT NULL, value JSON NOT NULL, updated_at BIGINT, PRIMARY KEY ("key"))')
        db.execute('CREATE TABLE user (id VARCHAR PRIMARY KEY, settings JSON)')
        db.executemany('INSERT INTO config VALUES (?, ?, 0)', [
            ('memories.enable', 'false'), ('memories.background_review.enable', 'true'),
            ('memories.review_interval_turns', 10), ('other', '"x"')])
        db.executemany('INSERT INTO user VALUES (?, ?)', users)


def read(path):
    with sqlite3.connect(path) as db:
        config = {k: json.loads(v) if isinstance(v, str) else v for k, v in db.execute('SELECT key, value FROM config')}
        users = {i: json.loads(s) if s is not None else None for i, s in db.execute('SELECT id, settings FROM user')}
    return config, users


class SqliteSettingsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / 'webui.db'
        make_db(self.db, [
            ('fresh', 'null'),
            ('nothing', None),
            ('kept', json.dumps({'ui': {'models': ['qwen3.5:4b'], 'theme': 'dark'}, 'memory': False})),
            ('other', json.dumps({'ui': {'models': ['qwen3.8:27b']}})),
        ])
        self.env = patch.dict(os.environ, {'EARENDEL_CHAT_DB': str(self.db)})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def no_docker(self):
        return patch('subprocess.run', side_effect=AssertionError('docker must not run'))

    def test_memory_is_turned_on_in_the_file(self):
        with self.no_docker():
            pin.enable_memory()
        config, users = read(self.db)
        self.assertIs(config['memories.enable'], True)
        self.assertIs(config['memories.background_review.enable'], False)
        self.assertEqual(config['memories.review_interval_turns'], 5)
        self.assertEqual(config['other'], 'x')
        self.assertTrue(all(settings['memory'] is True for settings in users.values()))
        self.assertEqual(users['kept']['ui']['theme'], 'dark')

    def test_full_file_context_is_the_default_upload(self):
        with self.no_docker():
            pin.prefer_full_file_context()
        _config, users = read(self.db)
        for settings in users.values():
            self.assertEqual(settings['ui']['defaultUploadContext'], 'full')
        self.assertEqual(users['kept']['ui']['theme'], 'dark')

    def test_only_the_retired_model_is_replaced(self):
        with self.no_docker():
            pin.retire_saved_model()
        _config, users = read(self.db)
        self.assertEqual(users['kept']['ui']['models'], ['qwen3.5:9b'])
        self.assertEqual(users['other']['ui']['models'], ['qwen3.8:27b'])
        self.assertIsNone(users['fresh'])

    def test_a_missing_file_is_reported_not_created(self):
        missing = Path(self.temp.name) / 'absent.db'
        with patch.dict(os.environ, {'EARENDEL_CHAT_DB': str(missing)}), self.no_docker(), \
                patch('sys.stderr') as stderr:
            pin.enable_memory()
        self.assertFalse(missing.exists())
        self.assertIn('memoria', ''.join(str(c.args[0]) for c in stderr.write.call_args_list))

    def test_without_the_file_setting_docker_is_used_as_before(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('EARENDEL_CHAT_DB')
            with patch('subprocess.run') as run:
                run.return_value.returncode = 0
                pin.enable_memory()
        self.assertEqual(run.call_args.args[0][:4], ['docker', 'exec', '-i', 'earendel-postgres'])


class SqliteContextTests(unittest.TestCase):
    """chat_context.apply_chat_context: compaction settings and num_ctx, in SQLite."""

    def test_settings_and_model_params_land_in_the_file(self):
        import sys
        sys.path.insert(0, str(ROOT / 'scripts'))
        import chat_context
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / 'webui.db'
            make_db(db, [])
            with sqlite3.connect(db) as conn:
                conn.execute('CREATE TABLE model (id TEXT PRIMARY KEY, params JSON)')
                conn.executemany('INSERT INTO model VALUES (?, ?)', [
                    ('qwen3.5:9b', json.dumps({'system': 'x', 'num_ctx': 4096})),
                    ('qwen3.8:27b', None), ('other', json.dumps({'num_ctx': 1}))])
                conn.execute("INSERT INTO config VALUES ('chat.context_compaction.enable', 'true', 0)")
            with patch.dict(os.environ, {'EARENDEL_CHAT_DB': str(db)}), \
                    patch('subprocess.run', side_effect=AssertionError('docker must not run')):
                chat_context.apply_chat_context()
            config, _users = read(db)
            self.assertIs(config['chat.context_compaction.enable'], False)
            self.assertEqual(config['chat.context_compaction.retention_percentage'], 40)
            self.assertEqual(config['chat.context_compaction.prompt_template'], chat_context.SUMMARY_PROMPT)
            # 256K for every model, the default for any other included (founder decision 2026-10-29).
            # The SQLite path used to write CHAT_NUM_CTX (32768) over pin-chat-models' 262144 at every start.
            self.assertEqual(config['models.default_params']['num_ctx'], 262144)
            with sqlite3.connect(db) as conn:
                params = {i: json.loads(p) if p else None for i, p in conn.execute('SELECT id, params FROM model')}
            self.assertEqual(params['qwen3.5:9b'], {'system': 'x', 'num_ctx': 262144,
                                                    'compact_token_threshold': chat_context.COMPACT_AT})
            self.assertEqual(params['qwen3.8:27b']['num_ctx'], 262144)
            self.assertEqual(chat_context.chat_num_ctx_for('qwen3-vl:8b'), 262144)
            self.assertEqual(params['other'], {'num_ctx': 1})


if __name__ == '__main__':
    unittest.main()
