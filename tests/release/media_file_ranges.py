"""Run with the bundled Python and its open-webui/site-packages as the argument.
Exercise the pinned file-content route and Starlette ASGI response without opening a socket or database.
"""
import ast
import asyncio
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import quote

site = Path(sys.argv[1])
sys.path[:0] = [str(site), str(Path(__file__).resolve().parents[2] / 'scripts')]
from fastapi import Depends, HTTPException, Query
from starlette.responses import FileResponse
from patch_open_webui import PATCHES

route_file = 'open_webui/routers/files.py'
source = (site / route_file).read_text()
for filename, old, new in PATCHES:
    if filename == route_file and new not in source:
        assert source.count(old) == 1
        source = source.replace(old, new)
route = next(node for node in ast.parse(source).body
             if isinstance(node, ast.AsyncFunctionDef) and node.name == 'get_file_content_by_id'
             and any(arg.arg == 'attachment' for arg in node.args.args))
route.decorator_list.clear()
scope = dict(globals(), AsyncSession=object, get_verified_user=None, get_async_session=None)
exec(compile(ast.Module(body=[route], type_ignores=[]), route_file, 'exec'), scope)


async def verify(path, mime, byte_range=None, download=False):
    data = b'0123456789'
    path.write_bytes(data)
    item = SimpleNamespace(user_id='owner', path=path, filename=path.name, meta={'content_type': mime})
    scope.update(Files=SimpleNamespace(get_file_by_id=AsyncMock(return_value=item)),
                 Storage=SimpleNamespace(get_file=lambda path: path))
    response = await scope['get_file_content_by_id']('file', SimpleNamespace(id='owner'), download, None)
    sent = []

    async def send(event):
        sent.append(event)

    headers = [(b'range', byte_range)] if byte_range else []
    await response({'type': 'http', 'asgi': {'spec_version': '2.4'}, 'method': 'GET', 'headers': headers}, None, send)
    start, body = sent[0], b''.join(part['body'] for part in sent[1:])
    headers = dict(start['headers'])
    if byte_range:
        assert (start['status'], body, headers[b'content-range']) == (206, b'2345', b'bytes 2-5/10')
    else:
        assert (start['status'], body) == (200, data)
    assert headers[b'content-length'] == str(len(body)).encode()
    assert headers[b'content-type'] == mime.encode()
    assert headers[b'accept-ranges'] == b'bytes'
    assert headers[b'content-disposition'].startswith(b'attachment;' if download else b'inline;')


async def main():
    with tempfile.TemporaryDirectory() as folder:
        for name, mime in [('circle_animation.mp4', 'video/mp4'), ('tone.wav', 'audio/wav')]:
            for byte_range, download in [(None, False), (b'bytes=2-5', False), (None, True)]:
                await verify(Path(folder) / name, mime, byte_range, download)
    print('PASS: six file responses (video and audio, full, range and download)')


if __name__ == '__main__':
    asyncio.run(main())
