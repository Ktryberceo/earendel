#!/usr/bin/env python3
"""Show only the Earendel chat models in the menu. Ollama keeps every model."""

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from chat_context import CHAT_NUM_CTX, COMPACT_AT, MINIMUM_NUM_CTX, MODEL_NUM_CTX

CHAT_URL = os.environ.get("CHAT_URL", "http://127.0.0.1:47321").rstrip("/")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
EMAIL = os.environ.get("EARENDEL_EMAIL", "")
PASSWORD = os.environ.get("EARENDEL_PASSWORD", "")
CHAT_MODELS = ("qwen3.5:9b", "qwen3.8:27b", "qwen3.6:35b-coding")
TASK_MODEL = "qwen3.5:9b"
# Menu labels. The id stays the Ollama model, so the weights stay recognizable.
VISIBLE_NAMES = {
    "qwen3.5:9b": "Arc Light",
    "qwen3.8:27b": "Arc Medium",
    "qwen3.6:35b-coding": "Arc Heavy",
}
RETIRED_MODELS = ("qwen3.5:4b",)
DEFAULT_MODEL = CHAT_MODELS[0]
FILE_TOOL_ID = "write_file"
FILE_TOOL_PATH = Path(__file__).with_name("write_file_tool.py")
SEE_IMAGE_ID = "see_image"
SEE_IMAGE_PATH = Path(__file__).with_name("see_image_filter.py")
BUDGET_ID = "context_budget"
BUDGET_PATH = Path(__file__).with_name("context_budget.py")
CALCULATOR_PATH = Path(__file__).with_name("calculator.py")
REASONING_PATH = Path(__file__).with_name("reasoning.py")
FILE_SYSTEM = (
    "Sei Arc su questo Mac. Rispondi nella lingua del messaggio. "
    "Quando la richiesta dice di rispondere soltanto con un testo preciso, scrivi esattamente quel testo e fermati. "
    "Quando ti chiedono di creare, salvare o esportare un file, chiama write_file. "
    "Il file compare nella chat. Scarica chiede dove salvarlo. Non chiedere tu una cartella, "
    "non dire che lo scrivi sulla Scrivania e non spiegare come copiare il testo. "
    "Vale per testo, markdown, PDF, Word, fogli di calcolo, CSV, HTML, codice e JSON. "
    "Per un PDF, un documento Word o un foglio di calcolo, passa il testo; write_file produce il file. "
    "Dopo, indica il nome del file. "
    "Ricordi poche cose di chi parla: restano su questo Mac. "
    "Se nel messaggio c'è una foto, guardala. Se c'è già una lettura, usala. Non dire di cambiare modello. "
    "Dopo search_web scrivi la risposta e non chiudere il turno sui risultati. Per date e versioni preferisci il sito ufficiale del progetto e confronta le date tra le fonti. "
    "Per contare, elencare tutte le volte che compare qualcosa o sommare dati di un documento allegato, chiama search_document e rispondi dal suo risultato, salvo quando trovi già le cifre esatte calcolate da Earendel: allora rispondi da quelle."
)

PUBLIC_READ = [{"principal_type": "anyone", "principal_id": "*", "permission": "read"}]

ITALIAN_PROMPTS = [
    {
        "title": ["Riassumi un testo", "in poche frasi"],
        "content": "Riassumi in poche frasi quello che ti incollo.",
    },
    {
        "title": ["Cerca sul web", "e dimmi solo il punto"],
        "content": "Cerca sul web e dimmi solo il punto, in una frase.",
    },
    {
        "title": ["Fammi una nota", "da scaricare"],
        "content": "Crea una nota breve, con un titolo e tre righe.",
    },
]
ENGLISH_PROMPTS = [
    {
        "title": ["Summarize a text", "in a few sentences"],
        "content": "Summarize, in a few sentences, whatever I paste.",
    },
    {
        "title": ["Search the web", "and give me the point"],
        "content": "Search the web and give me only the point, in one sentence.",
    },
    {
        "title": ["Make a note", "I can download"],
        "content": "Create a short note, with a title and three lines.",
    },
]


def request(method, url, body=None, token=None, timeout=20):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode()
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as error:
        raw = error.read().decode()
        try:
            parsed = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            parsed = raw
        return error.code, parsed


def sign_in():
    status, payload = request(
        "POST",
        f"{CHAT_URL}/api/v1/auths/signin",
        {"email": EMAIL, "password": PASSWORD},
    )
    if status != 200 or not isinstance(payload, dict) or not payload.get("token"):
        print("Non sono riuscito a entrare nella chat per sistemare il menu.", file=sys.stderr)
        return None
    return payload["token"]


def ollama_names():
    status, payload = request("GET", f"{OLLAMA_URL}/api/tags", timeout=5)
    if status != 200 or not isinstance(payload, dict):
        return []
    names = []
    for model in payload.get("models") or []:
        name = model.get("name") or model.get("model")
        if name:
            names.append(name)
    return names


def model_body(model_id, active, with_files):
    meta = {}
    if active and with_files:
        meta["toolIds"] = [FILE_TOOL_ID]
    if active:
        meta["capabilities"] = {
            "web_search": True,
            "file_upload": True,
            "vision": True,
        }
        meta["defaultFeatureIds"] = ["web_search"]
        # The chat only uses these. The others are large schemas the model
        # reread on every message.
        meta["profile_image_url"] = "/static/favicon.png"
        meta["builtinTools"] = {
            "web_search": True,
            "memory": True,
            "files": True,
            "time": True,
            "user_input": False,
            "knowledge": False,
            "chats": False,
            "subagents": False,
            "image_generation": False,
            "code_interpreter": False,
            "notes": False,
            "channels": False,
            "tasks": False,
            "automations": False,
            "calendar": False,
            "notifications": False,
        }
    params = {}
    if active:
        # Thinking is chosen per request by the context filter. It is not a
        # property of Arc Light, Medium, or Heavy, and it is not "off" for
        # every attached file.
        params = {
            "num_ctx": MODEL_NUM_CTX.get(model_id, MINIMUM_NUM_CTX),
            "keep_alive": -1,
            "compact_token_threshold": COMPACT_AT,
            "function_calling": "native",
        }
        # Arc's instructions travel in the request (context_budget.arc_system): Open WebUI drops
        # a model's system prompt from the call after a tool result.
    body = {
        "id": model_id,
        "name": VISIBLE_NAMES.get(model_id, model_id),
        "base_model_id": None,
        "meta": meta,
        "params": params,
        "is_active": active,
        "access_grants": PUBLIC_READ if active else [],
    }
    return body


def ensure_file_tool(token):
    if not FILE_TOOL_PATH.is_file():
        print("Manca lo strumento che scrive i file.", file=sys.stderr)
        return False
    body = {
        "id": FILE_TOOL_ID,
        "name": "Scrivi un file",
        "content": file_tool_source(),
        "meta": {
            "description": "Crea un file nella chat, pronto da scaricare.",
        },
        "access_grants": PUBLIC_READ,
    }
    status, _payload = request(
        "GET",
        f"{CHAT_URL}/api/v1/tools/id/{FILE_TOOL_ID}",
        token=token,
    )
    if status == 200:
        status, payload = request(
            "POST",
            f"{CHAT_URL}/api/v1/tools/id/{FILE_TOOL_ID}/update",
            body,
            token,
        )
    else:
        status, payload = request(
            "POST",
            f"{CHAT_URL}/api/v1/tools/create",
            body,
            token,
        )
    if status != 200 or not isinstance(payload, dict):
        print("Non sono riuscito a installare lo strumento che scrive i file.", file=sys.stderr)
        return False
    return True


def ensure_vision_filter(token):
    if not SEE_IMAGE_PATH.is_file():
        print("Manca il filtro che legge le foto.", file=sys.stderr)
        return False
    body = {
        "id": SEE_IMAGE_ID,
        "name": "Vede le foto",
        "content": SEE_IMAGE_PATH.read_text(encoding="utf-8"),
        "meta": {"description": "Legge le foto allegate e le passa al modello della chat."},
    }
    status, _payload = request("GET", f"{CHAT_URL}/api/v1/functions/id/{SEE_IMAGE_ID}", token=token)
    if status == 200:
        status, payload = request(
            "POST",
            f"{CHAT_URL}/api/v1/functions/id/{SEE_IMAGE_ID}/update",
            body,
            token,
        )
    else:
        status, payload = request("POST", f"{CHAT_URL}/api/v1/functions/create", body, token)
    if status != 200 or not isinstance(payload, dict):
        print("Non sono riuscito a installare il filtro che legge le foto.", file=sys.stderr)
        return False
    if not payload.get("is_active"):
        request("POST", f"{CHAT_URL}/api/v1/functions/id/{SEE_IMAGE_ID}/toggle", token=token)
    if not payload.get("is_global"):
        request("POST", f"{CHAT_URL}/api/v1/functions/id/{SEE_IMAGE_ID}/toggle/global", token=token)
    return True


def file_tool_source():
    developer = Path(__file__).with_name('developer_intent.py').read_text(encoding='utf-8')
    frontend = Path(__file__).with_name('frontend_prototype.py').read_text(encoding='utf-8')
    contract = Path(__file__).with_name('file_contract.py').read_text(encoding='utf-8')
    contract = '\n'.join(line for line in contract.split('\n') if not line.startswith(('from frontend_prototype import ', 'from developer_intent import ')))
    writer = FILE_TOOL_PATH.read_text(encoding='utf-8')
    writer = '\n'.join(line for line in writer.split('\n') if not line.startswith(('from file_contract import ', 'from frontend_prototype import ')))
    return developer + '\n' + frontend + '\n' + contract + '\n' + writer


def budget_source():
    """The chat runs this filter by itself. The choice and the calculator go with it."""
    developer = Path(__file__).with_name('developer_intent.py').read_text(encoding='utf-8')
    frontend = Path(__file__).with_name("frontend_prototype.py").read_text(encoding="utf-8")
    contract = Path(__file__).with_name("file_contract.py").read_text(encoding="utf-8")
    contract = "\n".join(line for line in contract.split("\n") if not line.startswith(("from frontend_prototype import ", 'from developer_intent import ')))
    calculator = CALCULATOR_PATH.read_text(encoding="utf-8")
    rea = Path(__file__).with_name('rea_intent.py').read_text(encoding='utf-8')
    reasoning = REASONING_PATH.read_text(encoding="utf-8")
    budget = BUDGET_PATH.read_text(encoding="utf-8")
    budget = budget.replace("CHAT_NUM_CTX = 262144", f"CHAT_NUM_CTX = {CHAT_NUM_CTX}", 1)
    budget = budget.replace('ARC_SYSTEM = ""', f"ARC_SYSTEM = {json.dumps(FILE_SYSTEM, ensure_ascii=False)}", 1)
    reasoning = reasoning.replace("from calculator import answer_matches, extract\n", "", 1)
    reasoning = reasoning.replace("from file_contract import requested_file, file_instruction, FILE_FAILURE, restrict_text_export\n", "", 1)
    reasoning = '\n'.join(line for line in reasoning.split('\n') if not line.startswith(('from developer_intent import ', 'from rea_intent import ')))
    budget = budget.replace("from reasoning import _text_of, apply_request, choose\n", "", 1)
    budget = budget.replace("from file_contract import requested_file, SKILL_INPUT_ERROR, SKILL_UNAVAILABLE\n", "", 1)
    budget = "\n".join(line for line in budget.split("\n") if not line.startswith(("from file_contract import ", "from frontend_prototype import ", 'from developer_intent import ')))
    return developer + '\n' + rea + '\n' + frontend + "\n" + contract + "\n" + calculator + "\n" + reasoning + "\n" + budget


def ensure_budget_filter(token):
    if not BUDGET_PATH.is_file():
        print("Manca il filtro che tiene il prompt nella finestra.", file=sys.stderr)
        return False
    body = {
        "id": BUDGET_ID,
        "name": "Tiene il prompt nella finestra",
        "content": budget_source(),
        "meta": {"description": "Accorcia solo la richiesta inviata al modello. La chat salvata resta intera."},
    }
    status, _payload = request("GET", f"{CHAT_URL}/api/v1/functions/id/{BUDGET_ID}", token=token)
    if status == 200:
        status, payload = request(
            "POST",
            f"{CHAT_URL}/api/v1/functions/id/{BUDGET_ID}/update",
            body,
            token,
        )
    else:
        status, payload = request("POST", f"{CHAT_URL}/api/v1/functions/create", body, token)
    if status != 200 or not isinstance(payload, dict):
        print("Non sono riuscito a installare il filtro del contesto.", file=sys.stderr)
        return False
    if not payload.get("is_active"):
        request("POST", f"{CHAT_URL}/api/v1/functions/id/{BUDGET_ID}/toggle", token=token)
    if not payload.get("is_global"):
        request("POST", f"{CHAT_URL}/api/v1/functions/id/{BUDGET_ID}/toggle/global", token=token)
    return True


def ensure_retrieval_config(token):
    """Prefer full file text over embedding retrieval on this Mac.

    qwen3-embedding:4b plus the chat model together thrash unified memory.
    Full context keeps document questions on the chat model alone.
    """
    status, cfg = request("GET", f"{CHAT_URL}/api/v1/retrieval/config", token=token)
    if status != 200 or not isinstance(cfg, dict):
        print("Non sono riuscito a leggere la configurazione dei documenti.", file=sys.stderr)
        return False
    if cfg.get("RAG_FULL_CONTEXT") and cfg.get("BYPASS_EMBEDDING_AND_RETRIEVAL"):
        return True
    body = dict(cfg)
    body["RAG_FULL_CONTEXT"] = True
    body["BYPASS_EMBEDDING_AND_RETRIEVAL"] = True
    status, payload = request(
        "POST",
        f"{CHAT_URL}/api/v1/retrieval/config/update",
        body,
        token,
        timeout=30,
    )
    if status != 200 or not isinstance(payload, dict):
        print("Non sono riuscito a impostare il contesto pieno per i documenti.", file=sys.stderr)
        return False
    return True


def ensure(token, existing, model_id, active, with_files):
    body = model_body(model_id, active, with_files)
    if model_id in existing:
        status, payload = request(
            "POST",
            f"{CHAT_URL}/api/v1/models/model/update",
            body,
            token,
        )
    else:
        status, payload = request(
            "POST",
            f"{CHAT_URL}/api/v1/models/create",
            body,
            token,
        )
    if status != 200 or not isinstance(payload, dict):
        print(f"Menu: non ho potuto aggiornare {model_id}.", file=sys.stderr)
        return
    if payload.get("is_active") is not active:
        print(f"Menu: {model_id} non è nello stato atteso.", file=sys.stderr)


TITLE_PROMPT = """### Task:
Give this chat a short title in the same language as the user.
### Rules:
- The title comes from what the user actually wrote.
- A greeting stays a greeting. Ciao stays Ciao. Hello stays Hello.
- Do not invent a topic that is not in the message.
- Two to five words.
- No emojis and no quotation marks.
- Reply with only this JSON object: {"title":"..."}
### Chat History:
<chat_history>
{{MESSAGES:END:2}}
</chat_history>"""


def ensure_titles(token):
    status, current = request("GET", f"{CHAT_URL}/api/v1/tasks/config", token=token)
    if status != 200 or not isinstance(current, dict):
        print("Non sono riuscito a leggere i titoli.", file=sys.stderr)
        return
    current["TITLE_GENERATION_PROMPT_TEMPLATE"] = TITLE_PROMPT
    current["ENABLE_TITLE_GENERATION"] = True
    # Titles, tags and follow-ups on Light: on Heavy they would take its only slot after every
    # answer and replace the cached prompt of a long chat (a whole document reread).
    current["TASK_MODEL"] = TASK_MODEL
    status, _payload = request(
        "POST",
        f"{CHAT_URL}/api/v1/tasks/config/update",
        current,
        token,
    )
    if status != 200:
        print("Non sono riuscito a scrivere i titoli.", file=sys.stderr)


def ensure_suggestions(token):
    status, payload = request(
        "POST",
        f"{CHAT_URL}/api/v1/configs/suggestions",
        {
            "suggestions": ENGLISH_PROMPTS,
            "i18n": {
                "en-US": ENGLISH_PROMPTS,
                "en": ENGLISH_PROMPTS,
                "it-IT": ITALIAN_PROMPTS,
                "it": ITALIAN_PROMPTS,
            },
        },
        token,
    )
    if status != 200 or not isinstance(payload, dict):
        print("Non sono riuscito a scrivere i suggerimenti.", file=sys.stderr)


PSQL = ["docker", "exec", "-i", "earendel-postgres", "psql", "-U", "earendel", "-d", "earendel",
        "-v", "ON_ERROR_STOP=1"]


def run_sql(postgres, sqlite, failure):
    """Docker keeps the chat in Postgres; the chat without Docker in SQLite (EARENDEL_CHAT_DB)."""
    path = os.environ.get("EARENDEL_CHAT_DB", "")
    if path:
        import sqlite3

        try:
            if not Path(path).is_file():
                raise sqlite3.OperationalError(f"missing {path}")
            with sqlite3.connect(path, timeout=30) as db:
                db.executescript(sqlite)
        except sqlite3.Error:
            print(failure, file=sys.stderr)
        return
    import subprocess

    completed = subprocess.run(PSQL, input=postgres.encode(), capture_output=True)
    if completed.returncode != 0:
        print(failure, file=sys.stderr)


# SQLite: the same rows. A settings value that is not an object starts again from {}; "ui" is created
# when missing (jsonb_set would skip the user then, json_set does the same, so it is made first).
SQLITE_SETTINGS = (
    "CASE WHEN settings IS NULL OR json_valid(settings) = 0 OR json_type(settings) <> 'object' "
    "THEN '{}' ELSE settings END"
)


def enable_memory():
    sql = """
UPDATE config SET value = 'true'::json WHERE key = 'memories.enable';
UPDATE config SET value = 'false'::json WHERE key = 'memories.background_review.enable';
UPDATE config SET value = '5'::json WHERE key = 'memories.review_interval_turns';
UPDATE "user"
   SET settings = jsonb_set(
     CASE
       WHEN settings IS NULL OR jsonb_typeof(settings::jsonb) <> 'object' THEN '{}'::jsonb
       ELSE settings::jsonb
     END,
     '{memory}',
     'true'::jsonb
   );
"""
    sqlite = f"""
UPDATE config SET value = 'true' WHERE key = 'memories.enable';
UPDATE config SET value = 'false' WHERE key = 'memories.background_review.enable';
UPDATE config SET value = 5 WHERE key = 'memories.review_interval_turns';
UPDATE "user" SET settings = json_set({SQLITE_SETTINGS}, '$.memory', json('true'));
"""
    run_sql(sql, sqlite, "Non sono riuscito ad accendere la memoria.")


def prefer_full_file_context():
    """The window otherwise asks the model to search a file it already extracted."""
    sql = """
UPDATE "user"
   SET settings = jsonb_set(
     CASE
       WHEN settings IS NULL OR jsonb_typeof(settings::jsonb) <> 'object' THEN '{}'::jsonb
       ELSE settings::jsonb
     END,
     '{ui,defaultUploadContext}',
     '"full"'::jsonb,
     true
   );
"""
    sqlite = f"""
UPDATE "user" SET settings = {SQLITE_SETTINGS};
UPDATE "user" SET settings = json_set(settings, '$.ui', json('{{}}'))
 WHERE json_type(settings, '$.ui') IS NOT 'object';
UPDATE "user" SET settings = json_set(settings, '$.ui.defaultUploadContext', 'full');
"""
    run_sql(sql, sqlite, "Non sono riuscito a impostare il contesto pieno dei file.")


def retire_saved_model():
    """A profile can still name a model that left the menu."""
    sql = """
UPDATE "user"
   SET settings = jsonb_set(
     CASE
       WHEN settings IS NULL OR jsonb_typeof(settings::jsonb) <> 'object' THEN '{}'::jsonb
       ELSE settings::jsonb
     END,
     '{ui,models}',
     '["qwen3.5:9b"]'::jsonb
   )
 WHERE settings::jsonb #>> '{ui,models,0}' = 'qwen3.5:4b';
"""
    sqlite = """
UPDATE "user" SET settings = json_set(settings, '$.ui.models', json('["qwen3.5:9b"]'))
 WHERE json_valid(settings) AND json_extract(settings, '$.ui.models[0]') = 'qwen3.5:4b';
"""
    run_sql(sql, sqlite, "Non sono riuscito a togliere il modello ritirato dal profilo.")


def main():
    if not EMAIL or not PASSWORD:
        return 0
    token = sign_in()
    if not token:
        return 1
    failed = False
    names = ollama_names()
    available = [name for name in CHAT_MODELS if name in names]
    if not available:
        print("Nessun modello della chat è installato. Riapri Earendel per completare il download.", file=sys.stderr)
        return 1

    request(
        "POST",
        f"{CHAT_URL}/api/v1/evaluations/config",
        {"ENABLE_EVALUATION_ARENA_MODELS": False},
        token,
    )
    request(
        "POST",
        f"{CHAT_URL}/api/v1/configs/models",
        {
            # Heavy answers the chat whenever it is listed (the embedded engine answers with a
            # stand-in and a note while it downloads); Light only while Heavy is absent.
            "DEFAULT_MODELS": CHAT_MODELS[2] if CHAT_MODELS[2] in available else available[0],
            "DEFAULT_PINNED_MODELS": ",".join(available),
            "MODEL_ORDER_LIST": available,
            "DEFAULT_MODEL_METADATA": {},
            "DEFAULT_MODEL_PARAMS": {"num_ctx": MINIMUM_NUM_CTX, "compact_token_threshold": COMPACT_AT},
        },
        token,
    )

    status, records = request("GET", f"{CHAT_URL}/api/v1/models/all", token=token)
    existing = {}
    if status == 200 and isinstance(records, list):
        existing = {item.get("id"): item for item in records if isinstance(item, dict)}

    with_files = ensure_file_tool(token)
    if not with_files:
        failed = True
    if not ensure_vision_filter(token):
        failed = True
    if not ensure_budget_filter(token):
        failed = True
    if not ensure_retrieval_config(token):
        failed = True
    chosen = set(available)
    for name in dict.fromkeys([*names, *CHAT_MODELS]):
        ensure(token, existing, name, name in chosen, with_files)
    for name in RETIRED_MODELS:
        if name in existing:
            ensure(token, existing, name, False, False)

    enable_memory()
    retire_saved_model()
    prefer_full_file_context()
    try:
        from chat_context import apply_chat_context

        apply_chat_context()
    except SystemExit:
        print("Non sono riuscito a fissare la finestra di contesto.", file=sys.stderr)
        failed = True
    ensure_titles(token)
    ensure_suggestions(token)

    status, listed = request("GET", f"{CHAT_URL}/api/models?refresh=true", token=token)
    if status == 200 and isinstance(listed, dict):
        ids = [item.get("id") for item in listed.get("data") or [] if isinstance(item, dict)]
        print("Nel menu: " + (", ".join(ids) if ids else "(vuoto)"), file=sys.stderr)
    else:
        failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
