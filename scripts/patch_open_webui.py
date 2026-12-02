"""Earendel's changes to the pinned Open WebUI 0.11.4, applied by bundle-open-webui.sh after the
install. Each is an exact replacement that must match once: a different Open WebUI stops the build
instead of shipping an unpatched chat.

  python3 patch_open_webui.py <site-packages>
"""
import sys
from pathlib import Path

MIDDLEWARE = 'open_webui/utils/middleware.py'
AUDIO = 'open_webui/routers/audio.py'
CHATS = 'open_webui/routers/chats.py'

# Final22 live test. A title Open WebUI could not read from the model's answer fell back to the
# whole first message: a routine's chat was titled with a full `ls` listing. The fallback keeps the
# message's first line, at most 80 characters, and the event sends the title it saved.
FIRST_LINE = "(lambda t: (t.strip().splitlines() or [''])[0][:80])"
PROJECT_REPLY_PATCH = (
    CHATS, 'class MessageForm(BaseModel):\n    content: str\n',
    'from earendel_project_reply import register as register_project_reply\n'
    'register_project_reply(router)\n\n\nclass MessageForm(BaseModel):\n    content: str\n',
)
PATCHES = [
    # FileResponse already handles byte ranges. Let a player open the stored MIME type inline;
    # Open WebUI's explicit ?attachment=true download branch above this still takes precedence.
    ('open_webui/routers/files.py',
     "                        content_type = 'application/pdf'\n"
     "                    elif content_type != 'text/plain':\n",
     "                        content_type = 'application/pdf'\n"
     "                    elif (content_type or '').startswith(('video/', 'audio/')):\n"
     """                        headers['Content-Disposition'] = f"inline; filename*=UTF-8''{encoded_filename}"\n"""
     "                    elif content_type != 'text/plain':\n"),
    # A tool call ends the preceding streamed reasoning just as answer text does.
    (MIDDLEWARE, "                                    if delta_tool_calls:\n                                        for delta_tool_call in delta_tool_calls:",
     "                                    if delta_tool_calls:\n"
     "                                        if output and output[-1].get('type') == 'reasoning' and output[-1].get('ended_at') is None:\n"
     "                                            thought = output[-1]\n"
     "                                            thought['ended_at'] = time.time()\n"
     "                                            if thought.get('started_at') is not None:\n"
     "                                                thought['duration'] = int(thought['ended_at'] - thought['started_at'])\n"
     "                                            thought['status'] = 'completed'\n"
     "                                        for delta_tool_call in delta_tool_calls:"),
    PROJECT_REPLY_PATCH,
    ('open_webui/retrieval/loaders/pdf.py',
     '                text = page.extract_text()\n',
     '                from earendel_media import pdf_page_text\n'
     '                text = pdf_page_text(page)\n'),
    ('open_webui/retrieval/loaders/local.py',
     '            Document(\n                page_content=text,\n',
     '            Document(\n                page_content=checked_text(text),\n'),
    ('open_webui/retrieval/loaders/local.py',
     'class TextLoader:',
     'from earendel_media import checked_text\n\n\nclass TextLoader:'),
    # The host has saved the title before notifying the page. Open WebUI consumes a string
    # for chat:title, but its HTTP event endpoint previously required an object for all events.
    (CHATS, 'class EventForm(BaseModel):\n    type: str\n    data: dict\n',
     'from typing import Literal\n\n\nclass TitleEventForm(BaseModel):\n'
     "    type: Literal['chat:title']\n    data: str\n\n\n"
     'class EventForm(BaseModel):\n    type: str\n    data: dict\n'),
    (CHATS, '    form_data: EventForm,\n', '    form_data: EventForm | TitleEventForm,\n'),
    (MIDDLEWARE,
     "                            if not title:\n"
     "                                title = messages[0].get('content', user_message)\n",
     "                            if not title:\n"
     f"                                title = {FIRST_LINE}(messages[0].get('content', user_message) or '')\n"),
    (MIDDLEWARE,
     "                    if title == None and len(messages) == 2 and (not messages_map or len(messages_map) <= 2):\n"
     "                        title = messages[0].get('content', user_message)\n",
     "                    if title == None and len(messages) == 2 and (not messages_map or len(messages_map) <= 2):\n"
     f"                        title = {FIRST_LINE}(messages[0].get('content', user_message) or '')\n"),
    (MIDDLEWARE,
     "                                'type': 'chat:title',\n"
     "                                'data': message.get('content', user_message),\n",
     "                                'type': 'chat:title',\n"
     "                                'data': title,\n"),
    # Final22: every new chat logged "Error generating initial chat title", KeyError 'model': the
    # initial title's context (main.py) has no model, and the memory review at the end of the
    # handler read ctx['model']. Without a model there is nothing to review (Earendel keeps
    # Open WebUI's memories off).
    (MIDDLEWARE,
     "        if messages:\n"
     "            await review_memory_after_turn(\n"
     "                request=request,\n"
     "                user=user,\n"
     "                model=ctx['model'],\n",
     "        if messages and 'model' in ctx:\n"
     "            await review_memory_after_turn(\n"
     "                request=request,\n"
     "                user=user,\n"
     "                model=ctx['model'],\n"),
    # Final28e: the engine refused a voice chunk with a sentence in its body, and the chat showed
    # «Error transcribing chunk: External: 503, message='Service Unavailable', url='http://127.0.0.1:
    # 11434/v1/audio/transcriptions'»: aiohttp's raise_for_status releases the body before the error
    # handler reads it. The body is read first, and its message reaches the person as it is.
    (AUDIO,
     "        r.raise_for_status()\n"
     "        data = await r.json()\n"
     "\n"
     "        async with aiofiles.open(os.path.join(file_dir, f'{id}.json'), 'w') as f:\n"
     "            await f.write(JSONCodec.dumps(data))\n"
     "        return data\n"
     "    except Exception as e:\n",
     "        if r.status != 200:\n"
     "            try:\n"
     "                message = ((await r.json()).get('error') or {}).get('message')\n"
     "            except Exception:\n"
     "                message = None\n"
     "            if message:\n"
     "                raise HTTPException(status_code=r.status, detail=message)\n"
     "        r.raise_for_status()\n"
     "        data = await r.json()\n"
     "\n"
     "        async with aiofiles.open(os.path.join(file_dir, f'{id}.json'), 'w') as f:\n"
     "            await f.write(JSONCodec.dumps(data))\n"
     "        return data\n"
     "    except HTTPException:\n"
     "        raise\n"
     "    except Exception as e:\n"),
]


def apply(site):
    """Applies PATCHES under `site`; a list of problems, empty when every one matched once."""
    problems = []
    texts = {}
    for name, old, new in PATCHES:
        path = Path(site) / name
        text = texts.get(name)
        if text is None:
            try:
                text = path.read_text(encoding='utf-8')
            except OSError as error:
                problems.append(f'{name}: {error}')
                continue
        found = text.count(old)
        if found != 1:
            problems.append(f'{name}: expected one match, found {found}: {old.splitlines()[0].strip()}')
            continue
        texts[name] = text.replace(old, new)
    problems += frontend_problems(site)
    if not problems:
        for name, text in texts.items():
            (Path(site) / name).write_text(text, encoding='utf-8')
        for path, text in FRONTEND_TEXTS.items():
            path.write_text(text, encoding='utf-8')
    return problems


# Build 23 (collaudo-app, 04:38): Stop on a running project job sent nothing. Open WebUI's stopResponse
# (src/lib/components/chat/Chat.svelte) asks the server to stop the chat only when it holds task ids or
# the last answer is not done; otherwise it only ends its own stream. The job ran six more turns and
# the follow-up waited in the queue. In a saved chat Stop now always asks the server to stop it by chat
# id; the host stops every job of that chat. The compiled chunk's name changes with each build, so the
# file is found by its content.
FRONTEND = 'open_webui/frontend/_app/immutable'
STOP_OLD = 'Q=!!g()&&(q||(C==null?void 0:C.role)==="assistant"&&(C==null?void 0:C.done)!==!0);if(q||Q){if(g())'
STOP_NEW = 'Q=!!g()&&(q||(C==null?void 0:C.role)==="assistant"&&(C==null?void 0:C.done)!==!0);if(q||Q||g()){if(g())'
# final2 (2026-11-25): a correction typed in a running job's chat waited in Open WebUI's queue until the
# job ended, because submitPrompt queues every message while the last answer is not done. While the
# page holds the host job's task id (`earendel-project-…`, from the job's reply, kept in `taskIds`),
# the message is sent: the host gives it to the running job. Any other answer in progress queues as before.
QUEUE_OLD = 'const Pe=r(je).currentId?r(je).messages[r(je).currentId]:null;if(Pe&&Pe.role==="assistant"&&!Pe.done)if('
QUEUE_NEW = ('const Pe=r(je).currentId?r(je).messages[r(je).currentId]:null;if(Pe&&Pe.role==="assistant"&&!Pe.done'
             '&&!(r(Wr)??[]).some(t=>String(t).startsWith("earendel-project-")))if(')
# Live 2026-11-30 (de314b63): «about **70°C (~158°F)**» showed its asterisks. Open WebUI's
# disableSingleTilde (src/lib/utils/marked/strikethrough-extension.ts) turns a `~…~` run into ONE literal
# text token, so with two «~» approximations in a paragraph («(~8,849 m) … (~158°F)») everything between
# them, bold included, was never parsed. Only the tilde itself is literal now; the rest is read as Markdown.
TILDE_OLD = 'const t=/^~(?=\\S)([\\s\\S]*?\\S)~/.exec(r);return t?{type:"text",raw:t[0],text:t[0]}:!1'
TILDE_NEW = 'const t=/^~(?=\\S)([\\s\\S]*?\\S)~/.exec(r);return t?{type:"text",raw:"~",text:"~"}:!1'
# The group label reads a Markdown token's raw attribute. Its siblings already use Gt
# to decode attributes before displaying them as text.
GROUP_NAME_OLD = 'const ae=((Ze=ve==null?void 0:ve.attributes)==null?void 0:Ze.name)??"tool";'
GROUP_NAME_NEW = 'const ae=Gt(((Ze=ve==null?void 0:ve.attributes)==null?void 0:Ze.name)??"tool");'
# Chat.svelte submitPrompt has created the first user message. The navbar and document
# title both observe the chatTitle store; normal chat:title updates still replace this title.
TITLE_OLD = 'Vr(je,r(je).messages[Q]=Ee),r(je).currentId!==null&&'
TITLE_NEW = ('Ee.parentId===null&&typeof Ee.content==="string"&&na.set(Ee.content.trim().split(/\\n/)[0].slice(0,80)),'
             + TITLE_OLD)
DISPLAY_OLD = 'function F(n=[]){const t=[],e=[],s={},a={};'
DISPLAY_NEW = (Path(__file__).with_name('chat_reasoning.js').read_text(encoding='utf-8')
               + '\nfunction F(n=[]){return earendelChatDisplay(earendelDisplayItems(n))}'
               + DISPLAY_OLD.replace('function F(', 'function earendelDisplayItems('))
# FileItem.svelte has the actual stored file even before the saved chat's history catches up.
# Bind its reactive item to the rendered button for the loader's download and preview.
CHIP_OLD = 'n(R),z(()=>ee(R,1,`relative group ${u()??""} flex items-center'
CHIP_NEW = ('n(R),z(()=>{const item=ht();R.__earendelFile=item?.type==="file"&&item.id&&item.name?'
            '{type:"file",id:item.id,name:item.name,content_type:item.content_type}:null;'
            'window.__earendelFileRendered?.()}),z(()=>ee(R,1,`relative group ${u()??""} flex items-center')
FILE_CHIP = ('file chip identity', CHIP_OLD, CHIP_NEW)
# Chat.svelte records ordinary completion errors as a new finished assistant. Earendel can
# deny the send before forwarding it, so let its client roll back the exact optimistic pair.
CANCEL_OLD = 'fe.error={content:zt},fe.done=!0,Vr(je,r(je).messages[Q]=fe),Vr(je,r(je).currentId=Q),null'
CANCEL_NEW = ('window.__earendelRollbackCloudCancel?.(Ee,Q,r(je))?c(je,{...r(je)}):('
              + CANCEL_OLD.removesuffix(',null') + '),null')
CANCEL_PATCH = ('locally cancelled cloud turn', CANCEL_OLD, CANCEL_NEW)
# Open WebUI 0.11.4, MessageInput.svelte and IntegrationsMenu.svelte. Mount the
# composer controls on their actual trigger (one instance per input). Setters
# below are the component bindings; the native integrations tab and OAuth
# flow still own tool selection. No synthetic click opens a second dropdown.
COMPOSER_PATCHES = [
    ('integrations panel handle',
     'Fr(),Zt(),Dn(e,{get closeOnOutsideClick(){return R()}',
     'Fr(),Zt(),t.earendelExpose?.(tab=>{c(U,tab),c(A,true)}),Dn(e,{get closeOnOutsideClick(){return R()}'),
    ('composer panel binding',
     'var vt=w=>{qy(w,{get selectedModels(){return r(he)}',
     'var vt=w=>{let earendelOpen; qy(w,{earendelExpose:fn=>earendelOpen=fn,get selectedModels(){return r(he)}'),
    ('composer integration bindings',
     'var Q=ew(),Ee=v(Q);tb(Ee,',
     'var Q=ew(),Ee=v(Q);Q.earendelFeatures={'
     'get web(){return r(hi)?Xe():null},toggleWeb(){Xe(!Xe()),oe()(Xe())},'
     'get code(){return r(Rs)?Ve():null},toggleCode(){Ve(!Ve())},'
     'get image(){return r(Es)?tt():null},toggleImage(){tt(!tt())},'
     'get tools(){return r(so)},get skills(){return r(Ji)},get filters(){return !!r(Vi)?.length},'
     'open(tab){earendelOpen(tab)}};tb(Ee,')
]
FRONTEND_PATCHES = [('stopResponse condition', STOP_OLD, STOP_NEW), ('message queue condition', QUEUE_OLD, QUEUE_NEW),
                    ('single-tilde text', TILDE_OLD, TILDE_NEW), ('grouped tool name', GROUP_NAME_OLD, GROUP_NAME_NEW),
                    ('chat reasoning disclosure', DISPLAY_OLD, DISPLAY_NEW), ('first chat title', TITLE_OLD, TITLE_NEW), FILE_CHIP, CANCEL_PATCH] + COMPOSER_PATCHES
FRONTEND_TEXTS = {}


def frontend_problems(site, patches=FRONTEND_PATCHES):
    """Finds the one compiled file with each condition (stopResponse, the message queue, the
    single-tilde tokenizer) and prepares its change."""
    FRONTEND_TEXTS.clear()
    folder = Path(site) / FRONTEND
    if not folder.is_dir():
        return [f'{FRONTEND}: not found']
    texts = {path: path.read_text(encoding='utf-8', errors='replace') for path in sorted(folder.rglob('*.js'))}
    problems = []
    for name, old, new in patches:
        found = [(path, text.count(old)) for path, text in texts.items() if old in text]
        if (name, old, new) in [FILE_CHIP, CANCEL_PATCH, *COMPOSER_PATCHES] and not found and sum(text.count(new) for text in texts.values()) == 1:
            continue
        if len(found) != 1 or found[0][1] != 1:
            problems.append(f'{FRONTEND}: expected one {name}, found {sum(c for _, c in found)} in {len(found)} files')
            continue
        path = found[0][0]
        texts[path] = texts[path].replace(old, new)
        FRONTEND_TEXTS[path] = texts[path]
    if problems:
        FRONTEND_TEXTS.clear()
    return problems


if __name__ == '__main__':
    if sys.argv[1:2] in (['--file-chip'], ['--composer']):
        # A local build may reuse a previously patched Open WebUI bundle.
        trouble = frontend_problems(sys.argv[2], COMPOSER_PATCHES if sys.argv[1] == "--composer" else [FILE_CHIP, CANCEL_PATCH])
        if not trouble:
            for path, text in FRONTEND_TEXTS.items():
                path.write_text(text, encoding='utf-8')
    else:
        trouble = apply(sys.argv[1])
    for line in trouble:
        print(f'patch_open_webui: {line}', file=sys.stderr)
    sys.exit(1 if trouble else 0)
