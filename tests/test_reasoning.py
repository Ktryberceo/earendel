import os
os.environ.setdefault("EARENDEL_AGENT_OFF", "1")  # never reach a live model from tests
import asyncio
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import reasoning
import task_loop as loop
from reasoning import CANCELLED, EXPIRED, UNVERIFIED, choose, model_answer_passes, resolution

import importlib.util

PIN_PATH = Path(__file__).resolve().parents[1] / "scripts" / "pin-chat-models.py"
SPEC = importlib.util.spec_from_file_location("pin_chat_models", PIN_PATH)
pin_chat_models = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pin_chat_models)


ROOT = Path(__file__).resolve().parents[1]
MEASURED_EXPRESSION = "(8 + 14) * 5 / 2"


class PolicyTests(unittest.TestCase):
    def test_representative_set(self):
        reasoning.check()

    def test_rules_are_not_the_measured_sentences(self):
        for name in ("reasoning.py", "calculator.py", "context_budget.py"):
            text = (ROOT / "scripts" / name).read_text(encoding="utf-8")
            self.assertNotIn("48291", text)
            self.assertNotIn(MEASURED_EXPRESSION, text)
            self.assertNotIn("8 + 14", text)

    def test_copy_instructions_share_one_choice(self):
        short = choose("Rispondi soltanto con 42.")
        sibling = choose("Rispondi soltanto con 7.")
        self.assertEqual(short.kind, sibling.kind)
        self.assertEqual(short.kind, "extraction")
        self.assertFalse(short.think)
        self.assertFalse(sibling.think)

    def test_attached_file_is_not_one_policy(self):
        lookup = choose("Qual è il codice riportato nel documento?", has_files=True)
        summary = choose("Riassumi il contratto e spiega quale clausola pesa di più.", has_files=True)
        self.assertEqual(lookup.kind, "extraction")
        self.assertFalse(lookup.think)
        self.assertEqual(summary.kind, "analysis")
        self.assertTrue(summary.think)

    def test_fast_wrong_answer_does_not_pass(self):
        sibling = "(3 + 9) * 4 / 2"
        self.assertEqual(choose(sibling).verified, "24")
        self.assertEqual(choose(MEASURED_EXPRESSION).kind, "calculation")
        self.assertEqual(choose(MEASURED_EXPRESSION).verified, "55")
        self.assertFalse(choose(MEASURED_EXPRESSION).think)
        self.assertFalse(model_answer_passes(MEASURED_EXPRESSION, "105"))
        self.assertTrue(model_answer_passes(MEASURED_EXPRESSION, "55"))
        self.assertFalse(model_answer_passes("Calcola il totale.", "10"))
        self.assertFalse(model_answer_passes("1 / 0", "0"))
        sent = {
            "messages": [{"role": "system", "content": "Sei Arc su questo Mac."}],
            "user_message": {"role": "user", "content": "17 × 23?"},
        }
        from reasoning import latest_user_text

        question = latest_user_text(sent)
        self.assertEqual(choose(question).verified, "391")
        self.assertFalse(model_answer_passes(question, "403"))
        late = resolution(
            {"kind": "calculation", "verified": "55", "deadline": time.monotonic() - 1},
            "",
            False,
            time.monotonic(),
        )
        self.assertEqual(late["text"], "55")
        self.assertFalse(late["accept"])
        early = resolution(
            {"kind": "calculation", "verified": "24", "deadline": time.monotonic() + 20},
            "",
            False,
            time.monotonic(),
        )
        self.assertEqual(early["text"], "")
        self.assertTrue(early["wait"])

    def test_unverified_calculation_is_a_failure(self):
        turn = {"kind": "calculation", "verified": "", "deadline": time.monotonic() + 20}
        decided = resolution(turn, "10", True, time.monotonic())
        self.assertEqual(decided["outcome"], "fallita")
        self.assertEqual(decided["text"], UNVERIFIED)
        self.assertFalse(decided["accept"])

    def test_expired_analysis_is_declared(self):
        turn = {"kind": "analysis", "verified": "", "deadline": time.monotonic() - 1}
        decided = resolution(turn, "bozza", False, time.monotonic())
        self.assertEqual(decided["outcome"], "scaduta")
        self.assertEqual(decided["text"], EXPIRED)
        self.assertFalse(decided["accept"])

    def test_filter_bundle_chooses_without_a_sibling_import(self):
        source = pin_chat_models.budget_source()
        self.assertNotIn("from calculator import", source)
        self.assertNotIn("from reasoning import", source)
        namespace = {}
        exec(compile(source, "earendel_budget", "exec"), namespace)
        body = {"messages": [{"role": "user", "content": "(3 + 9) * 4 / 2"}]}
        asyncio.run(namespace["Filter"]().inlet(body))
        self.assertFalse(body["options"]["think"])
        self.assertIn("24", body["messages"][0]["content"])


class OutcomeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        loop.ACTIVE.clear()
        loop.LAST.update(notice="", outcome="", at=0.0)
        self.exchange = loop.exchange
        loop.os.environ["EARENDEL_TASK_LOOP_LOG"] = str(Path(tempfile.mkdtemp()) / "log")
        self.calls = []

    async def asyncTearDown(self):
        loop.exchange = self.exchange
        loop.ACTIVE.clear()

    def chat(self, content, done=True):
        return {
            "chat": {
                "history": {
                    "messages": {
                        "asst": {"role": "assistant", "content": content, "done": done, "output": []}
                    }
                }
            }
        }

    async def scripted(self, content, done=True):
        async def exchange(method, path, headers, body, timeout=20):
            self.calls.append((method, path, body))
            if method == "GET" and "/api/v1/chats/" in path:
                return 200, {}, json.dumps(self.chat(content, done)).encode()
            if str(path).endswith("/stop"):
                return 200, {}, b'{"status": true}'
            if str(path).endswith("/event"):
                return 200, {}, b'true'
            if method == "POST" and "/api/v1/chats/" in path:
                return 200, {}, b'{"status": true}'
            return 200, {}, b'{"status": true}'

        loop.exchange = exchange

    def saved(self):
        for method, path, body in self.calls:
            if method == "POST" and "/api/v1/chats/" in path and body:
                return json.loads(body.decode())["chat"]["history"]["messages"]["asst"]["content"]
        return None

    async def test_wrong_number_is_replaced_by_the_calculator(self):
        await self.scripted("105")
        turn = {
            "cancelled": False,
            "provider_tasks": set(),
            "pending_forward": False,
            "chat_id": "chat",
            "message_id": "asst",
            "auth": {"authorization": "Bearer test"},
            "kind": "calculation",
            "verified": "55",
            "deadline": time.monotonic() + 20,
            "started_at": time.monotonic(),
            "phase": "calcolo",
            "outcome": "",
            "notice": "",
            "settled": False,
            "stopped_event": asyncio.Event(),
            "window_id": "",
        }
        await loop.recall(
            {"id": "asst", "messages": [{"role": "user", "content": MEASURED_EXPRESSION}]},
            {"authorization": "Bearer test"},
            "chat",
            "asst",
            "qwen3.5:9b",
            turn,
        )
        self.assertEqual(self.saved(), "55")
        self.assertEqual(turn["outcome"], "risposta")
        self.assertFalse(model_answer_passes(MEASURED_EXPRESSION, "105"))

    async def test_expired_request_is_declared_and_stops(self):
        await self.scripted("ancora", done=False)
        turn = {
            "cancelled": False,
            "provider_tasks": set(),
            "pending_forward": False,
            "chat_id": "chat",
            "message_id": "asst",
            "auth": {"authorization": "Bearer test"},
            "kind": "analysis",
            "verified": "",
            "deadline": time.monotonic() - 1,
            "started_at": time.monotonic() - 130,
            "phase": "pensiero",
            "outcome": "",
            "notice": "",
            "settled": False,
            "stopped_event": asyncio.Event(),
            "window_id": "",
        }
        await loop.recall({"id": "asst"}, {"authorization": "Bearer test"}, "chat", "asst", "qwen3.5:9b", turn)
        self.assertEqual(turn["outcome"], "scaduta")
        self.assertEqual(turn["notice"], EXPIRED)
        self.assertEqual(self.saved(), EXPIRED)
        self.assertTrue(any(path.endswith("/stop") for _method, path, _body in self.calls))

    async def test_cancel_stops_the_wait(self):
        started = time.monotonic()
        released = {"done": False}
        state = {"fetches": 0}

        async def exchange(method, path, headers, body, timeout=20):
            if str(path).endswith("/stop"):
                return 200, {}, b'{"status": true}'
            state["fetches"] += 1
            if state["fetches"] == 1:
                await asyncio.sleep(30)
                released["done"] = True
                return 200, {}, b"{}"
            return 200, {}, b'{"status": true}'

        loop.exchange = exchange
        turn = {
            "cancelled": False,
            "provider_tasks": set(),
            "pending_forward": False,
            "chat_id": "chat",
            "message_id": "asst",
            "auth": {"authorization": "Bearer test"},
            "kind": "analysis",
            "verified": "",
            "deadline": time.monotonic() + 120,
            "started_at": time.monotonic(),
            "phase": "attesa",
            "outcome": "",
            "notice": "",
            "settled": False,
            "stopped_event": asyncio.Event(),
            "window_id": "11111111-1111-1111-1111-111111111111",
        }
        loop.ACTIVE["asst"] = turn
        task = asyncio.create_task(
            loop.recall({"id": "asst"}, {"authorization": "Bearer test"}, "chat", "asst", "qwen3.5:9b", turn)
        )
        turn["task"] = task
        await asyncio.sleep(0.05)
        result = await loop.stop_window(turn["window_id"])
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(turn["outcome"], "annullata")
        self.assertEqual(turn["notice"], CANCELLED)
        self.assertTrue(result["stopped"] or turn["cancelled"])
        self.assertFalse(released["done"])
        self.assertLess(time.monotonic() - started, 2)

    async def test_progress_has_kind_and_limit_without_the_question(self):
        turn = {
            "kind": "analysis",
            "phase": "pensiero",
            "outcome": "",
            "notice": "",
            "started_at": time.monotonic() - 2,
            "limit_s": 120,
        }
        view = reasoning.progress_of(turn, time.monotonic())
        self.assertEqual(view["kind"], "analysis")
        self.assertEqual(view["limit_s"], 120)
        self.assertGreater(view["elapsed_ms"], 0)
        self.assertNotIn("question", view)
        self.assertIn("ragionando", view["label"].lower())


class JobProgressExposureTests(unittest.TestCase):
    def test_progress_exposes_only_sanitized_snapshot_and_does_not_invent_stream_activity(self):
        from types import SimpleNamespace
        turn = {'started_at': 10, 'developer_job': SimpleNamespace(progress_snapshot=lambda now: {
            'phase':'generation','round':2,'round_limit':12,'output_bytes':24,
            'thinking_bytes':0,'checks_started':0,'checks_completed':0,'checks_passed':0,'checks_failed':0,
            'last_fragment_age_ms':1000,'last_event_age_ms':1000,'phase_elapsed_ms':2000,
            'prompt':'PRIVATE','path':'/private/source'})}
        actual = reasoning.progress_of(turn, 20)['developer_progress']
        self.assertEqual(actual['output_bytes'],24)
        self.assertNotIn('PRIVATE',json.dumps(actual)); self.assertNotIn('path',actual)
        turn['developer_job'].progress_snapshot = lambda now: {'phase':'PRIVATE','output_bytes':True,'round':9999,'checks_failed':-1}
        self.assertEqual(reasoning.progress_of(turn,20).get('developer_progress'),None)



if __name__ == "__main__":
    unittest.main()
