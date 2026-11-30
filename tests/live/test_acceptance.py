import contextlib
import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

import socketio
from acceptance import (
    Client,
    answer_shape,
    choose_cases,
    project_sources,
    report,
    run_case,
    updated_files,
)
from acceptance_cases import CASES
from werkzeug.serving import WSGIRequestHandler, make_server


class CaseTests(unittest.TestCase):
    def test_language_and_filter(self):
        self.assertEqual([(c["id"], lang) for c, lang in choose_cases(CASES, "2", "it", None)], [("2", "it")])

    def test_job_body(self):
        self.assertEqual(answer_shape("Done. Open the file.\nWhat Arc did · 3 steps", "en"), [])
        self.assertTrue(answer_shape("I will start.\nINPUT: {}\nOUTPUT: x", "it"))


class Surfaces:
    def __init__(self, mode):
        self.mode = mode
        self.chats, self.routes, self.sent = {}, [], {}
        self.calls = []
        self.active = False

    def handler(self, web):
        state = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def dispatch(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                path = self.path
                state.calls.append((self.command, path))
                if (
                    web
                    and path == "/api/v1/auths/signin"
                    and json.loads(body) == {"email": "test", "password": "pw"}
                ):
                    return self.reply({"token": "fake-token"})
                if web or self.headers.get("Authorization") != "Bearer fake-token":
                    return self.reply({}, 403)
                if path == "/api/v1/files/":
                    assert b"museum-rules.pdf" in body
                    return self.reply({"id": "upload", "filename": "museum-rules.pdf"})
                if path == "/api/v1/chats/new":
                    cid = "chat-" + str(len(state.chats))
                    state.chats[cid] = json.loads(body)["chat"]
                    return self.reply({"id": cid})
                if path == "/api/chat/completions":
                    b = json.loads(body)
                    assert len(self.headers["X-Earendel-Window"]) == 36
                    assert b["session_id"] == state.sid
                    state.sent = b
                    state.io.emit(
                        "events",
                        {
                            "chat_id": b["chat_id"],
                            "message_id": b["id"],
                            "data": {
                                "type": "chat:completion",
                                "data": {"choices": [{"delta": {"content": "First word"}}]},
                            },
                        },
                        to=state.sid,
                    )
                    state.active = True
                    state.n = 0
                    if state.mode == "slow-submit":
                        time.sleep(0.15)
                    return self.reply({"status": True, "task_id": "t1"})
                if path == "/earendel/task-loop":
                    return self.reply(
                        {
                            "upstream": True,
                            "turns": [
                                {
                                    "route": "develop"
                                    if state.mode in {"change", "same", "swapped"}
                                    else "chat"
                                }
                            ]
                            if state.active
                            else [],
                        }
                    )
                if path == "/earendel/machine":
                    return self.reply({})
                if path.startswith("/earendel/sessions/"):
                    return self.reply({"active": state.active, "step": "replying"})
                if path.startswith("/api/v1/chats/"):
                    chat = state.chats[path.rsplit("/", 1)[1]]
                    if body:
                        state.chats[path.rsplit("/", 1)[1]] = json.loads(body)["chat"]
                    elif state.active:
                        state.n += 1
                        row = chat["history"]["messages"][state.sent["id"]]
                        row["content"] = "Closed Mondays; a student ticket costs 9 euros."
                        if state.mode in {"change", "same", "swapped"}:
                            row["content"] = (
                                "Done. Open the file.\n<details>\n<summary>What Arc did · 2 steps</summary>\nUsed a fixture.\n</details>"
                            )
                        if state.n >= 3:
                            row["done"] = True
                            row["files"] = [{"type": "file", "id": "answer-file", "name": "info.txt"}]
                            if state.mode == "wrong":
                                row["content"] = "Open Mondays."
                            state.active = False
                    return self.reply({"chat": chat})
                if path == "/earendel/artifacts/demo/content":
                    revised = state.mode == "change" and len(state.sent["messages"]) > 1
                    return self.reply(b"updated" if revised else b"original")
                if path == "/earendel/artifacts" and state.mode in {"change", "same", "swapped"}:
                    cid = state.sent["chat_id"]
                    project = state.chats[cid]["title"]
                    if state.mode == "swapped" and len(state.sent["messages"]) > 1:
                        project = "unrelated"
                    return self.reply(
                        {
                            "artifacts": [
                                {"chat_id": cid, "project": project, "id": "demo", "relative": "note.txt"}
                            ]
                        }
                    )
                if path == "/earendel/artifacts":
                    return self.reply(
                        {"artifacts": [{"chat_id": "unrelated", "project": "another", "id": "ignored"}]}
                    )
                if path == "/api/v1/files/answer-file/content?attachment=true":
                    return self.reply(b"Extra file")
                return self.reply({}, 404)

            do_GET = do_POST = do_DELETE = dispatch

            def reply(self, data, status=200):
                raw = data if isinstance(data, bytes) else json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        return Handler

    @contextlib.contextmanager
    def client(self):
        io = socketio.Server(async_mode="threading")

        self.io = io

        @io.event
        def connect(sid, environ, auth):
            assert auth == {"token": "fake-token"}
            self.sid = sid

        def login(environ, start):
            assert environ["PATH_INFO"] == "/api/v1/auths/signin"
            assert json.loads(environ["wsgi.input"].read(int(environ["CONTENT_LENGTH"]))) == {
                "email": "test",
                "password": "pw",
            }
            start("200 OK", [("Content-Type", "application/json")])
            return [b'{"token":"fake-token"}']

        class Quiet(WSGIRequestHandler):
            def log(self, *args, **kwargs):
                pass

        app = socketio.WSGIApp(io, login, socketio_path="ws/socket.io")
        with (
            ThreadingHTTPServer(("127.0.0.1", 0), self.handler(False)) as h,
            make_server("127.0.0.1", 0, app, threaded=True, request_handler=Quiet) as w,
        ):
            for s in (h, w):
                threading.Thread(target=s.serve_forever, daemon=True).start()
            try:
                c = Client(h.server_port, w.server_port, 0.005)
                c.signin("test", "pw")
                yield c
            finally:
                c.socket.disconnect()
                h.shutdown()
                w.shutdown()


class DriverTests(unittest.TestCase):
    def check(self, mode, expected):
        case = next(c for c in CASES if c["id"] == "12a")
        with TemporaryDirectory() as tmp, Surfaces(mode).client() as client:
            root = Path(tmp)
            result = run_case(client, case, "en", root / "12a", "fixture", "model")
            self.assertEqual(result["status"], expected, result)
            self.assertEqual(len(client.chats), 1)
            self.assertEqual((root / "12a" / result["files"][0]).read_bytes(), b"Extra file")
            self.assertEqual(result["route"], "chat")
            self.assertIsNotNone(result["seconds_to_first_word"])
            report(root, [result], client.chats)
            self.assertIn(expected, (root / "report.md").read_text())
            self.assertEqual(json.loads((root / "report.json").read_text())["chats"], client.chats)

    def test_two_surfaces_signed_upload_route_first_word_terminal_download(self):
        self.check("ok", "PASS")

    def test_followup_updates_the_same_project_file(self):
        case = dict(
            id="change", en="Write a file", change_en="Revise it", kind="txt", route=["develop"], expect={}
        )
        for mode, expected in [("change", "PASS"), ("same", "BLOCKING"), ("swapped", "BLOCKING")]:
            with self.subTest(mode=mode), TemporaryDirectory() as tmp, Surfaces(mode).client() as client:
                row = run_case(client, case, "en", Path(tmp), "run", "model")
                self.assertEqual(row["status"], expected, row)
                self.assertEqual(len(client.chats), 1)
                self.assertEqual(len(row["turns"]), 2)
                if mode == "change":
                    self.assertEqual(row["turns"][1]["updated"], ["note.txt"])
                    self.assertEqual(row["turns"][0]["first_word_source"], "chat event")

    def test_known_answer_failure_persists(self):
        self.check("wrong", "BLOCKING")


class ProjectTests(unittest.TestCase):
    def test_source_link_and_changed_file(self):
        import zipfile

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "progetto.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("main.py", "print('hello')")
                z.writestr("tests/test_app.py", "def test_ok(): pass")
            project_sources([archive], root / "before")
            project_sources([archive], root / "after")
            with self.assertRaises(ValueError):
                updated_files(root / "before", root / "after")
            (root / "after/main.py").write_text("print('bye')")
            self.assertEqual(updated_files(root / "before", root / "after"), ["main.py"])

    def test_unsafe_zip_rejected(self):
        import zipfile

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "progetto.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("../escape", "bad")
            with self.assertRaises(ValueError):
                project_sources([archive], root / "project")
            self.assertFalse((root / "escape").exists())


class ShapeTests(unittest.TestCase):
    def test_italian_opening_with_english_body(self):
        self.assertTrue(
            answer_shape(
                "Fatto. The program reads the given file and writes the result to the new folder.\nCosa ha fatto Arc · 2 passi",
                "it",
            )
        )

    def test_visible_tool_dump_before_job_summary(self):
        self.assertTrue(
            answer_shape(
                '<details type="tool_calls" open>INPUT: ...</details>Done.\nWhat Arc did · 3 steps', "en"
            )
        )

    def test_reasoning_excluded_from_first_answer(self):
        from acceptance import message_text

        self.assertEqual(
            message_text(
                {"output": [{"type": "reasoning", "content": [{"type": "output_text", "text": "thought"}]}]}
            ),
            "",
        )
        self.assertEqual(
            message_text(
                {"output": [{"type": "message", "content": [{"type": "output_text", "text": "hello"}]}]}
            ),
            "hello",
        )
