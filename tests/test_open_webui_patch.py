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


class Response:
    """aiohttp's ClientResponse as `_transcribe_openai` uses it: raise_for_status releases the body
    first, so a later json() fails, as in aiohttp 3.13."""

    def __init__(self, status, body):
        self.status, self.body, self.released = status, body, False

    def raise_for_status(self):
        if self.status >= 400:
            self.released = True
            raise RuntimeError(f"{self.status}, message='Service Unavailable', url='http://127.0.0.1:11434/v1/audio/transcriptions'")

    async def json(self):
        if self.released:
            raise RuntimeError('Connection closed')
        return self.body


AUDIO_STUBS = """import json, os
class HTTPException(Exception):
    def __init__(self, status_code, detail):
        super().__init__(detail)
        self.status_code, self.detail = status_code, detail
class log:
    @staticmethod
    def exception(e):
        pass
class JSONCodec:
    dumps = staticmethod(json.dumps)
class _File:
    async def __aenter__(self):
        return self
    async def __aexit__(self, *a):
        return False
    async def write(self, text):
        pass
class aiofiles:
    @staticmethod
    def open(*a):
        return _File()
"""


def transcription_module(block, folder):
    """`block` as the tail of `_transcribe_openai`'s try, with the rest of its error handler."""
    rest = ("        log.exception(e)\n        detail = None\n        if r is not None:\n            try:\n"
            "                res = await r.json()\n                if 'error' in res:\n"
            "                    detail = f'External: {res[\"error\"].get(\"message\", \"\")}'\n"
            "            except Exception:\n                detail = f'External: {e}'\n"
            "        raise Exception(detail if detail else 'Open WebUI: Server Connection Error')\n")
    text = AUDIO_STUBS + "async def handler(r, file_dir='/tmp', id='x'):\n    try:\n        pass\n" + block + rest
    path = Path(folder) / 'audio_m.py'
    path.write_text(text, encoding='utf-8')
    spec = importlib.util.spec_from_file_location('audio_m', path)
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

    def test_first_tool_delta_stops_the_reasoning_clock_once(self):
        import textwrap
        from types import SimpleNamespace
        old = next(old for _, old, _ in pw.PATCHES if 'if delta_tool_calls:' in old)
        thought = {'type': 'reasoning', 'started_at': 13.5}
        context = {'time': SimpleNamespace(time=lambda: 21.25), 'delta_tool_calls': [{}], 'output': [thought]}
        update = textwrap.dedent(self.patched(old)) + '\n        pass'
        exec(update, context)
        self.assertEqual((thought['duration'], thought['status']), (7, 'completed'))
        context['time'].time = lambda: 25.0
        exec(update, context)
        self.assertEqual(thought['ended_at'], 21.25)

    def test_only_the_first_submit_sets_the_page_title(self):
        import subprocess
        code = pw.TITLE_NEW.removesuffix(pw.TITLE_OLD).rstrip(',')
        script = ("const titles=[],na={set:title=>titles.push(title)};"
                  "for(const Ee of [{parentId:null,content:' My question\\nsecond line'},{parentId:'first',content:'Follow-up'}]){"
                  + code + "}console.log(JSON.stringify(titles));")
        self.assertEqual(subprocess.check_output(['node', '-e', script], text=True).strip(), '["My question"]')

    def test_title_event_accepts_the_saved_string_and_keeps_other_events_structured(self):
        # Run the route's patched annotations without requiring the bundled Pydantic.
        from typing import get_args, get_origin, Literal
        source = 'class EventForm(BaseModel):\n    type: str\n    data: dict\n'
        signature = '    form_data: EventForm,\n'
        for file, old, new in pw.PATCHES:
            if file == pw.CHATS:
                source = source.replace(old, new)
                signature = signature.replace(old, new)
        scope = {'BaseModel': object}
        exec(source, scope)
        models = eval(signature.strip().removeprefix('form_data: ').rstrip(','), scope)
        def accepts(kind, data):
            for model in get_args(models) or (models,):
                fields = model.__annotations__
                if get_origin(fields['type']) is Literal and kind not in get_args(fields['type']):
                    continue
                if isinstance(data, fields['data']):
                    return True
            return False
        self.assertTrue(accepts('chat:title', 'Monthly budget'))
        self.assertTrue(accepts('status', {'done': True}))
        self.assertFalse(accepts('status', 'Monthly budget'))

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

    def test_the_engine_s_refusal_reaches_the_person_instead_of_aiohttp_s_status_line(self):
        old = next(o for name, o, _ in pw.PATCHES if name == pw.AUDIO)
        refusal = 'Arc non riesce ad ascoltare adesso: la memoria del Mac è piena. Riprova tra poco, o scrivi il messaggio.'
        before = transcription_module(old, self.dir.name)
        with self.assertRaises(Exception) as raised:
            asyncio.run(before.handler(Response(503, {'error': {'message': refusal}})))
        self.assertIn("503, message='Service Unavailable'", str(raised.exception), 'the live toast, final28e')
        after = transcription_module(self.patched(old), self.dir.name)
        with self.assertRaises(after.HTTPException) as raised:
            asyncio.run(after.handler(Response(503, {'error': {'message': refusal}})))
        self.assertEqual((raised.exception.status_code, raised.exception.detail), (503, refusal))
        # Without a message the error is Open WebUI's own, as before; a 200 is the transcription.
        with self.assertRaises(Exception) as raised:
            asyncio.run(after.handler(Response(502, {'detail': 'x'})))
        self.assertNotIsInstance(raised.exception, after.HTTPException)
        self.assertEqual(asyncio.run(after.handler(Response(200, {'text': 'ciao'}))), {'text': 'ciao'})

    def test_every_patch_matches_once_and_a_different_file_stops_the_build(self):
        site = Path(self.dir.name) / 'site'
        for name in {n for n, _, _ in pw.PATCHES}:
            target = site / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text('# head\n' + ''.join(o for n, o, _ in pw.PATCHES if n == name) + '# tail\n', encoding='utf-8')
        chunk = site / pw.FRONTEND / 'chunks' / 'Ab12Cd.js'
        chunk.parent.mkdir(parents=True, exist_ok=True)
        chunk.write_text('const a=1;' + pw.STOP_OLD + 'await Ip(localStorage.token,g())}' + pw.QUEUE_OLD + 'x){}', encoding='utf-8')
        (site / pw.FRONTEND / 'chunks' / 'Other.js').write_text('const b=2;' + pw.CHIP_OLD, encoding='utf-8')
        markdown = site / pw.FRONTEND / 'chunks' / 'Md34Ef.js'
        markdown.write_text('const mT={tokenizer:{del(r){' + pw.TILDE_OLD + '}}};' + pw.GROUP_NAME_OLD + pw.DISPLAY_OLD + pw.TITLE_OLD + pw.CANCEL_OLD, encoding='utf-8')
        composer = site / pw.FRONTEND / 'chunks' / 'Composer.js'
        composer.write_text(';'.join(old for _, old, _ in pw.COMPOSER_PATCHES))
        self.assertEqual(pw.apply(site), [])
        for _, _, replacement in pw.COMPOSER_PATCHES:
            self.assertIn(replacement, composer.read_text())
        self.assertIn(pw.TILDE_NEW, markdown.read_text(encoding='utf-8'))
        self.assertIn('if(q||Q||g()){if(g())', chunk.read_text(encoding='utf-8'))
        self.assertIn('startsWith("earendel-project-")', chunk.read_text(encoding='utf-8'))
        self.assertIn('except HTTPException:', (site / pw.AUDIO).read_text(encoding='utf-8'))
        target = site / pw.MIDDLEWARE
        text = target.read_text(encoding='utf-8')
        self.assertIn("if messages and 'model' in ctx:", text)
        self.assertIn("'data': title,", text)
        self.assertNotEqual(pw.apply(site), [], 'applied twice: the anchors are gone, the build stops')
        self.assertIn('patch_open_webui.py', (ROOT / 'scripts/bundle-open-webui.sh').read_text(encoding='utf-8'))


    def test_reused_file_chip_bundle_is_idempotent(self):
        import subprocess
        site = Path(self.dir.name) / 'cached'
        chunk = site / pw.FRONTEND / 'chunks' / 'CZdNvlo5.js'
        chunk.parent.mkdir(parents=True)
        chunk.write_text(pw.CHIP_OLD + pw.CANCEL_OLD, encoding='utf-8')
        command = [sys.executable, pw.__file__, '--file-chip', str(site)]
        subprocess.run(command, check=True)
        self.assertEqual(chunk.read_text(), pw.CHIP_NEW + pw.CANCEL_NEW)
        first = chunk.stat().st_mtime_ns
        subprocess.run(command, check=True)
        self.assertEqual(chunk.stat().st_mtime_ns, first)

    def test_explored_displays_the_decoded_name_once(self):
        import subprocess
        anchor = 'const ae=((Ze=ve==null?void 0:ve.attributes)==null?void 0:Ze.name)??"tool";'
        code = next((new for _, old, new in pw.FRONTEND_PATCHES if old == anchor), anchor)
        # Gt is the pinned chunk's HTML-entity decoder, already used for arguments and results.
        script = ("const Gt=s=>s.replaceAll('&quot;', '\"').replaceAll('&amp;', '&');"
                  "const ve={attributes:{name:'ls &quot;A &amp; B&quot; &amp;quot;'}}; let Ze;"
                  + code + "process.stdout.write(ae)")
        result = subprocess.check_output(['node', '-e', script], text=True)
        self.assertEqual(result, 'ls "A & B" &quot;')

    def test_stop_always_asks_the_server_to_stop_a_saved_chat(self):
        """Build 23: Stop on a project job sent nothing, because Open WebUI asked the server only with
        task ids or an answer not done. The condition, run as JavaScript: a saved chat always stops."""
        import shutil, subprocess
        node = shutil.which('node')
        if not node:
            self.skipTest('node not installed')
        cond = lambda text: text[text.index('if(') + 3:text.index('){if(g())')]
        script = ('const g=()=>CHAT;let r=[];for(const [q,done] of [[false,true],[true,true],[false,false]]){'
                  'const C={role:"assistant",done};const Q=!!g()&&(q||(C==null?void 0:C.role)==="assistant"&&(C==null?void 0:C.done)!==!0);'
                  'r.push((COND)?1:0)}console.log(r.join(""))')
        run = lambda text, chat: subprocess.run([node, '-e', script.replace('COND', cond(text)).replace('CHAT', chat)],
                                                capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(run(pw.STOP_OLD, '"c1"'), '011', 'before: a done answer without task ids sent no stop')
        self.assertEqual(run(pw.STOP_NEW, '"c1"'), '111')
        self.assertEqual(run(pw.STOP_NEW, '""'), '010', 'no saved chat: as before')

    def test_the_stop_patch_matches_the_pinned_bundle_when_it_is_on_this_mac(self):
        site = Path('/Volumes/M2 990 PRO/Earendel-builds/dist-lavori-veloci-23/Earendel.app/Contents/Resources/open-webui/site-packages')
        if not (site / pw.FRONTEND).is_dir():
            self.skipTest('the pinned bundle is not on this Mac')
        self.assertEqual(pw.frontend_problems(site), [])
        # Both conditions are in Chat.svelte's chunk (the single-tilde tokenizer is in another).
        text = next(t for t in pw.FRONTEND_TEXTS.values() if pw.STOP_NEW in t)
        self.assertIn(pw.STOP_NEW, text)
        self.assertIn(pw.QUEUE_NEW, text)
        # The page keeps the job's task ids in the same variable the patch reads.
        self.assertIn('C.length>0&&c(Wr,[...r(Wr)??[],...C])', text)

    def test_a_message_in_a_running_job_s_chat_is_sent_and_any_other_answer_still_queues(self):
        """final2: a correction in a running job's chat waited in Open WebUI's queue until the job
        ended. The condition, run as JavaScript."""
        import shutil, subprocess
        node = shutil.which('node')
        if not node:
            self.skipTest('node not installed')
        prefix = 'const Pe=r(je).currentId?r(je).messages[r(je).currentId]:null;'
        cond = lambda text: text[len(prefix) + 3:text.rindex(')if(')]
        script = ('const r=x=>x;let out=[];for(const [done,tasks] of [[false,["earendel-project-ab12"]],[false,["t-1"]],[false,null],[true,["earendel-project-ab12"]]]){'
                  'const Pe={role:"assistant",done};const Wr=tasks;out.push((COND)?"q":"s")}console.log(out.join(""))')
        run = lambda text: subprocess.run([node, '-e', script.replace('COND', cond(text))], capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(run(pw.QUEUE_OLD), 'qqqs', 'before: queued while the job ran')
        self.assertEqual(run(pw.QUEUE_NEW), 'sqqs', 'the job\'s chat sends; an ordinary answer in progress queues')

    def test_bold_after_a_tilde_approximation_is_bold(self):
        """Live 2026-11-30 (de314b63): «**70°C (~158°F)**» showed its asterisks. The answer's own text,
        lexed by the marked 9.1.6 Open WebUI ships (taken from the bundle's source map) with Open WebUI's
        compiled single-tilde tokenizer, before and after the patch."""
        import json, shutil, subprocess
        node = shutil.which('node')
        chunks = Path('/Volumes/M2 990 PRO/Earendel-builds/dist-alpha-de314b63/Earendel.app/Contents/Resources/'
                      'open-webui/site-packages') / pw.FRONTEND / 'chunks'
        if not node or not chunks.is_dir():
            self.skipTest('node or the pinned bundle is not on this Mac')
        tokenizer = next(p for p in chunks.glob('*.js') if pw.TILDE_OLD in p.read_text(encoding='utf-8', errors='replace'))
        maps = [json.loads(p.read_text(encoding='utf-8')) for p in chunks.glob('*.js.map') if 'marked.esm.js' in p.read_text(encoding='utf-8')]
        marked = next(c for m in maps for s, c in zip(m['sources'], m['sourcesContent']) if s.endswith('marked/lib/marked.esm.js'))
        self.assertIn('marked v9.1.6', marked)
        (Path(self.dir.name) / 'marked.mjs').write_text(marked, encoding='utf-8')
        answer = ("At the top of Mount Everest (~8,849 m), atmospheric pressure is roughly one-third of sea level's, "
                  "so water boils at about **70°C (~158°F)** — commonly cited around 68–71°C.")

        def html(body):
            script = Path(self.dir.name) / 'run.mjs'
            script.write_text("import { marked } from './marked.mjs';\n"
                              "const mT={tokenizer:{del(r){const e=/^~~(?=\\S)([\\s\\S]*?\\S)~~/.exec(r);if(e)return{type:\"del\","
                              "raw:e[0],text:e[1],tokens:this.lexer.inlineTokens(e[1])};" + body + "}}};\nmarked.use(mT);\n"
                              "for (const s of process.argv.slice(2)) console.log(marked.parseInline(s));\n", encoding='utf-8')
            return subprocess.run([node, str(script), answer, 'a ~~gone~~ b', '~one~ two'], capture_output=True, text=True, check=True).stdout.splitlines()

        self.assertIn(pw.TILDE_OLD, tokenizer.read_text(encoding='utf-8'), 'the anchor is Open WebUI\'s own compiled code')
        before = html(pw.TILDE_OLD)
        self.assertIn('**70°C (~158°F)**', before[0], 'before: the asterisks reached the page')
        after = html(pw.TILDE_NEW)
        self.assertIn('<strong>70°C (~158°F)</strong>', after[0])
        self.assertIn('(~8,849 m)', after[0], 'a lone tilde stays a tilde')
        self.assertEqual(after[1:], ['a <del>gone</del> b', '~one~ two'], 'double tildes strike, single ones do not')


if __name__ == '__main__':
    unittest.main()
