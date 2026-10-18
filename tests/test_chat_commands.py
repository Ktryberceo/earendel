"""Chat-side commands (M1.4): per-chat sandbox, verified publication, host-written replies."""
import os
os.environ.setdefault("EARENDEL_AGENT_OFF", "1")  # never reach a live model from tests
import asyncio
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import chat_commands as cc

FFMPEG = shutil.which('ffmpeg') or '/opt/homebrew/bin/ffmpeg'
HAS_FFMPEG = Path(FFMPEG).exists() and Path(FFMPEG).with_name('ffprobe').exists()


class Naming(unittest.TestCase):
    def test_attachments_get_plain_unique_names_in_order(self):
        body = {'files': [{'type': 'file', 'id': 'a', 'name': 'Vacanze 2026.MOV'},
                          {'type': 'file', 'file': {'id': 'b', 'filename': '../../etc/passwd'}},
                          {'type': 'file', 'id': 'c', 'name': 'Vacanze 2026.MOV'},
                          {'type': 'file', 'id': 'a', 'name': 'dup'}],
                'user_message': {'files': [{'type': 'image', 'url': 'data:image/png;base64,iVBORw0KGgo='}]}}
        names = [f['sandbox_name'] for f in cc.attachments(body)]
        self.assertEqual(names, ['Vacanze_2026.MOV', 'passwd', 'Vacanze_2026-2.MOV', 'immagine4.png'])
        self.assertEqual(cc.attachment_note(body).count('in/'), 4)
        self.assertEqual(cc.attachment_note({}), '')
        self.assertEqual(cc.safe_name('.hidden'), 'hidden')

    def test_reply_is_written_from_facts(self):
        ok = cc.describe('ffprobe -v error in/a.mp4', {'ok': True, 'exit_code': 0, 'stdout': '7.400000\n'}, [], 0.4)
        self.assertIn('uscita 0', ok)
        self.assertIn('7.400000', ok)
        self.assertIn('Non ha creato file', ok)
        made = cc.describe('ffmpeg -i in/a.mov out/a.mp4', {'ok': True, 'exit_code': 0}, [{'name': 'a.mp4', 'size': 2_500_000}], 3)
        self.assertIn('a.mp4 (2,4 MB)', made)
        failed = cc.describe('ffmpeg -i in/x out/y', {'ok': False, 'exit_code': 1, 'stderr': 'No such file'}, [], 1)
        self.assertIn('non è riuscito (uscita 1', failed)
        self.assertIn('No such file', failed)
        self.assertIn('rustc', cc.describe('bash -c id', {'ok': False, 'reason': 'command_not_allowed'}, [], 0))
        self.assertIn('ffmpeg non è installato', cc.describe('ffmpeg', {'ok': False, 'reason': 'missing_ffmpeg'}, [], 0))


@unittest.skipUnless(HAS_FFMPEG and Path('/usr/bin/sandbox-exec').exists(), 'ffmpeg and the macOS sandbox required')
class RealSandbox(unittest.IsolatedAsyncioTestCase):
    async def test_attachment_is_converted_in_the_chat_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'source.mov'
            subprocess.run([FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=160x120:rate=10:duration=2',
                            '-f', 'lavfi', '-i', 'sine=duration=2', '-shortest', '-c:v', 'libx264', '-c:a', 'aac',
                            str(source)], check=True)
            original = source.read_bytes()
            sandbox = cc.ChatSandbox(Path(tmp) / 'chat')
            sandbox.add_input('source.mov', original)
            result, outputs = await sandbox.run('ffmpeg -v error -i in/source.mov -vn -c:a libmp3lame out/audio.mp3', timeout=60)
            self.assertTrue(result['ok'], result)
            self.assertEqual([name for name, _ in outputs], ['audio.mp3'])
            self.assertEqual(source.read_bytes(), original)       # the original is never touched
            outside, none = await sandbox.run('ffmpeg -v error -i in/source.mov ../escape.mp4', timeout=30)
            self.assertEqual(outside['reason'], 'command_path_outside_project')
            denied, none = await sandbox.run('ffmpeg -v error -i in/source.mov -y in/../../escape.mp4', timeout=30)
            self.assertFalse(denied['ok'])
            self.assertFalse((Path(tmp) / 'escape.mp4').exists())
            printed, made = await sandbox.run('python3 -c "import csv;print(1+1)"', timeout=30)
            self.assertEqual(printed['stdout'].strip(), '2')
            sandbox.reset()
            self.assertEqual(list(sandbox.inputs.iterdir()) + list(sandbox.outputs.iterdir()), [])


@unittest.skipUnless(Path('/usr/bin/sandbox-exec').exists(), 'macOS sandbox required')
class LinksNeverLeaveTheChatFolder(unittest.IsolatedAsyncioTestCase):
    async def test_symlinks_and_hard_links_left_by_a_command_are_not_published_or_followed(self):
        with tempfile.TemporaryDirectory() as tmp:
            secret = Path(tmp) / 'secret.txt'
            secret.write_text('private')
            sandbox = cc.ChatSandbox(Path(tmp) / 'chat')
            # What model-run code could leave behind (it can write in build/).
            (sandbox.outputs / 'link.txt').symlink_to(secret)
            try:
                os.link(secret, sandbox.outputs / 'hard.txt')
            except OSError:
                pass
            (sandbox.outputs / 'ok.txt').write_text('fine')
            self.assertEqual(sandbox.read_outputs(), [('ok.txt', b'fine')])
            shutil.rmtree(sandbox.outputs)
            sandbox.outputs.symlink_to(Path(tmp))              # out/ itself replaced by a link
            self.assertEqual(sandbox.read_outputs(), [])
            shutil.rmtree(sandbox.inputs)
            sandbox.inputs.symlink_to(Path(tmp))               # in/ replaced: the next run must not write through it
            sandbox.reset()
            self.assertFalse(sandbox.inputs.is_symlink())
            self.assertFalse(sandbox.outputs.is_symlink())
            sandbox.add_input('x.txt', b'data')
            self.assertFalse((Path(tmp) / 'x.txt').exists())
            self.assertEqual(secret.read_text(), 'private')

    async def test_fifos_are_skipped_and_the_total_output_is_capped(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            sandbox = cc.ChatSandbox(Path(tmp) / 'chat')
            os.mkfifo(sandbox.outputs / 'a-fifo')            # opening it for reading would block
            for name in ('b.bin', 'c.bin', 'd.bin'):
                (sandbox.outputs / name).write_bytes(b'x' * 400)
            with patch.object(cc, 'MAX_TOTAL_OUTPUT_BYTES', 1000):
                found = await asyncio.wait_for(asyncio.to_thread(sandbox.read_outputs), 5)
            self.assertEqual([name for name, _ in found], ['b.bin', 'c.bin'])

    async def test_output_names_are_made_safe_for_headers_and_replies(self):
        with tempfile.TemporaryDirectory() as tmp:
            sandbox = cc.ChatSandbox(Path(tmp) / 'chat')
            (sandbox.outputs / 'a"b\r\nX-Evil: 1.txt').write_text('x')
            names = [name for name, _ in sandbox.read_outputs()]
            self.assertEqual(len(names), 1)
            self.assertEqual(cc.safe_name(names[0]), names[0])
            self.assertNotIn('"', names[0])
            with self.assertRaises(ValueError):
                await cc.upload(FakeLoop(), {'auth': {}}, 'bad"name.txt', b'x')


class FakeLoop:
    """Just enough of task_loop and Open WebUI for one command turn."""

    def __init__(self):
        self.ACTIVE, self.calls, self.files, self.chats, self.declared, self.remembered = {}, [], {}, {}, [], []

    def auth_from(self, headers):
        return {k: v for k, v in headers.items() if k == 'authorization'}

    def reply(self, status, body):
        return (status, json.loads(body))

    def begin_turn(self, message_id, chat_id, headers=None):
        if message_id in self.ACTIVE:
            return False, self.ACTIVE[message_id]
        turn = {'message_id': message_id, 'chat_id': chat_id, 'auth': self.auth_from(headers or {}), 'cancelled': False}
        self.ACTIVE[message_id] = turn
        return True, turn

    async def exchange(self, method, path, headers, body, timeout=None):
        self.calls.append((method, path))
        if path == '/api/v1/auths/':
            return 200, {}, json.dumps({'id': 'user-1'}).encode()
        if path == '/api/v1/chats/new':
            self.chats['chat-1'] = json.loads(body)['chat']
            return 200, {}, json.dumps({'id': 'chat-1'}).encode()
        if path.startswith('/api/v1/chats/') and path.endswith('/event'):
            return 200, {}, b'{}'
        if path.startswith('/api/v1/chats/'):
            chat_id = path.rsplit('/', 1)[-1]
            if method == 'GET':
                return 200, {}, json.dumps({'chat': self.chats[chat_id]}).encode()
            self.chats[chat_id] = json.loads(body)['chat']
            return 200, {}, b'{}'
        if path.startswith('/api/v1/files/?'):
            payload = body.split(b'\r\n\r\n', 1)[1].rsplit(b'\r\n--', 1)[0]
            identity = 'file-' + str(len(self.files))
            self.files[identity] = payload
            return 200, {}, json.dumps({'id': identity}).encode()
        if path.startswith('/api/v1/files/') and path.endswith('/content'):
            identity = path.split('/')[4]
            return (200, {}, self.files[identity]) if identity in self.files else (404, {}, b'')
        raise AssertionError(path)

    async def declare_message(self, chat_id, message_id, headers, text, files=None, **kwargs):
        self.declared.append({'text': text, 'files': files, **kwargs})
        return True

    def remember(self, turn):
        self.remembered.append(turn.get('outcome'))


class Writer:
    def __init__(self):
        self.replies = []

    def write(self, value):
        self.replies.append(value)

    async def drain(self):
        pass


@unittest.skipUnless(HAS_FFMPEG and Path('/usr/bin/sandbox-exec').exists(), 'ffmpeg and the macOS sandbox required')
class Dispatch(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        os.environ['EARENDEL_CHAT_SANDBOX_DIR'] = self.tmp.name
        self.addCleanup(os.environ.pop, 'EARENDEL_CHAT_SANDBOX_DIR', None)

    async def turn(self, command, attachment=b'a,b\n1,2\n3,4\n'):
        loop = FakeLoop()
        loop.files['upload-in'] = attachment
        body = {'id': 'reply-1', 'model': 'qwen3.5:9b',
                'user_message': {'id': 'user-msg', 'role': 'user', 'content': 'Quante righe?', 'parentId': None,
                                 'files': [{'type': 'file', 'id': 'upload-in', 'name': 'dati.csv'}]}}
        writer = Writer()
        trace = SimpleNamespace(emit=lambda *a, **k: None, finish=lambda *a, **k: None)
        await cc.dispatch(loop, writer, body, {'authorization': 'Bearer t'}, trace, {'route': 'command', 'command': command})
        return loop, writer

    async def test_command_turn_publishes_verified_files_and_a_factual_reply(self):
        loop, writer = await self.turn('python3 -c "import csv;rows=list(csv.reader(open(\'in/dati.csv\')));'
                                       'open(\'out/conteggio.txt\',\'w\').write(str(len(rows)-1));print(len(rows)-1)"')
        self.assertEqual(writer.replies[0][0], 200)
        self.assertEqual(writer.replies[0][1]['chat_id'], 'chat-1')
        saved = loop.chats['chat-1']['history']['messages']
        self.assertEqual(saved['reply-1']['parentId'], 'user-msg')
        await loop.ACTIVE['reply-1']['task']
        final = loop.declared[-1]
        self.assertEqual([c['name'] for c in final['files']], ['conteggio.txt'])
        stored = loop.files[final['files'][0]['id']]
        self.assertEqual(stored, b'2')
        self.assertEqual(final['files'][0]['sha256'], hashlib.sha256(b'2').hexdigest())
        self.assertTrue(final['file_event'])
        self.assertIn('uscita 0', final['text'])
        self.assertIn('conteggio.txt', final['text'])
        self.assertEqual(loop.remembered, ['risposta'])
        self.assertNotIn('reply-1', loop.ACTIVE)

    async def test_failed_or_refused_commands_publish_nothing(self):
        loop, _ = await self.turn('bash -c "rm -rf /"')
        await loop.ACTIVE['reply-1']['task']
        self.assertEqual(loop.declared[-1]['files'], [])
        self.assertIn('non è tra quelli consentiti', loop.declared[-1]['text'])
        self.assertEqual(loop.remembered, ['fallita'])

    async def test_stop_cancels_the_running_command(self):
        loop, _ = await self.turn('python3 -c "import time;time.sleep(30)"')
        turn = loop.ACTIVE['reply-1']
        await asyncio.sleep(1.5)
        self.assertTrue(await cc.stop(turn))
        await asyncio.gather(turn['task'], return_exceptions=True)
        self.assertEqual(turn['outcome'], 'annullata')
        self.assertEqual(loop.declared[-1]['text'], cc.CANCELLED)


if __name__ == '__main__':
    unittest.main()
