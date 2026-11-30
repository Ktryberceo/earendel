"""
title: Scrivi un file
author: Earendel
description: Crea un file nella chat, pronto da scaricare.
version: 0.1.0
"""

import asyncio
import csv
import hashlib
import io
import json
import mimetypes
import os
import re
import threading
import uuid
import zipfile
from xml.sax.saxutils import escape as xml_escape

from file_contract import requested_file, SKILL_ID, SKILL_VERSION, earendel_english
from frontend_prototype import FRONTEND_ID, render_prototype

try:  # next to Open WebUI in the chat bundle (scripts/earendel_tabular.py)
    import earendel_tabular
except ImportError:  # an older bundle: tables are searched as stored
    earendel_tabular = None

MAX_CHARS = 1_500_000
WRITTEN = {}
IN_FLIGHT = {}
WRITE_GUARD = threading.Lock()


SEARCH_LINES = 60
WHERE_LINES = 5
# A cut result also lists every line found (number and start) while the list stays this short.
ALL_LINES_CHARS = 6000
# Open WebUI's own reader of the chat's files (it checks the person may read each one); tests replace it.
ACCESSIBLE_FILES = None
# The text of an uploaded file as the person wrote it (file -> str or None); tests replace it.
ORIGINAL_TEXT = None
TABLE_SUFFIXES = ('.csv', '.tsv')
# The local path of an uploaded file (file -> str or None) and the host's table engine
# (path, name, sql, limit -> dict or None); tests replace them.
STORED_PATH = None
HOST_TABLE = None


FILE_ID_KEY = 'earendel_file_id'


def chat_files(files):
    """The chat's files as Open WebUI's reader wants them: the chat filter gave a table's item its
    card or sample as text and kept the file's id (context_budget.FILE_ID_KEY); that item is a file
    again here, so the reader still checks the person may read it."""
    out = []
    for item in files or []:
        if isinstance(item, dict) and item.get('type') == 'text' and item.get(FILE_ID_KEY):
            out.append({'type': 'file', 'id': item[FILE_ID_KEY], 'name': item.get('name')})
        else:
            out.append(item)
    return out


def stored_path(file):
    """Where Open WebUI keeps the uploaded file on this Mac; None when unknown."""
    if STORED_PATH is not None:
        return STORED_PATH(file)
    try:
        from open_webui.storage.provider import Storage
        return Storage.get_file(file.path)
    except Exception:
        return None


def original_text(file):
    """The uploaded file's own text, read through Open WebUI's storage; None when unreadable."""
    if ORIGINAL_TEXT is not None:
        return ORIGINAL_TEXT(file)
    try:
        from open_webui.storage.provider import Storage
        with open(Storage.get_file(file.path), 'rb') as handle:
            raw = handle.read(MAX_CHARS * 4)
    except Exception:
        return None
    for encoding in ('utf-8-sig', 'cp1252'):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return None


def search_table(original, text, also, ignore_case, offset=0, last=None, where=None, today=None):
    """A table searched on its own rows: each line found keeps its text and gets its cells.

    The name of a column takes every row (filtered by `also` and `where`), and the numeric columns of
    all the rows found, not only those shown, are summed exactly in "totals". `where` keeps rows by a
    number, a date or a value (earendel_tabular.conditions); live final28f: «quanto è oltre 90 giorni»
    over 874 rows is a condition, not a word to find."""
    sep = earendel_tabular.delimiter(original)
    if sep is None:
        return None
    body = original.lstrip('\ufeff').replace('\r\n', '\n')
    columns = earendel_tabular.parse(body.split('\n', 1)[0], sep)['columns']
    fold = (lambda value: value.casefold()) if ignore_case else (lambda value: value)
    every_row = any(fold(name) == fold(text.strip()) for name in columns)
    keep = None
    if where and where.strip():
        rule = earendel_tabular.conditions(where, columns, earendel_tabular.parse(original, sep)['rows'], today)
        if isinstance(rule, str):
            return {'columns': columns, 'text': text, 'where': where, 'occurrences': 0, 'lines_found': 0, 'lines': [],
                    'truncated': False, 'first': None, 'last': None, 'error': rule, 'note': rule}
        keep = lambda number, line: number > 1 and rule(earendel_tabular.parse_line(line, sep, columns))
    # A column's total over conditions: the totals are the answer, a few rows show what was kept (with
    # 60 rows and their cells one call was about 46,000 characters to read).
    limit = WHERE_LINES if keep is not None and every_row else SEARCH_LINES
    found = search_text(body, text, also, ignore_case, limit=limit, offset=offset, last=last, every_row=every_row, keep=keep)
    if keep is not None:
        found['where'] = where
        found.pop('all_lines', None)
    for line in [*found['lines'], found['first'], found['last']]:
        if line and line['line'] > 1 and 'cells' not in line:
            line['cells'] = earendel_tabular.parse_line(line['text'], sep, columns)
    _, matches = _matches(body, text, also, ignore_case, every_row, keep)
    rows = [earendel_tabular.parse_line(line, sep, columns) for number, line in matches if number > 1]
    sums = earendel_tabular.totals(columns, rows)
    notes = [found['note']] if found.get('note') else []
    if sums:
        found['totals'] = sums
        notes.append(say(TOTALS_NOTE).format(len(rows)))
    elif not matches:
        notes.append(say(NO_ROWS_NOTE).format(", ".join(columns)))
    if notes:
        found['note'] = ' '.join(notes)
    return {'columns': columns, **found}


def _count(value, default, highest):
    try:
        value = int(value)
    except (TypeError, ValueError):
        return default
    return min(max(value, 0), highest)


def _matches(content, text, also=None, ignore_case=True, every_row=False, keep=None):
    """(occurrences, [(line number, line)]) of `text`; with `every_row`, every non-empty line after
    the first (a table's rows, asked by column name), each counted once."""
    fold = (lambda value: value.casefold()) if ignore_case else (lambda value: value)
    needle, extra = fold(text), fold(also) if also else None
    occurrences, matches = 0, []
    for number, line in enumerate(content.split('\n'), 1):
        folded = fold(line)
        if every_row:
            if number == 1 or not line.strip() or (extra and extra not in folded):
                continue
            occurrences += 1
        elif needle not in folded or (extra and extra not in folded):
            continue
        else:
            occurrences += folded.count(needle)
        if keep is not None and not keep(number, line):
            occurrences -= 1 if every_row else folded.count(needle)
            continue
        matches.append((number, line))
    return occurrences, matches


def search_text(content, text, also=None, ignore_case=True, limit=SEARCH_LINES, offset=0, last=None, every_row=False, keep=None):
    """Exact occurrences of `text` in `content`, line by line; with `also`, only lines containing it too.

    At most `limit` lines are shown, from `offset` on (or the `last` ones). The first and the last line
    found are always given, and a cut result says how to get the rest: on 2026-10-30 a model read the
    60th of 61 lines as the last one and answered "Sezione 59" for the highest section."""
    occurrences, matches = _matches(content, text, also, ignore_case, every_row, keep)
    found = len(matches)
    last = _count(last, 0, limit)
    start = max(found - last, 0) if last else _count(offset, 0, found)
    window = matches[start:start + (last or limit)]
    entry = lambda match: {'line': match[0], 'text': match[1][:400]}
    result = {'text': text, 'also': also, 'occurrences': occurrences, 'lines_found': found,
              'lines': [entry(m) for m in window], 'truncated': len(window) < found,
              'first': entry(matches[0]) if matches else None,
              'last': entry(matches[-1]) if matches else None,
              'shown': {'from': start + 1 if window else 0, 'to': start + len(window), 'of': found}}
    if result['truncated']:
        after = start + len(window)
        more = (say(MORE_NEXT).format(after, min(limit, found)) if after < found else say(MORE_FIRST))
        result['note'] = say(PARTIAL_NOTE).format(result["shown"]["from"], result["shown"]["to"], found, more)
        compact = [f'{number}: {line[:60]}' for number, line in matches]
        if sum(len(item) for item in compact) <= ALL_LINES_CHARS:
            result['all_lines'] = compact
    return result


TOTALS_NOTE = 'Le somme in "totals" sono somme esatte calcolate su tutte le {} righe trovate, anche quelle non mostrate: usale così come sono.'
NO_ROWS_NOTE = ('Nessuna riga trovata: nessun totale calcolato, non dare numeri come calcolati dal file. '
                'Colonne: {}; per sommare una colonna cerca il suo nome, con also per filtrare (per esempio un anno).')
MORE_NEXT = 'offset={} (le successive) oppure last={} (le ultime)'
MORE_FIRST = 'offset=0 (dalla prima)'
PARTIAL_NOTE = ('Risultato parziale: mostrate le righe trovate da {} a {} su {}. La prima e l\'ultima riga trovata sono in "first" '
                'e "last". Per le altre richiama search_document con {}.')
NO_TABLE = ("Nessuna tabella allegata (CSV, TSV, Excel, XML) in questa chat. Non dare cifre: "
            "di' alla persona che la tabella non si è potuta leggere.")
NO_ENGINE = ("Il motore delle tabelle di Earendel non risponde ora. Non dare cifre: di' alla "
             "persona che la tabella non si è potuta interrogare.")
UNPREPARED = "Non riesco a preparare la tabella: {}. Dillo alla persona con queste parole e non dare cifre."
NOT_SAVED = "Non ho creato il file: il salvataggio nella chat non è riuscito."
UNAVAILABLE_FORMAT = ('Non ho creato il file: il formato {} non si può creare qui. Posso crearlo in PDF, Word (.docx), '
                      'Excel (.xlsx), CSV, Markdown (.md) o testo (.txt).')
NO_PPTX = ('Non ho creato il file: PowerPoint (.pptx) non è disponibile qui. Posso fare la presentazione in PDF '
           '(una pagina per diapositiva, separate da una riga ---) o in Word (.docx).')
PDF_UNREADABLE = 'Non ho creato il file: il PDF prodotto non si riapre con il suo testo.'
CREATED_NOTE = ('Il file {name} esiste ed è allegato alla risposta: non chiamare di nuovo write_file per questo file. '
                'Nella risposta metti questo link, che lo apre: [{name}]({link})')
# What the tools answer the model and the person in the English app (2026-11-29), keyed by the Italian.
ENGLISH = {
    TOTALS_NOTE: 'The sums in "totals" are exact sums over all {} rows found, the ones not shown included: use them as they are.',
    NO_ROWS_NOTE: 'No row found: no total computed, do not give numbers as computed from the file. '
                  'Columns: {}; to add up a column search for its name, with also to filter (for example a year).',
    MORE_NEXT: 'offset={} (the next ones) or last={} (the last ones)',
    MORE_FIRST: 'offset=0 (from the first)',
    PARTIAL_NOTE: 'Partial result: showing the rows found from {} to {} of {}. The first and the last row found are in "first" '
                  'and "last". For the others call search_document again with {}.',
    'Serve il testo da cercare.': 'The text to search for is needed.',
    'Nessun documento allegato da leggere in questa chat.': 'No attached document to read in this chat.',
    NO_TABLE: 'No attached table (CSV, TSV, Excel, XML) in this chat. Give no figures: tell the person the table could not be read.',
    NO_ENGINE: "Earendel's table engine is not answering now. Give no figures: tell the person the table could not be queried.",
    UNPREPARED: 'I cannot prepare the table: {}. Tell the person in these words and give no figures.',
    'Non ho creato il file: manca il contenuto completo.': 'I did not create the file: the complete content is missing.',
    "Non ho creato il file: manca l'utente della chat.": "I did not create the file: the chat's user is missing.",
    NOT_SAVED: 'I did not create the file: saving in the chat failed.',
    UNAVAILABLE_FORMAT: 'I did not create the file: the {} format cannot be made here. I can make it as PDF, Word (.docx), '
                        'Excel (.xlsx), CSV, Markdown (.md) or text (.txt).',
    NO_PPTX: 'I did not create the file: PowerPoint (.pptx) is not available here. I can make the presentation as PDF '
             '(one page per slide, separated by a --- line) or as Word (.docx).',
    PDF_UNREADABLE: 'I did not create the file: the PDF produced does not open again with its text.',
    CREATED_NOTE: 'The file {name} exists and is attached to the answer: do not call write_file again for this file. '
                  'Put this link, which opens it, in your answer: [{name}]({link})',
    'Non ho creato niente: serve un nome di file, per esempio nota.txt.': 'I created nothing: a file name is needed, for example note.txt.',
    'Non ho creato niente: il testo è troppo lungo.': 'I created nothing: the text is too long.',
}


def say(text):
    """`text` in Earendel's language: its English in English, the Italian as given otherwise."""
    return ENGLISH.get(text, text) if earendel_english() else text


class Tools:
    async def search_document(
        self,
        text: str,
        also: str | None = None,
        ignore_case: bool = True,
        offset: int = 0,
        last: int | None = None,
        where: str | None = None,
        __files__=None,
        __user__=None,
    ) -> str:
        """
        Cerca un testo esatto nei documenti allegati alla chat e conta le occorrenze, con le righe trovate. In una tabella dà anche le somme esatte delle colonne numeriche delle righe trovate. Usalo sempre per contare, elencare tutte le volte che compare qualcosa o sommare dati di un documento allegato: rispondi dal risultato, non contare a occhio.
        :param text: Il testo da cercare, per esempio il nome di una ditta o di una persona; in una tabella, il nome di una colonna prende tutte le righe
        :param also: Facoltativo: un secondo testo che deve stare sulla stessa riga, per esempio un anno come 2016
        :param ignore_case: Se ignorare maiuscole e minuscole (di solito sì)
        :param offset: Facoltativo: quante righe trovate saltare, per leggere il seguito di un risultato parziale
        :param last: Facoltativo: mostra solo le ultime N righe trovate
        :param where: Facoltativo, solo per le tabelle: tiene le righe che rispettano condizioni "colonna operatore valore" separate da ";", con = != > >= < <= e un numero, una data (gg/mm/aaaa o oggi) o un testo, per esempio "Importo > 100; Data < oggi"
        """
        if not isinstance(text, str) or not text.strip():
            return json.dumps({'error': say('Serve il testo da cercare.')})
        accessible = ACCESSIBLE_FILES
        if accessible is None:
            from open_webui.tools.builtin import _get_accessible_chat_files as accessible
        files = await accessible(chat_files(__files__), __user__)
        results = []
        for item, file in files:
            content = (file.data or {}).get('content') or ''
            name = item.get('name') or file.filename or ''
            # A table is searched on the file's own rows: the stored extraction may have split
            # them (Open WebUI's comma-only CSV loader, before serve.py replaced it).
            if earendel_tabular is not None and name.lower().endswith(TABLE_SUFFIXES):
                original = await asyncio.to_thread(original_text, file)
                table = original and await asyncio.to_thread(search_table, original, text, also, ignore_case, offset, last, where)
                if table:
                    results.append({'name': name, **table})
                    continue
            if content:
                found = await asyncio.to_thread(search_text, content, text, also, ignore_case, SEARCH_LINES, offset, last)
                results.append({'name': item.get('name') or file.filename, **found})
        if not results:
            return json.dumps({'error': say('Nessun documento allegato da leggere in questa chat.')}, ensure_ascii=False)
        summary = {'files': results, 'occurrences': sum(r['occurrences'] for r in results),
                   'lines_found': sum(r['lines_found'] for r in results),
                   'truncated': any(r['truncated'] for r in results)}
        notes = [f"{r['name']}: {r['note']}" for r in results if r.get('note')]
        if notes:
            summary['note'] = ' '.join(notes)
        return json.dumps(summary, ensure_ascii=False)

    async def query_table(
        self,
        sql: str | None = None,
        file: str | None = None,
        limit: int | None = None,
        __files__=None,
        __user__=None,
        __event_emitter__=None,
        __metadata__=None,
    ) -> str:
        """
        Risponde da una tabella allegata (CSV, TSV, Excel, XML) di qualunque dimensione senza leggerla tutta: senza sql dà colonne, tipi e prime righe; con sql esegue una SELECT (DuckDB) su tutte le righe e dà risultati esatti. Usalo per ogni totale, conteggio, classifica, filtro o raggruppamento per data su una tabella, e rispondi dal risultato. Se c'è una colonna di valuta, filtra o raggruppa per valuta; se il risultato porta un avviso, riferiscilo.
        :param sql: Una SELECT sulla tabella t (in un Excel, sui nomi dei fogli dati dalla scheda), nomi di colonna tra virgolette doppie, per esempio SELECT "Cliente", sum("Importo") FROM t GROUP BY ALL ORDER BY 2 DESC LIMIT 10; date: "Scadenza" < oggi() - INTERVAL 90 DAY
        :param file: Facoltativo: il nome del file, se sono allegate più tabelle
        :param limit: Facoltativo: quante righe mostrare, al massimo 200
        """
        accessible = ACCESSIBLE_FILES
        if accessible is None:
            from open_webui.tools.builtin import _get_accessible_chat_files as accessible
        found = [(item, f) for item, f in await accessible(chat_files(__files__), __user__)
                 if earendel_tabular is not None and earendel_tabular.is_table_name(item.get('name') or f.filename or '')]
        if not found:
            return json.dumps({'error': say(NO_TABLE)}, ensure_ascii=False)
        names = [item.get('name') or f.filename for item, f in found]
        wanted = (file or '').strip().casefold()
        index = next((i for i, n in enumerate(names) if wanted and wanted in n.casefold()), 0)
        name, chosen = names[index], found[index][1]
        path = await asyncio.to_thread(stored_path, chosen)
        ask = HOST_TABLE or earendel_tabular.host_table
        sql = sql.strip() if isinstance(sql, str) else ''
        result = await asyncio.to_thread(ask, path, name, sql or None, limit)
        if not isinstance(result, dict):
            return json.dumps({'error': say(NO_ENGINE)}, ensure_ascii=False)
        chat_id = (__metadata__ or {}).get('chat_id') if isinstance(__metadata__, dict) else None
        if result.get('ok'):
            # The figures the answer may quote (earendel_tabular.guarded_answer, the filter's outlet).
            earendel_tabular.remember_figures(chat_id, json.dumps(result.get('rows', [])) + result.get('card_text', ''), result=bool(sql))
            if result.get('warning'):
                earendel_tabular.remember_warning(chat_id, result['warning'])
            if sql:
                earendel_tabular.remember_result(chat_id, sql, result.get('columns'), result.get('rows'))
        if sql and __event_emitter__ is not None:
            # The person sees the query the figures come from.
            await __event_emitter__({'type': 'status', 'data': {'description': earendel_tabular.query_line(name, sql[:300]), 'done': True}})
        if not result.get('ok') and result.get('reason') not in (None, 'query_failed'):
            # Not prepared (unreadable, too large…): the person reads why, and no figure is given.
            return json.dumps({'error': say(UNPREPARED).format(result.get('detail') or result.get('reason'))}, ensure_ascii=False)
        if not sql and result.get('ok'):
            result = {'ok': True, 'card': result.get('card_text', '')}
        result['file'] = name
        if len(names) > 1:
            result['other_tables'] = [n for n in names if n != name]
        return json.dumps(result, ensure_ascii=False)

    async def write_file(
        self,
        path: str | None = None,
        content: str | None = None,
        __user__=None,
        __metadata__=None,
        __event_emitter__=None,
        __messages__=None,
    ) -> str:
        """
        Crea un file nella chat, pronto da aprire e scaricare. Usalo ogni volta che serve creare, salvare o esportare un file, di qualunque tipo.
        :param path: Solo per TXT esatto da blocco ometti questo argomento; negli altri casi nome del file, per esempio nota.txt, relazione.pdf, dati.xlsx o codice/script.py
        :param content: Il contenuto completo. Solo per esportazione TXT esatta da blocco, ometti questo argomento: il testo è già nella richiesta. Negli altri casi è obbligatorio. Per pdf, docx e pptx scrivi il testo in Markdown (# titoli, **grassetto**, *corsivo*, - elenchi e 1. elenchi numerati, tabelle | a | b |, [testo](link), ``` per il codice, una riga *** per una linea, una riga --- per una nuova pagina o diapositiva): il file vero lo crea lo strumento. Per xlsx e csv righe CSV o una tabella Markdown.
        """
        metadata = __metadata__ if isinstance(__metadata__, dict) else {}
        supplied = metadata.get('earendel_file_contract')
        source = metadata.get('earendel_skill_request')
        original = requested_file({'messages': __messages__ or []})
        original_skill = original if original and original.get('skill_id') else None
        skill = requested_file({'user_message': source}) if isinstance(source, str) else original
        if skill and not skill.get('skill_id'):
            skill = None
        # The original frontend request remains in model messages. A supplied
        # source/contract cannot downgrade it to generic arbitrary HTML. TXT
        # intentionally has a sanitized model message, so its trusted bound
        # source remains necessary when no original skill is recognizable.
        guarded = original_skill is not None or skill is not None or (isinstance(supplied, dict) and 'skill_id' in supplied)
        def denied(reason):
            return json.dumps({'ok': False, 'operation': 'write_file', 'skill_error': reason})
        def completed(result):
            if guarded and skill['skill_id'] == FRONTEND_ID:
                metadata['earendel_frontend_written'] = {
                    'chat_id': metadata['chat_id'], 'message_id': metadata['message_id'],
                    'skill_id': skill['skill_id'], 'skill_version': skill['skill_version']}
            return result
        if guarded:
            if (not skill or skill.get('skill_error') or skill != supplied
                    or (original_skill is not None and original_skill != skill)
                    or (skill.get('skill_id') == FRONTEND_ID and original is not None and original_skill != skill)
                    or not metadata.get('chat_id') or not metadata.get('message_id') or not field(__user__, 'id')):
                return denied('permission_denied')
            # Binding is from authenticated request context, never a model
            # verdict or a shortened payload. Explicit substitutions still fail.
            if path is None:
                path = skill['name']
            if skill['skill_id'] == SKILL_ID and content is None:
                content = skill['content']
            if path != skill['name'] or (skill['skill_id'] == SKILL_ID and content != skill['content']):
                return denied('input_mismatch')
        if not isinstance(path, str) or not isinstance(content, str):
            return denied('input_mismatch') if guarded else say('Non ho creato il file: manca il contenuto completo.')
        # No refusal from the wording of the person's message: the model's call is the request in a
        # generic turn (live 2026-11-29: «scrivermi ora il pdf» was refused three times while the router
        # was unavailable, and the model told the person to ask again). Skill turns stay bound above.
        try:
            if guarded and skill['skill_id'] == FRONTEND_ID:
                name, payload = skill['name'], render_prototype(content, skill)
            else:
                name, payload = prepare(path, content)
        except ValueError as error:
            return denied('invalid_design') if guarded and skill['skill_id'] == FRONTEND_ID else str(error)
        user_id = field(__user__, "id")
        if not user_id:
            return say("Non ho creato il file: manca l'utente della chat.")
        message_id = ""
        if isinstance(__metadata__, dict):
            message_id = str(__metadata__.get("message_id") or __metadata__.get("assistant_message_id") or "")
        key = file_key(user_id, message_id, name, payload)
        if message_id and (__metadata__ or {}).get('earendel_file_contract'):
            key = (user_id, message_id, 'file-action')
        state, info = reserve_write(key)
        if state == "done":
            if guarded and not matches_skill_receipt(info, skill, payload):
                return denied('input_mismatch')
            return completed(info)
        if state == "wait":
            result = await info
            if not result:
                return denied('storage_failed') if guarded else say(NOT_SAVED)
            if guarded and not matches_skill_receipt(result, skill, payload):
                return denied('input_mismatch')
            return completed(result)
        try:
            file_id = await store(name, payload, __user__)
        except asyncio.CancelledError:
            fail_write(key)
            raise
        except Exception:
            fail_write(key)
            return denied('storage_failed') if guarded else say(NOT_SAVED)
        card = {
            "type": "file",
            "id": file_id,
            "name": name,
            "size": len(payload),
            "content_type": mimetypes.guess_type(name)[0] or "application/octet-stream",
        }
        # The model reads that the file exists and how the person opens it, so it links it and stops
        # retrying (live 2026-11-29: three calls for one PDF). The loader opens this link in the app.
        link = f"/api/v1/files/{file_id}/content"
        opened = {} if guarded else {'link': link, 'note': say(CREATED_NOTE).format(name=name, link=link)}
        result = json.dumps({'ok': True, 'operation': 'write_file', 'file': card,
                             'sha256': hashlib.sha256(payload).hexdigest(), **opened,
                             **({'skill_id': skill['skill_id'], 'skill_version': skill['skill_version']} if guarded else {})}, ensure_ascii=False)
        finish_write(key, result)
        if __event_emitter__ and not guarded:
            await __event_emitter__({"type": "files", "data": {"files": [card]}})
        return completed(result)


def matches_skill_receipt(result, skill, payload):
    try:
        receipt = json.loads(result)
        return (receipt.get('skill_id') == skill['skill_id'] and receipt.get('skill_version') == skill['skill_version']
                and receipt['file']['name'] == skill['name']
                and receipt['sha256'] == hashlib.sha256(payload).hexdigest())
    except (ValueError, KeyError, TypeError):
        return False


def file_key(user_id: str, message_id: str, name: str, payload: bytes) -> tuple:
    return (user_id, message_id, name, hashlib.sha256(payload).hexdigest())


def reserve_write(key):
    with WRITE_GUARD:
        if key in WRITTEN:
            return "done", WRITTEN[key]
        if key in IN_FLIGHT:
            future = asyncio.get_running_loop().create_future()
            IN_FLIGHT[key].append(future)
            return "wait", future
        IN_FLIGHT[key] = []
        return "own", None


def finish_write(key, file_id):
    with WRITE_GUARD:
        WRITTEN[key] = file_id
        waiters = IN_FLIGHT.pop(key, [])
    for future in waiters:
        if not future.done():
            future.set_result(file_id)


def fail_write(key):
    with WRITE_GUARD:
        waiters = IN_FLIGHT.pop(key, [])
    for future in waiters:
        if not future.done():
            future.set_result(None)


def field(value, key: str) -> str:
    if isinstance(value, dict):
        return str(value.get(key) or "")
    return str(getattr(value, key, "") or "")


def prepare(path: str, content: str) -> tuple[str, bytes]:
    name = path.strip().replace("\\", "/").split("/")[-1].strip()
    if not name or name in (".", "..") or "\x00" in name or len(name) > 180:
        raise ValueError(say("Non ho creato niente: serve un nome di file, per esempio nota.txt."))
    if len(content) > MAX_CHARS:
        raise ValueError(say("Non ho creato niente: il testo è troppo lungo."))
    suffix = name[name.rfind(".") :].lower() if "." in name else ""
    payload = render(suffix, content)
    if not payload:
        payload = b"\n"
    if suffix == ".pdf" and not pdf_readable(payload, content):
        raise ValueError(say(PDF_UNREADABLE))
    return name, payload


async def store(name: str, payload: bytes, user) -> str:
    from open_webui.models.files import FileForm, Files
    from open_webui.storage.provider import Storage

    file_id = str(uuid.uuid4())
    stored_name = f"{file_id}_{name}"
    _contents, file_path = Storage.upload_file(
        io.BytesIO(payload),
        stored_name,
        {
            "OpenWebUI-User-Email": field(user, "email"),
            "OpenWebUI-User-Id": field(user, "id"),
            "OpenWebUI-User-Name": field(user, "name"),
            "OpenWebUI-File-Id": file_id,
        },
    )
    inserted = await Files.insert_new_file(
        field(user, "id"),
        FileForm(
            id=file_id,
            filename=name,
            path=file_path,
            data={},
            meta={
                "name": name,
                "content_type": mimetypes.guess_type(name)[0] or "application/octet-stream",
                "size": len(payload),
            },
        ),
    )
    if not inserted:
        raise RuntimeError("File registration failed")
    return file_id


# Formats with no writer here: a plain answer, never text saved under a binary name.
NOT_MADE_HERE = ('.doc', '.xls', '.ppt', '.key', '.pages', '.numbers', '.odt', '.ods', '.odp')


def render(suffix: str, content: str) -> bytes:
    if suffix == ".pdf":
        return pdf_bytes(content)
    if suffix == ".docx":
        return docx_bytes(content)
    if suffix == ".xlsx":
        return xlsx_bytes(content)
    if suffix == ".pptx":
        return pptx_bytes(content)
    if suffix == ".csv" and md_rows(content):
        out = io.StringIO()
        csv.writer(out, lineterminator="\n").writerows(md_rows(content))
        return out.getvalue().encode("utf-8")
    if suffix in NOT_MADE_HERE:
        raise ValueError(say(UNAVAILABLE_FORMAT).format(suffix))
    return content.encode("utf-8")


def inline(text: str) -> str:
    """Markdown's inline marks taken away: **bold**, __bold__, `code`, [text](link), ![alt](image)."""
    text = re.sub(r'!\[([^\]]*)\]\([^)]*\)', r'\1', text)
    text = re.sub(r'\[([^\]]+)\]\(([^)]+)\)', r'\1 (\2)', text)
    text = re.sub(r'(\*\*|__)(.+?)\1', r'\2', text)
    text = re.sub(r'(?<![\w*])\*(?=\S)(.+?)(?<=\S)\*(?![\w*])', r'\1', text)
    # Arrows and ticks have no glyph in the PDF's WinAnsi fonts.
    for sign, plain in (('→', '->'), ('←', '<-'), ('⇒', '=>'), ('✓', 'v'), ('✔', 'v'), ('✗', 'x')):
        text = text.replace(sign, plain)
    return text.replace('`', '')


def md_blocks(text: str) -> list:
    """The content as blocks: ('h1'|'h2'|'h3', text), ('item', '• text'), ('row', cells), ('break', ''),
    ('text', line). The model writes Markdown or plain text; both read the same way."""
    blocks = []
    for raw in text.replace('\r\n', '\n').split('\n'):
        line = raw.rstrip()
        bare = line.strip()
        if re.fullmatch(r'-{3,}|\*{3,}|_{3,}', bare):
            blocks.append(('break', ''))
            continue
        heading = re.match(r'(#{1,6})\s+(.*)', bare)
        if heading:
            blocks.append((f'h{min(len(heading.group(1)), 3)}', inline(heading.group(2).rstrip('#').strip())))
            continue
        if len(bare) > 1 and bare.startswith('|') and bare.endswith('|'):
            cells = [cell.strip() for cell in bare[1:-1].split('|')]
            if not all(re.fullmatch(r':?-{2,}:?', cell) for cell in cells):
                blocks.append(('row', [inline(cell) for cell in cells]))
            continue
        item = re.match(r'([-*+])\s+(.*)', bare)
        if item:
            blocks.append(('item', '\u2022 ' + inline(item.group(2))))
            continue
        blocks.append(('text', inline(line) if bare else ''))
    return blocks


def md_rows(text: str) -> list:
    """The rows of the Markdown tables in the content (header included), or []."""
    return [value for kind, value in md_blocks(text) if kind == 'row']


# Inline Markdown as runs: (text, bold, italic, code, link). Live 2026-11-30: «make the total bold» could
# not happen because every mark was taken away before the file was written.
INLINE = re.compile(
    r'!\[(?P<alt>[^\]]*)\]\([^)]*\)'
    r'|\[(?P<label>[^\]]+)\]\((?P<url>[^)\s]+)\)'
    r'|`(?P<code>[^`]+)`'
    r'|\*\*(?P<b1>.+?)\*\*|(?<!\w)__(?P<b2>.+?)__(?!\w)'
    r'|(?<![\w*])\*(?=\S)(?P<i1>.+?)(?<=\S)\*(?![\w*])|(?<![\w_])_(?=\S)(?P<i2>.+?)(?<=\S)_(?![\w_])')


def md_runs(text: str, bold=False, italic=False, link=None) -> list:
    """`text` as runs (text, bold, italic, code, link), the marks taken away; nested marks add up."""
    runs, at = [], 0
    for match in INLINE.finditer(text):
        if match.start() > at:
            runs.append((text[at:match.start()], bold, italic, False, link))
        group = next(name for name in ('alt', 'label', 'code', 'b1', 'b2', 'i1', 'i2') if match.group(name) is not None)
        value = match.group(group)
        if group == 'alt':
            if value:
                runs.append((value, bold, italic, False, link))
        elif group == 'label':
            runs.extend(md_runs(value, bold, italic, match.group('url')))
        elif group == 'code':
            runs.append((value, bold, italic, True, link))
        elif group in ('b1', 'b2'):
            runs.extend(md_runs(value, True, italic, link))
        else:
            runs.extend(md_runs(value, bold, True, link))
        at = match.end()
    if at < len(text):
        runs.append((text[at:], bold, italic, False, link))
    return [run for run in runs if run[0]]


def plain(runs: list) -> str:
    return ''.join(run[0] for run in runs)


TABLE_ROW = re.compile(r'\|.*\|')
RULE_ROW = re.compile(r':?-{1,}:?')


def md_document(text: str) -> list:
    """The content as a document for PDF and Word: ('heading', level, runs), ('lines', [runs, ...]) for a
    paragraph whose line breaks are kept, ('item', level, label or None, runs), ('table', rows, aligns)
    with rows of Markdown cell text and aligns 'L'|'R'|'C'|None per column, ('code', text), ('rule',) for
    a *** or ___ line, ('break',) for a --- line (a new page, as the tool's description says)."""
    blocks, lines, para = [], text.replace('\r\n', '\n').split('\n'), []

    def close():
        if para:
            blocks.append(('lines', list(para)))
            para.clear()

    index = 0
    while index < len(lines):
        raw = lines[index].rstrip()
        bare = raw.strip()
        index += 1
        fence = re.match(r'(```|~~~)', bare)
        if fence:
            close()
            code = []
            while index < len(lines) and not lines[index].strip().startswith(fence.group(1)):
                code.append(lines[index].rstrip())
                index += 1
            index += 1
            blocks.append(('code', '\n'.join(code)))
            continue
        if not bare:
            close()
            continue
        if re.fullmatch(r'-{3,}', bare):
            close()
            blocks.append(('break',))
            continue
        if re.fullmatch(r'(\*\s*){3,}|(_\s*){3,}', bare):
            close()
            blocks.append(('rule',))
            continue
        heading = re.match(r'(#{1,6})\s+(.*)', bare)
        if heading:
            close()
            blocks.append(('heading', len(heading.group(1)), md_runs(heading.group(2).rstrip('#').strip())))
            continue
        if TABLE_ROW.fullmatch(bare) and len(bare) > 1:
            close()
            rows, aligns = [], None
            index -= 1
            while index < len(lines) and TABLE_ROW.fullmatch(lines[index].strip()) and len(lines[index].strip()) > 1:
                cells = [cell.strip() for cell in re.split(r'(?<!\\)\|', lines[index].strip()[1:-1])]
                index += 1
                if all(RULE_ROW.fullmatch(cell) for cell in cells) and any('-' in cell for cell in cells):
                    aligns = [('C' if c.startswith(':') and c.endswith(':') else 'R' if c.endswith(':')
                               else 'L' if c.startswith(':') else None) for c in cells]
                    continue
                rows.append([cell.replace('\\|', '|') for cell in cells])
            if rows:
                blocks.append(('table', rows, aligns))
            continue
        item = re.match(r'([ \t]*)([-*+]|\d{1,3}[.)])\s+(.*)', raw)
        if item:
            close()
            depth = len(item.group(1).replace('\t', '    '))
            marker = item.group(2)
            blocks.append(('item', 1 if depth >= 2 else 0, None if marker in '-*+' else marker, md_runs(item.group(3).strip())))
            continue
        para.append(md_runs(bare))
    close()
    return blocks


NUMBER = re.compile(r'[-+(]?\s*(?:[€$£]|EUR|USD|GBP|CHF)?\s*[-+]?\d[\d.,\'  ]*\s*(?:%|[€$£]|EUR|USD|GBP|CHF)?\)?', re.I)


def numeric(text: str) -> bool:
    """A table cell that is an amount, a count or a percentage (right-aligned in a table)."""
    text = text.strip()
    return bool(text) and bool(NUMBER.fullmatch(text)) and any(c.isdigit() for c in text)


def column_aligns(rows: list, aligns) -> list:
    """Each column's alignment: the Markdown separator row's when it gives one, right for numbers."""
    width = max(len(row) for row in rows)
    out = []
    for column in range(width):
        given = aligns[column] if aligns and column < len(aligns) else None
        if given:
            out.append(given)
            continue
        values = [plain(md_runs(row[column])) for row in rows[1:] if column < len(row) and row[column].strip()]
        out.append('R' if values and all(numeric(value) for value in values) else 'L')
    return out


# The PDF's fonts: macOS's own TrueType Arial and Courier New (in /System/Library/Fonts/Supplemental on
# macOS 27 on the development Mac; the core fonts stand in when missing), embedded as subsets; Arial Unicode for signs Arial lacks (arrows, ticks).
FONT_DIR = '/System/Library/Fonts/Supplemental'
PDF_FONTS = {'Body': {'': 'Arial.ttf', 'B': 'Arial Bold.ttf', 'I': 'Arial Italic.ttf', 'BI': 'Arial Bold Italic.ttf'},
             'Mono': {'': 'Courier New.ttf', 'B': 'Courier New Bold.ttf', 'I': 'Courier New Italic.ttf',
                      'BI': 'Courier New Bold Italic.ttf'}}
PDF_SIGNS = 'Arial Unicode.ttf'
PDF_HEADING = {1: 20, 2: 16, 3: 13.5}


def fpdf_markdown(runs: list, base_bold=False) -> str:
    """Runs in fpdf2's own inline marks (**bold**, __italic__, [text](link)); its other marks escaped."""
    out = []
    for text, bold, italic, _code, link in runs:
        text = re.sub(r'(\*\*|__|~~|--)', r'\\\1', text)
        if link and not re.search(r'[()\s]', link) and not re.search(r'[\[\]]', text):
            text = f'[{text}]({link})'
        elif link and link != text:
            text = f'{text} ({link})'
        if italic:
            text = f'__{text}__'
        if bold and not base_bold:
            text = f'**{text}**'
        out.append(text)
    return ''.join(out)


def pdf_bytes(text: str) -> bytes:
    """A4 pages from the Markdown with the bundle's fpdf2: headings in sizes, bold and italic inside the
    text, bullet and numbered lists (one level nested), tables drawn as tables, code in a monospaced
    face, horizontal rules, links, page numbers; a --- line starts a new page. Without fpdf2, the plain
    writer below (text, headings, rows)."""
    try:
        from fpdf import FPDF
        from fpdf.fonts import FontFace
    except ImportError:
        return pdf_plain(text)
    import logging
    logging.getLogger('fpdf').setLevel(logging.ERROR)

    class Document(FPDF):
        def footer(self):
            self.set_y(-12)
            self.set_font(body, '', 8)
            self.set_text_color(110)
            self.cell(0, 5, f'{self.page_no()} / {{nb}}', align='C')
            self.set_text_color(0)

    pdf = Document(format='A4')
    pdf.set_margins(20, 18, 20)
    pdf.set_auto_page_break(True, margin=18)
    pdf.set_title('')
    fonts = {family: {style: f'{FONT_DIR}/{name}' for style, name in styles.items()} for family, styles in PDF_FONTS.items()}
    if all(os.path.isfile(path) for styles in fonts.values() for path in styles.values()):
        for family, styles in fonts.items():
            for style, path in styles.items():
                pdf.add_font(family, style, path)
        body, mono = 'Body', 'Mono'
        if os.path.isfile(f'{FONT_DIR}/{PDF_SIGNS}'):
            pdf.add_font('Signs', '', f'{FONT_DIR}/{PDF_SIGNS}')
            pdf.set_fallback_fonts(['Signs'], exact_match=False)
        clean = lambda value: value
    else:  # Not macOS: the PDF core fonts, whose WinAnsi encoding still has «€», accents and quotes.
        body, mono = 'helvetica', 'courier'
        pdf.core_fonts_encoding = 'windows-1252'
        clean = lambda value: inline_signs(value).encode('cp1252', 'replace').decode('cp1252')
    pdf.add_page()
    width = pdf.w - pdf.l_margin - pdf.r_margin

    def gap(mm):
        if pdf.get_y() > pdf.t_margin + 0.5:
            pdf.ln(mm)

    for block in md_document(text):
        kind = block[0]
        pdf.set_x(pdf.l_margin)
        if kind == 'break':
            if pdf.get_y() > pdf.t_margin + 0.5:
                pdf.add_page()
        elif kind == 'heading':
            size = PDF_HEADING.get(block[1], 12)
            gap(size * 0.35)
            pdf.set_font(body, 'B', size)
            pdf.multi_cell(0, size * 0.48, clean(fpdf_markdown(block[2], base_bold=True)), markdown=True, align='L',
                           new_x='LMARGIN', new_y='NEXT')
            pdf.ln(size * 0.15)
        elif kind == 'lines':
            pdf.set_font(body, '', 11)
            for runs in block[1]:
                pdf.multi_cell(0, 5.6, clean(fpdf_markdown(runs)), markdown=True, align='L', new_x='LMARGIN', new_y='NEXT')
            pdf.ln(2.2)
        elif kind == 'item':
            _, level, label, runs = block
            pdf.set_font(body, '', 11)
            left = pdf.l_margin
            indent = 4 + 6 * level
            mark = label or ('•' if level == 0 else '–')
            pdf.set_x(left + indent)
            pdf.cell(7, 5.6, clean(mark))
            pdf.set_left_margin(left + indent + 7)
            pdf.multi_cell(0, 5.6, clean(fpdf_markdown(runs)), markdown=True, align='L', new_x='LMARGIN', new_y='NEXT')
            pdf.set_left_margin(left)
            pdf.ln(0.8)
        elif kind == 'code':
            pdf.set_font(mono, '', 9)
            pdf.set_fill_color(242, 242, 242)
            pdf.multi_cell(0, 4.6, clean(block[1]) or ' ', fill=True, align='L', new_x='LMARGIN', new_y='NEXT', padding=2)
            pdf.ln(2.2)
        elif kind == 'rule':
            gap(1.5)
            y = pdf.get_y()
            pdf.set_draw_color(170)
            pdf.line(pdf.l_margin, y, pdf.w - pdf.r_margin, y)
            pdf.set_draw_color(0)
            pdf.ln(3)
        elif kind == 'table':
            rows, aligns = block[1], column_aligns(block[1], block[2])
            count = len(aligns)
            rows = [row + [''] * (count - len(row)) for row in rows]
            pdf.set_font(body, '', 10)
            natural = []
            for column in range(count):
                widest = 0
                for number, row in enumerate(rows):
                    pdf.set_font(body, 'B' if number == 0 else '', 10)
                    widest = max(widest, pdf.get_string_width(clean(plain(md_runs(row[column])))))
                natural.append(widest + 4.5)
            sizes = fit_columns(natural, width)
            pdf.set_font(body, '', 10)
            gap(1)
            with pdf.table(col_widths=sizes, width=sum(sizes), align='LEFT', text_align=tuple(aligns),
                           markdown=True, line_height=5.4, padding=(1.2, 2.2), repeat_headings=1,
                           headings_style=FontFace(emphasis='BOLD', fill_color=(236, 236, 236)),
                           borders_layout='ALL') as table:
                for number, row in enumerate(rows):
                    cells = table.row()
                    for cell in row:
                        cells.cell(clean(fpdf_markdown(md_runs(cell), base_bold=number == 0)))
            pdf.ln(3)
    return bytes(pdf.output())


def inline_signs(text: str) -> str:
    for sign, plain_sign in (('→', '->'), ('←', '<-'), ('⇒', '=>'), ('✓', 'v'), ('✔', 'v'), ('✗', 'x')):
        text = text.replace(sign, plain_sign)
    return text


def fit_columns(natural: list, width: float) -> list:
    """Column widths: each column as wide as its content when the table fits the page; otherwise the
    narrow columns keep their width and the wide ones share what is left (their cells wrap)."""
    if sum(natural) <= width:
        return natural
    sizes, free = [None] * len(natural), list(range(len(natural)))
    left = width
    while free:
        share = left / len(free)
        narrow = [i for i in free if natural[i] <= share]
        if not narrow:
            total = sum(natural[i] for i in free)
            for i in free:
                sizes[i] = left * natural[i] / total
            break
        for i in narrow:
            sizes[i] = natural[i]
            left -= natural[i]
            free.remove(i)
    return sizes


# Size and leading of each block in the plain PDF; the wrap width follows the size (Helvetica, A4, 50 pt margins).
PDF_STYLE = {'h1': ('F2', 22, 30), 'h2': ('F2', 16, 24), 'h3': ('F2', 13, 19)}
PDF_BODY = ('F1', 11, 15)


def pdf_plain(text: str) -> bytes:
    """A4 pages from the content without a PDF library: headings in Helvetica-Bold, bullets, tables as
    rows; a --- line starts a new page (a presentation: one page per slide). WinAnsi encoding, so «—», «€»
    and curly quotes stay."""
    pages, page, y = [], [], 792
    for kind, value in md_blocks(text):
        if kind == 'break':
            if page:
                pages.append(page)
            page, y = [], 792
            continue
        font, size, leading = PDF_STYLE.get(kind, PDF_BODY)
        value = '   '.join(value) if kind == 'row' else value
        if kind in PDF_STYLE and page:
            y -= leading // 2
        for piece in wrap_points(value, size, font == 'F2') or ['']:
            if y < 50:
                pages.append(page)
                page, y = [], 792
            if piece:
                page.append((font, size, y, piece))
            y -= leading
    if page or not pages:
        pages.append(page)
    font_id = 3 + 2 * len(pages)
    kids = " ".join(f"{3 + 2 * index} 0 R" for index in range(len(pages)))
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode(),
        font_id: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        font_id + 1: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
    }
    for index, lines in enumerate(pages):
        page_id = 3 + 2 * index
        stream_id = page_id + 1
        stream = page_stream(lines)
        objects[stream_id] = (
            f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream"
        )
        objects[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Contents {stream_id} 0 R /Resources << /Font << /F1 {font_id} 0 R /F2 {font_id + 1} 0 R >> >> >>"
        ).encode()
    return assemble(objects)


def page_stream(lines: list) -> bytes:
    commands = []
    for font, size, y, text in lines:
        commands.append(f"BT /{font} {size} Tf 50 {y} Td ({pdf_escape(text)}) Tj ET")
    return "\n".join(commands).encode("cp1252", "replace")


def pdf_escape(text: str) -> str:
    encoded = text.encode("cp1252", "replace").decode("cp1252")
    return encoded.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def pdf_readable(payload: bytes, content: str) -> bool:
    """The PDF opens again: pages above zero and, when there was text, text read back from them. With the
    bundle's pypdf it is opened as a reader would; without it, its page tree and shown text are checked."""
    try:
        from pypdf import PdfReader
    except ImportError:
        PdfReader = None
    try:
        if PdfReader is not None:
            reader = PdfReader(io.BytesIO(payload))
            text = "".join(page.extract_text() or "" for page in reader.pages)
            return len(reader.pages) > 0 and (bool(text.strip()) or not content.strip())
        count = re.search(rb"/Type /Pages /Kids \[[^\]]*\] /Count (\d+)", payload)
        shown = re.search(rb"\((?:\\.|[^\\)])+\) Tj", payload)
        return bool(count) and int(count.group(1)) > 0 and payload.rstrip().endswith(b"%%EOF") \
            and (bool(shown) or not content.strip())
    except Exception:
        return False


def text_points(text: str, size: int, bold: bool) -> float:
    """About how wide `text` is in Helvetica at `size` points (capitals and m/w wide, i/l/punctuation narrow)."""
    def em(c):
        if c in "il.,;:!|'`()[] ":
            return 0.28
        if c in 'WM@m':
            return 0.95 if c in 'W@' else 0.84
        if c == 'w':
            return 0.73
        if c.isupper() or c in '—%&':
            return 0.72
        return 0.56
    return sum(em(c) for c in text) * size * (1.07 if bold else 1.0)


def wrap_points(text: str, size: int, bold: bool, width: float = 495) -> list[str]:
    """`text` cut into lines that fit `width` points of an A4 page between 50 pt margins."""
    if text == "":
        return [""]
    lines, current = [], ""
    for word in text.split(" "):
        while text_points(word, size, bold) > width:
            cut = len(word)
            while cut > 1 and text_points(word[:cut], size, bold) > width:
                cut -= 1
            if current:
                lines.append(current)
                current = ""
            lines.append(word[:cut])
            word = word[cut:]
        candidate = word if current == "" else f"{current} {word}"
        if text_points(candidate, size, bold) <= width:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current or not lines:
        lines.append(current)
    return lines


def assemble(objects: dict[int, bytes]) -> bytes:
    chunks = [b"%PDF-1.4\n"]
    offsets = {}
    for number in sorted(objects):
        offsets[number] = sum(len(chunk) for chunk in chunks)
        chunks.append(f"{number} 0 obj\n".encode())
        chunks.append(objects[number])
        chunks.append(b"\nendobj\n")
    startxref = sum(len(chunk) for chunk in chunks)
    size = max(objects) + 1
    xref = [f"xref\n0 {size}\n", "0000000000 65535 f \n"]
    for number in range(1, size):
        xref.append(f"{offsets.get(number, 0):010d} 00000 n \n")
    chunks.append("".join(xref).encode())
    chunks.append(
        f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{startxref}\n%%EOF\n".encode()
    )
    return b"".join(chunks)


DOCX_SIZE = {'h1': 40, 'h2': 32, 'h3': 26}


def docx_bytes(text: str) -> bytes:
    """Word paragraphs from the content: headings bold and larger, bullets, table rows tab-separated,
    a --- line a page break."""
    paragraphs = []
    for kind, value in md_blocks(text) or [('text', '')]:
        if kind == 'break':
            paragraphs.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
            continue
        value = '\t'.join(value) if kind == 'row' else value
        style = f'<w:rPr><w:b/><w:sz w:val="{DOCX_SIZE[kind]}"/></w:rPr>' if kind in DOCX_SIZE else ''
        paragraphs.append(
            f"<w:p><w:r>{style}<w:t xml:space=\"preserve\">{xml_escape(value)}</w:t></w:r></w:p>"
        )
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(paragraphs)}"
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>'
        "</w:body></w:document>"
    )
    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""
    rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""
    return zip_bytes(
        {
            "[Content_Types].xml": content_types,
            "_rels/.rels": rels,
            "word/document.xml": document,
        }
    )


def xlsx_bytes(text: str) -> bytes:
    rows = md_rows(text) or list(csv.reader(io.StringIO(text if text.strip() else "")))
    if not rows:
        rows = [[""]]
    sheet_rows = []
    for row_index, row in enumerate(rows, start=1):
        cells = []
        for column_index, value in enumerate(row):
            ref = f"{column_name(column_index)}{row_index}"
            cells.append(
                f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{xml_escape(value)}</t></is></c>'
            )
        sheet_rows.append(f'<row r="{row_index}">{"".join(cells)}</row>')
    last_column = column_name(max(len(row) for row in rows) - 1)
    sheet = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<dimension ref="A1:{last_column}{len(rows)}"/>'
        f"<sheetData>{''.join(sheet_rows)}</sheetData>"
        "</worksheet>"
    )
    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
</Types>"""
    root_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""
    workbook = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<sheets><sheet name="Foglio" sheetId="1" r:id="rId1"/></sheets>
</workbook>"""
    workbook_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""
    styles = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>
<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>
<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>
</styleSheet>"""
    return zip_bytes(
        {
            "[Content_Types].xml": content_types,
            "_rels/.rels": root_rels,
            "xl/workbook.xml": workbook,
            "xl/_rels/workbook.xml.rels": workbook_rels,
            "xl/styles.xml": styles,
            "xl/worksheets/sheet1.xml": sheet,
        }
    )


def pptx_bytes(text: str) -> bytes:
    """A PowerPoint deck with the bundle's python-pptx: each # or ## heading, or a --- line, starts a
    slide; the lines under it are its bullets. Without the library, a plain answer (NO_PPTX)."""
    try:
        from pptx import Presentation
    except ImportError:
        raise ValueError(say(NO_PPTX))
    slides, current = [], None
    for kind, value in md_blocks(text):
        if kind == 'break':
            current = None
            continue
        if kind in ('h1', 'h2'):
            current = [value, []]
            slides.append(current)
            continue
        if kind == 'text' and not value:
            continue
        if current is None:
            current = ['', []]
            slides.append(current)
        current[1].append('   '.join(value) if kind == 'row' else value.removeprefix('\u2022 '))
    deck = Presentation()
    for title, lines in slides or [['', []]]:
        slide = deck.slides.add_slide(deck.slide_layouts[1])
        slide.shapes.title.text = title
        frame = slide.placeholders[1].text_frame
        for index, line in enumerate(lines):
            (frame.paragraphs[0] if index == 0 else frame.add_paragraph()).text = line
    buffer = io.BytesIO()
    deck.save(buffer)
    return buffer.getvalue()


def column_name(index: int) -> str:
    name = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(65 + remainder) + name
    return name


def zip_bytes(parts: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, body in parts.items():
            archive.writestr(name, body.encode("utf-8"))
    return buffer.getvalue()



# The tools as the model reads them in the English app (Open WebUI builds each tool's description from
# its docstring when it loads this module), the same parameters in the same order.
TOOL_DOCS_EN = {
    'search_document': """Search an exact text in the documents attached to the chat and count the occurrences, with the lines found. In a table it also gives the exact sums of the numeric columns of the lines found. Always use it to count, list every time something appears or add up data from an attached document: answer from the result, do not count by eye.
:param text: The text to search for, for example the name of a company or a person; in a table, a column's name takes all the rows
:param also: Optional: a second text that must be on the same line, for example a year such as 2016
:param ignore_case: Whether to ignore upper and lower case (usually yes)
:param offset: Optional: how many lines found to skip, to read the rest of a partial result
:param last: Optional: show only the last N lines found
:param where: Optional, tables only: keeps the rows that meet conditions "column operator value" separated by ";", with = != > >= < <= and a number, a date (dd/mm/yyyy or oggi) or a text, for example "Importo > 100; Data < oggi"
""",
    'query_table': """Answers from an attached table (CSV, TSV, Excel, XML) of any size without reading all of it: without sql it gives the columns, types and first rows; with sql it runs a SELECT (DuckDB) on all the rows and gives exact results. Use it for every total, count, ranking, filter or grouping by date on a table, and answer from the result. If there is a currency column, filter or group by currency; if the result carries a warning, report it.
:param sql: A SELECT on table t (in an Excel file, on the sheet names given by the card), column names in double quotes, for example SELECT "Cliente", sum("Importo") FROM t GROUP BY ALL ORDER BY 2 DESC LIMIT 10; dates: "Scadenza" < oggi() - INTERVAL 90 DAY
:param file: Optional: the file's name, if more tables are attached
:param limit: Optional: how many rows to show, at most 200
""",
    'write_file': """Creates a file in the chat, ready to open and download. Use it every time a file of any type needs to be created, saved or exported.
:param path: Only for an exact TXT from a block leave this argument out; in the other cases the file's name, for example note.txt, report.pdf, data.xlsx or code/script.py
:param content: The complete content. Only for an exact TXT export from a block, leave this argument out: the text is already in the request. In the other cases it is required. For pdf, docx and pptx write the text in Markdown (# headings, **bold**, *italic*, - lists and 1. numbered lists, | a | b | tables, [text](link), ``` for code, a *** line for a rule, a --- line for a new page or slide): the tool makes the real file. For xlsx and csv, CSV rows or a Markdown table.
""",
}
if earendel_english():
    for _name, _doc in TOOL_DOCS_EN.items():
        getattr(Tools, _name).__doc__ = _doc

if __name__ == "__main__":
    name, payload = prepare("note/ciao.txt", "ciao àèé\n")
    assert name == "ciao.txt"
    assert payload == "ciao àèé\n".encode()
    _name, pdf = prepare("relazione.pdf", "Titolo\n\nUna riga con àèéìòù.")
    assert pdf.startswith(b"%PDF-1.") and b"%%EOF" in pdf
    _name, docx = prepare("lettera.docx", "Ciao Utente\nSeconda riga")
    with zipfile.ZipFile(io.BytesIO(docx)) as archive:
        assert "Ciao Utente" in archive.read("word/document.xml").decode()
    _name, sheet = prepare("dati.xlsx", "nome,città\nAda,Torino")
    with zipfile.ZipFile(io.BytesIO(sheet)) as archive:
        assert "Torino" in archive.read("xl/worksheets/sheet1.xml").decode()
    assert prepare("../segreto.txt", "no")[0] == "segreto.txt"
    try:
        prepare("..", "no")
    except ValueError as error:
        assert "nome di file" in str(error)
    else:
        raise SystemExit("path was accepted")
    import asyncio

    calls = {"n": 0}

    async def fake_store(name, payload, user):
        calls["n"] += 1
        await asyncio.sleep(0.05)
        return "file-1"

    original = store
    store = fake_store
    WRITTEN.clear()
    IN_FLIGHT.clear()
    try:
        tool = Tools()
        meta = {"message_id": "msg"}
        user = {"id": "user", "email": "a@earendel.local", "name": "Ada"}

        async def both():
            return await asyncio.gather(
                tool.write_file("ciao.txt", "ciao àèé\n", __user__=user, __metadata__=meta),
                tool.write_file("ciao.txt", "ciao àèé\n", __user__=user, __metadata__=meta),
            )

        first, second = asyncio.run(both())
        assert first == second
        assert calls["n"] == 1

        calls["n"] = 0
        WRITTEN.clear()
        IN_FLIGHT.clear()
        started = asyncio.Event()

        async def blocking_store(name, payload, user):
            calls["n"] += 1
            if calls["n"] == 1:
                started.set()
                await asyncio.sleep(30)
            return "file-2"

        store = blocking_store

        async def cancelled_owner():
            owner = asyncio.create_task(
                tool.write_file("ciao.txt", "ciao àèé\n", __user__=user, __metadata__=meta)
            )
            await started.wait()
            waiter = asyncio.create_task(
                tool.write_file("ciao.txt", "ciao àèé\n", __user__=user, __metadata__=meta)
            )
            for _ in range(20):
                await asyncio.sleep(0)
                if any(IN_FLIGHT.values()):
                    break
            else:
                raise SystemExit("nessuno attende il salvataggio")
            owner.cancel()
            try:
                await owner
            except asyncio.CancelledError:
                pass
            else:
                raise SystemExit("la cancellazione non è uscita")
            waited = await asyncio.wait_for(waiter, 1)
            assert "non è riuscito" in waited
            assert not IN_FLIGHT
            again = await tool.write_file(
                "ciao.txt", "ciao àèé\n", __user__=user, __metadata__=meta
            )
            assert json.loads(again)["ok"] is True
            assert calls["n"] == 2

        asyncio.run(cancelled_owner())
    finally:
        store = original
    print("ok")
