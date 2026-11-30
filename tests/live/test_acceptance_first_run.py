import io
import json
import os
import tempfile
import threading
import unittest
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from test_acceptance import Surfaces
from acceptance import Client, main
from acceptance_first_run import first_cases, observe


class FirstRun(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.setup = self.root / "Library/Logs/Earendel/Setup/session/events.jsonl"
        self.setup.parent.mkdir(parents=True)
        self.setup.write_text('{"stage":"check","phase":"active","elapsed_s":0}\n'
                              '{"stage":"ready","phase":"active","elapsed_s":6.2}\n')

    def test_inventory(self):
        cases = first_cases()
        self.assertEqual([c["kind"] for c in cases], ["answer", "txt", "zip"])
        self.assertTrue(all(c["en"] and c["it"] for c in cases))

    def test_app_exit_keeps_timeline(self):
        with patch("acceptance_first_run.running_app", return_value=None):
            with self.assertRaisesRegex(ValueError, "Earendel"):
                observe(Client(1, 1), self.root)
        self.assertIn("app_stopped", (self.root / "first-run.jsonl").read_text())

    def test_real_routes_setup_account_downloads_and_readiness(self):
        base = Surfaces("first").handler(False)
        samples = []
        class Setup(base):
            def dispatch(self):
                samples.append((self.path, self.headers.get("Authorization")))
                if self.path == "/earendel/downloads":
                    n = sum(p == self.path for p, _ in samples)
                    state = ["paused", "downloading", "downloaded"][min(2, n - 1)]
                    return self.reply({"models": [{"name": "local:big", "title": "Big",
                        "state": state, "total_bytes": 100, "done_bytes": min(n*40, 100),
                        "speed_bps": 17, "eta_s": 2}], "working": "local:big"})
                if self.path == "/":
                    return self.reply(b"<html>Chat</html>")
                if self.path == "/api/config":
                    return self.reply({"name": "Earendel", "onboarding": len(samples) < 3})
                if self.path == "/earendel/status":
                    if not self.headers.get("Authorization"):
                        return self.reply({}, 403)
                    return self.reply({"tone": "ready", "ollama": {"reachable": True}})
                if self.path == "/api/v1/auths/":
                    return self.reply({"id":"u1", "name":"New user", "role":"admin", "token":"private"})
                return super().dispatch()
            do_GET = dispatch

        with ThreadingHTTPServer(("127.0.0.1", 0), Setup) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.shutdown)
            client = Client(server.server_port, server.server_port, 0)
            support = self.root / "Library/Application Support/Earendel"
            support.mkdir(parents=True)
            (support / "engine-port").write_text(str(server.server_port))
            with patch.dict(os.environ, {"HOME": str(self.root)}, clear=True), \
                 patch("acceptance_first_run.running_app", return_value=Path("/fixture/Earendel")), \
                 patch("acceptance_first_run.local_token", return_value="private"):
                observe(client, self.root)
        events = [json.loads(s) for s in (self.root / "first-run.jsonl").read_text().splitlines()]
        self.assertEqual([e["stage"] for e in events if e["event"] == "setup"], ["check", "ready"])
        self.assertEqual([e["state"] for e in events if e["event"] == "download"], ["paused","downloading","downloaded"])
        self.assertEqual(next(e for e in events if e["event"] == "account")["id"], "u1")
        self.assertEqual(sum(e["event"] == "chat_ready" for e in events), 1)
        self.assertTrue(all(auth is None for path, auth in samples if path == "/earendel/downloads"))
        self.assertNotIn("private", str(events))
        self.assertEqual(client.token, "private")

    def test_command_runs_three_cases_and_reports_downloaded_artifacts(self):
        class Deliveries(Surfaces):
            def handler(self, web):
                base = super().handler(web)
                state = self

                class Handler(base):
                    def reply(self, data, status=200):
                        if state.sent:
                            title = state.chats[state.sent["chat_id"]]["title"]
                            if self.path == "/earendel/task-loop" and state.active:
                                route = "chat" if "-question-" in title else "file"
                                data["turns"] = [{"route": route}]
                            if self.path.startswith("/api/v1/chats/") and "chat" in data:
                                msg = data["chat"]["history"]["messages"].get(state.sent["id"], {})
                                if msg.get("done"):
                                    if "-question-" in title:
                                        msg.update(content="Tokyo.", files=[])
                                    elif "-38-" in title:
                                        msg["files"][0]["name"] = "work.zip"
                            if self.path.startswith("/api/v1/files/answer-file/content"):
                                if "-38-" in title:
                                    buf = io.BytesIO()
                                    with zipfile.ZipFile(buf, "w") as archive:
                                        archive.writestr("README.md", "Run python main.py")
                                        archive.writestr("main.py", "import lib; print(lib.VALUE)")
                                        archive.writestr("lib.py", "VALUE = 1")
                                    data = buf.getvalue()
                                else:
                                    data = b"Mountain hiking: boots, backpack, jacket."
                        return super().reply(data, status)
                return Handler

        with Deliveries("first").client() as client:
            # The observer's network and native setup are covered by the other fixture.
            with patch("acceptance.Client", return_value=client), \
                 patch("acceptance_first_run.observe", return_value="fixture-model") as observer, patch.object(client, "connect"):
                self.assertEqual(main(["--first-run", "--language", "en", "--output", str(self.root)]), 0)
                observer.assert_called_once()
        report, = self.root.glob("accept-*/report.json")
        rows = json.loads(report.read_text())["cases"]
        self.assertEqual([r["id"] for r in rows], ["question", "6", "38"])
        self.assertTrue(all(r["status"] == "PASS" for r in rows))
