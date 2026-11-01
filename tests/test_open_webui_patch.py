"""Final22: every new chat logged "Error generating initial chat title" (KeyError 'model': the initial
title's context has no model, and the memory review at the end of Open WebUI's background handler read
ctx['model']), and a title Open WebUI could not read from the model fell back to the whole first
message (a routine's chat titled with a full `ls` listing). scripts/patch_open_webui.py changes the
pinned 0.11.4 at build time; these tests run its exact anchors as code, before and after."""
import asyncio
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import patch_open_webui as pw  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def nested(block, spaces):
    """`block` (indented by `spaces`) inside enough `if True:` lines to be valid Python in a function."""
    head = ['async def handler(ctx, messages, title=None, user_message="", message=None, messages_map=None):',
            '    request = user = metadata = form_data = None', '    seen = {}']
    level = 4
    while level < spaces:
        head.append(' ' * level + 'if True:')
        level += 4
    tail = ['    return title']
    return '\n'.join(head) + '\n' + block + '\n'.join(tail) + '\n'


def module_of(text, folder):
    path = Path(folder) / 'm.py'
    path.write_text('async def review_memory_after_turn(**kwargs):\n    return None\n\n' + text, encoding='utf-8')
    spec = importlib.util.spec_from_file_location('m', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class OpenWebUIPatch(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.dir.cleanup()

    def patched(self, old):
        new = next(n for _, o, n in pw.PATCHES if o == old)
        return new

    def test_the_memory_review_without_a_model_raised_and_no_longer_does(self):
        old = next(o for _, o, _ in pw.PATCHES if 'review_memory_after_turn' in o)
        rest = ("                metadata=metadata,\n                form_data=form_data,\n"
                "                assistant_message=ctx.get('assistant_message') or {},\n                messages=messages,\n            )\n")
        before = module_of(nested(old + rest, 8), self.dir.name)
        with self.assertRaises(KeyError):
            asyncio.run(before.handler({}, [{'role': 'user', 'content': 'ciao'}]))
        after = module_of(nested(self.patched(old) + rest, 8), self.dir.name)
        asyncio.run(after.handler({}, [{'role': 'user', 'content': 'ciao'}]))
        asyncio.run(after.handler({'model': {'id': 'arc'}}, [{'role': 'user', 'content': 'ciao'}]))

    def test_a_fallback_title_is_the_first_line_of_the_message(self):
        old = next(o for _, o, _ in pw.PATCHES if o.lstrip().startswith('if not title:'))
        listing = 'dimmi cosa è cambiato (Routine «Controllo» sul progetto progetto-0123456789ab)\n' + '\n'.join(f'file{i}.txt' for i in range(40))
        messages = [{'role': 'user', 'content': listing}]
        before = module_of(nested(old, 28), self.dir.name)
        self.assertEqual(asyncio.run(before.handler({}, messages)), listing)
        after = module_of(nested(self.patched(old), 28), self.dir.name)
        title = asyncio.run(after.handler({}, messages))
        self.assertEqual(title, listing.splitlines()[0][:80])
        self.assertLessEqual(len(title), 80)

    def test_every_patch_matches_once_and_a_different_file_stops_the_build(self):
        site = Path(self.dir.name) / 'site'
        target = site / pw.MIDDLEWARE
        target.parent.mkdir(parents=True)
        target.write_text('# head\n' + ''.join(o for _, o, _ in pw.PATCHES) + '# tail\n', encoding='utf-8')
        self.assertEqual(pw.apply(site), [])
        text = target.read_text(encoding='utf-8')
        self.assertIn("if messages and 'model' in ctx:", text)
        self.assertIn("'data': title,", text)
        self.assertNotEqual(pw.apply(site), [], 'applied twice: the anchors are gone, the build stops')
        self.assertIn('patch_open_webui.py', (ROOT / 'scripts/bundle-open-webui.sh').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
