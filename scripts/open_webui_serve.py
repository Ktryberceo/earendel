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
    import uvicorn
    from open_webui.env import UVICORN_WS_PER_MESSAGE_DEFLATE

    uvicorn.run('open_webui.main:app', host='127.0.0.1', port=port, forwarded_allow_ips='127.0.0.1',
                workers=1, ws_per_message_deflate=UVICORN_WS_PER_MESSAGE_DEFLATE,
                timeout_graceful_shutdown=GRACEFUL_S)


if __name__ == '__main__':
    main(sys.argv)
