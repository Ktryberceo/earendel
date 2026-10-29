"""Open WebUI's background tasks (titles, tags, follow-up suggestions) run on the task model, by
default the chat's own model. With Heavy that means a second request on Heavy's only slot after
every answer, which replaces the cached prompt of a long chat. Setup gives them to Light."""
import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('pin_tasks', ROOT / 'scripts/pin-chat-models.py')
pin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pin)


class TaskModelTests(unittest.TestCase):
    def test_tasks_run_on_light_and_the_rest_is_kept(self):
        sent = []

        def request(method, url, body=None, token=None, timeout=20):
            if method == 'GET':
                return 200, {'TASK_MODEL': '', 'ENABLE_TITLE_GENERATION': False, 'ENABLE_FOLLOW_UP_GENERATION': True}
            sent.append((url, body))
            return 200, {}

        with patch.object(pin, 'request', request):
            pin.ensure_titles('t')
        url, body = sent[0]
        self.assertTrue(url.endswith('/api/v1/tasks/config/update'))
        self.assertEqual(body['TASK_MODEL'], 'qwen3.5:9b')
        self.assertTrue(body['ENABLE_TITLE_GENERATION'])
        self.assertTrue(body['ENABLE_FOLLOW_UP_GENERATION'])


if __name__ == '__main__':
    unittest.main()
