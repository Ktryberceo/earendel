"""Run the bundled Open WebUI on this Mac only: `python3 -I -B serve.py <site-packages> --port N`.

earendel-host starts this as a supervised child (host/crates/host/src/chat_server.rs) with the
environment it needs. It does what `open-webui serve` does (FROM_INIT_PY, import, uvicorn) but
listens on 127.0.0.1 only, bounds the graceful stop, and stops when the host that started it is
gone, so a host killed outright leaves no chat behind.
"""
import os
import signal
import sys
import threading
import time

PARENT_POLL_S = 2.0
GRACEFUL_S = 10


def watch_parent(parent):
    """The host died without stopping us: stop as if it had sent SIGTERM, then for sure.
    A parent of 1 (launchd) means the host was already gone when this started."""
    while parent != 1 and os.getppid() == parent:
        time.sleep(PARENT_POLL_S)
    os.kill(os.getpid(), signal.SIGTERM)
    time.sleep(GRACEFUL_S + 5)
    os._exit(1)


def patch_csv_loader(loaders):
    """Open WebUI stores and embeds a CSV one document per row (and read it as comma-separated).
    A table is answered by the host's queries (docs/design/big-tables.md), so its loader keeps only
    the first lines: one small document, embedded at once. Live final28f: 874 rows embedded on the
    CPU kept the chat waiting for twelve minutes. False when this Open WebUI differs."""
    loader = getattr(loaders, 'CSVLoaderWithSummary', None)
    document = getattr(loaders, 'Document', None)
    if loader is None or document is None:
        return False
    try:
        import earendel_tabular
    except ImportError:
        return False

    def load(self):
        text = earendel_tabular.preview_text(self.file_path)
        return [document(page_content=text, metadata={'source': self.file_path})]

    loader.load = load
    return True


def patch_excel_loader(loaders):
    """The same for workbooks: Open WebUI's pandas fallback stores every sheet whole as text (the
    `unstructured` loader is not in the bundle). False when this Open WebUI differs."""
    loader = getattr(loaders, 'ExcelLoader', None)
    document = getattr(loaders, 'Document', None)
    if loader is None or document is None:
        return False
    try:
        import earendel_tabular
    except ImportError:
        return False
    original = loader.load

    def load(self):
        try:
            text = earendel_tabular.workbook_preview_text(self.file_path)
        except Exception:
            try:  # .xls: pandas with xlrd, the first rows of each sheet only
                import pandas as pd
                sheets = pd.read_excel(self.file_path, sheet_name=None, nrows=earendel_tabular.PREVIEW_LINES)
                text = '\n\n'.join(f'Sheet: {name}\n{frame.to_string(index=False)}' for name, frame in sheets.items())
            except Exception:
                return original(self)
        return [document(page_content=text, metadata={'source': self.file_path})]

    loader.load = load
    return True


def patch_xml_loader(loaders):
    """XML: Open WebUI stores the whole text (TextLoader, `unstructured` is not in the bundle) and
    embeds it. A larger file is stored as its first lines; the host reads its records as tables.
    False when this Open WebUI differs."""
    chooser = getattr(loaders, 'Loader', None)
    document = getattr(loaders, 'Document', None)
    if chooser is None or document is None or not hasattr(chooser, '_get_loader'):
        return False
    try:
        import earendel_tabular
    except ImportError:
        return False
    original = chooser._get_loader

    class XmlLoader:
        def __init__(self, file_path):
            self.file_path = file_path

        def load(self):
            return [document(page_content=earendel_tabular.xml_text(self.file_path), metadata={'source': self.file_path})]

    def _get_loader(self, filename, file_content_type, file_path):
        if isinstance(filename, str) and filename.lower().endswith('.xml'):
            return XmlLoader(file_path)
        return original(self, filename, file_content_type, file_path)

    chooser._get_loader = _get_loader
    return True


def arguments(argv):
    if len(argv) != 4 or argv[2] != '--port' or not argv[3].isdigit():
        raise SystemExit('usage: serve.py <site-packages> --port N')
    return argv[1], int(argv[3])


def main(argv):
    site_packages, port = arguments(argv)
    sys.path.insert(0, site_packages)
    if not os.environ.get('WEBUI_SECRET_KEY'):
        raise SystemExit('WEBUI_SECRET_KEY is not set')
    threading.Thread(target=watch_parent, args=(os.getppid(),), daemon=True).start()
    os.environ['FROM_INIT_PY'] = 'true'
    import open_webui.main  # noqa: F401  (configures paths, migrates the database)
    import open_webui.retrieval.loaders.main as loaders
    if not patch_csv_loader(loaders):
        print('[serve] CSV loader left as Open WebUI ships it', file=sys.stderr)
    if not patch_excel_loader(loaders):
        print('[serve] Excel loader left as Open WebUI ships it', file=sys.stderr)
    if not patch_xml_loader(loaders):
        print('[serve] XML loader left as Open WebUI ships it', file=sys.stderr)
    import uvicorn
    from open_webui.env import UVICORN_WS_PER_MESSAGE_DEFLATE

    uvicorn.run('open_webui.main:app', host='127.0.0.1', port=port, forwarded_allow_ips='127.0.0.1',
                workers=1, ws_per_message_deflate=UVICORN_WS_PER_MESSAGE_DEFLATE,
                timeout_graceful_shutdown=GRACEFUL_S)


if __name__ == '__main__':
    main(sys.argv)
