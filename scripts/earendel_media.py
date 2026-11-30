"""The chat's way to the host's media reader (docs/design/file-readers.md).

Open WebUI's upload handler transcribes an audio file with one request to the speech engine (no
times, no language, one engine time limit) and stores nothing for a video; its PDF loader finds no
text on a scanned page. With these functions the upload asks the host instead
(host/crates/host/src/media_route.rs): the same reader, cache and limits as the developer job.
"""
import json
import os
import re
import urllib.error
import urllib.request

# Read by the host's documents crate: Open WebUI's loaders need `unstructured` (not bundled) or have none.
DOCUMENT_NAMES = ('.docx', '.pptx', '.eml', '.mbox', '.ics', '.vcf', '.doc', '.rtf', '.odt', '.webarchive', '.epub', '.zip', '.tar', '.tgz', '.tar.gz')
# Binary tables: Open WebUI cannot store their text; the host's table engine reads them (query_table).
BINARY_TABLE_NAMES = ('.parquet', '.sqlite', '.sqlite3', '.db')
MEDIA_NAMES = ('.mp3', '.m4a', '.wav', '.aac', '.flac', '.aif', '.aiff', '.caf', '.m4b', '.mp4', '.mov', '.m4v')
# A four-hour recording at about twenty times real time, with keyframes: well inside an hour.
MEDIA_TIMEOUT_S = 3600
OCR_TIMEOUT_S = 600
# A page with fewer characters than this has no usable text layer (the host's documents use the same).
SCANNED_CHARS = 20
_UPLOAD_ID = re.compile(r'^[0-9a-fA-F-]{36}_')


def is_media_name(name):
    return isinstance(name, str) and name.lower().endswith(MEDIA_NAMES)


def is_document_name(name):
    return isinstance(name, str) and name.lower().endswith(DOCUMENT_NAMES)


def binary_table_note(name):
    """What Open WebUI stores for a Parquet or SQLite file (the host's card replaces it in the prompt)."""
    return (f'[{name}: a data file (Parquet or SQLite). Earendel answers totals, counts and filters over '
            'every row with query_table.]')


def read_document(path, name=None):
    """The text of an uploaded mail, calendar, contacts file, old text format, ePub or archive, or None."""
    answer = host_media(path, name, timeout=OCR_TIMEOUT_S)
    if isinstance(answer, dict) and answer.get('ok') and isinstance(answer.get('text'), str):
        return answer['text']
    if isinstance(answer, dict) and answer.get('detail') and answer.get('reason') in {
            'unreadable', 'encrypted', 'too_large', 'busy', 'timed_out'}:
        raise ValueError(answer['detail'])
    return None


def shown_name(path):
    """Open WebUI stores an upload as `<uuid>_<name>`: the name the person gave."""
    return _UPLOAD_ID.sub('', os.path.basename(str(path)))


def host_media(path, name=None, pages=None, timeout=MEDIA_TIMEOUT_S):
    """The host's answer for the uploaded file at `path`, or None when the host is not reachable (a
    chat in Docker, an older host) or did not answer in time."""
    url, key = os.environ.get('EARENDEL_MEDIA_URL'), os.environ.get('EARENDEL_MEDIA_KEY')
    if not url or not key or not path:
        return None
    body = {'path': str(path), 'name': name or shown_name(path)}
    if pages:
        body['pages'] = list(pages)
    request = urllib.request.Request(url, data=json.dumps(body).encode('utf-8'), method='POST',
                                     headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {key}'})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=timeout) as reply:
            return json.loads(reply.read())
    except urllib.error.HTTPError as error:
        try:
            return json.loads(error.read())
        except Exception:
            return None
    except Exception:
        return None


def read_media(path, name=None):
    """The transcript with times (and a video's keyframes) of an uploaded recording, or None."""
    answer = host_media(path, name)
    if isinstance(answer, dict) and answer.get('ok') and isinstance(answer.get('text'), str):
        return answer['text']
    return None


def scanned_pages(texts):
    """1-based numbers of the pages whose text is too short to be a text layer."""
    return [i + 1 for i, text in enumerate(texts) if len((text or '').strip()) < SCANNED_CHARS]


def ocr_pages(path, pages):
    """{page: text} read by OCR for these pages of an uploaded PDF; {} when the host cannot."""
    if not pages:
        return {}
    answer = host_media(path, shown_name(path), pages=pages, timeout=OCR_TIMEOUT_S)
    if not isinstance(answer, dict) or not answer.get('ok'):
        return {}
    return {int(n): t for n, t in answer.get('pages') or [] if isinstance(t, str) and t.strip()}


def pdf_page_text(page):
    """Keep consecutive cells drawn on one baseline together, in the PDF's text order."""
    fragments = []

    def visit(text, cm, tm, font, size):
        if text.strip():
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            fragments.append((text.strip(), x, y))

    plain = page.extract_text(visitor_text=visit)
    # Only join whole consecutive lines. Complex fragments, including text runs within
    # a paragraph, retain the parser's own spacing and line breaks.
    if [value for value, _, _ in fragments] == plain.strip().splitlines():
        rows = []
        previous = None
        for value, x, y in fragments:
            if previous and abs(y - previous[1]) < 0.1 and x > previous[0]:
                rows[-1] += '\t' + value
            else:
                rows.append(value)
            previous = (x, y)
        plain = '\n'.join(rows)
    return '\n'.join([plain, *pdf_fields(page)])


def pdf_fields(page):
    """AcroForm values live in widget annotations, outside a page's text stream."""
    lines = []
    annotations = page.get('/Annots') or []
    if hasattr(annotations, 'get_object'):
        annotations = annotations.get_object()
    if not isinstance(annotations, (tuple, list)):
        return lines
    for reference in annotations:
        widget = reference.get_object()
        if not isinstance(widget, dict) or widget.get('/Subtype') != '/Widget':
            continue
        parent = widget.get('/Parent')
        parent = parent.get_object() if parent else {}
        if not isinstance(parent, dict):
            parent = {}
        name = widget.get('/T', parent.get('/T'))
        value = widget.get('/V', parent.get('/V'))
        if name is not None and value is not None:
            lines.append(f'{name}: {value}')
    return lines


def checked_text(text):
    if '\0' in text:
        raise ValueError('This is a binary file. Attach a supported document or export it as text.')
    return text
