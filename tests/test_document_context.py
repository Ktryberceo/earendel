"""Final25, register 184: every attached file went to the model whole (the chat filter marked it full
context), 16.6 thousand tokens and the first word at 255 s, while its index was still being built on
the CPU. A small file goes whole; a large one is searched once Open WebUI's record says completed;
while it is still pending or processing, the answer comes from its first pages and says so."""
import asyncio
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import context_budget as cb  # noqa: E402


def body_with(file_id, name):
    item = {"type": "file", "id": file_id, "name": name}
    return {"files": [dict(item)], "messages": [{"role": "system", "content": "Arc."},
                                                {"role": "user", "content": "Chi firma?", "files": [dict(item)]}]}


def lookup_of(records):
    async def lookup(file_id):
        return records.get(file_id)
    return lookup


class DocumentContext(unittest.TestCase):
    def choose(self, body, records):
        return asyncio.run(cb.choose_file_context(body, lookup_of(records)))

    def test_a_small_file_goes_whole_a_large_indexed_one_is_searched(self):
        small = body_with("s", "nota.txt")
        self.assertEqual(self.choose(small, {"s": {"status": "completed", "content": "x" * 1000}}), [])
        self.assertEqual(small["files"][0]["context"], "full")
        large = body_with("l", "relazione.pdf")
        self.assertEqual(self.choose(large, {"l": {"status": "completed", "content": "x" * 70_000}}), [])
        self.assertNotIn("context", large["files"][0], "searched, not sent whole")
        self.assertNotIn("context", large["messages"][1]["files"][0])

    def test_a_large_file_still_being_indexed_answers_from_its_first_pages(self):
        text = "".join(f"Sezione {i}. " + "testo " * 40 for i in range(400))
        for status in ("pending", "processing", None):
            body = body_with("l", "relazione.pdf")
            self.assertEqual(self.choose(body, {"l": {"status": status, "content": text}}), ["relazione.pdf"], status)
            first = body["files"][0]
            self.assertEqual(first["type"], "text")
            self.assertEqual(first["content"], text[:cb.FIRST_PAGES_CHARS])
            self.assertEqual(body["messages"][1]["files"][0]["content"], text[:cb.FIRST_PAGES_CHARS])
        cb.add_system_note(body, cb.reading_note(["relazione.pdf"]))
        self.assertTrue(body["messages"][0]["content"].startswith("Arc.\n<earendel>"))
        self.assertIn(cb.READING_LINE, body["messages"][0]["content"])

    def test_unknown_or_failed_files_go_whole_as_before(self):
        unknown = body_with("u", "a.pdf")
        self.assertEqual(self.choose(unknown, {}), [])
        self.assertEqual(unknown["files"][0]["context"], "full")
        failed = body_with("f", "b.pdf")
        self.assertEqual(self.choose(failed, {"f": {"status": "failed", "content": "x" * 70_000}}), [])
        self.assertEqual(failed["files"][0]["context"], "full", "no index will come: the whole file")

    def test_the_inlet_reads_the_record_and_shows_the_line(self):
        events = []

        async def emit(event):
            events.append(event)

        async def pending(file_id):
            return {"status": "processing", "content": "pagina " * 10_000}
        original = cb.file_record
        cb.file_record = pending
        try:
            body = body_with("l", "relazione.pdf")
            body["model"] = "qwen3.6:35b-coding"
            asyncio.run(cb.Filter().inlet(body, __user__={"id": "u1"}, __event_emitter__=emit))
        finally:
            cb.file_record = original
        self.assertTrue(any(e.get("data", {}).get("description") == cb.READING_LINE for e in events), events)
        self.assertIn(cb.READING_LINE, body["messages"][0]["content"])


if __name__ == "__main__":
    unittest.main()
