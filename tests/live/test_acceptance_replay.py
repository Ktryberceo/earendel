"""Replay the English acceptance run of November 30 without the app or a model."""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from acceptance import Client, check_delivery, report
from acceptance_cases import CASES
from acceptance_verify import verify

FIXTURES = Path(__file__).parent / "fixtures" / "acceptance-20261130"
CASES_BY_ID = {case["id"]: case for case in CASES}


class Replay(unittest.TestCase):
    def test_recorded_deliveries(self):
        defects = {
            "5": "No csv",
            "13": "8.*Cornerstone Coffee.*Menu.*Contact",
            "33": "exited 2",
            "37": "No vcf",
        }
        cases = "2 3 4 5 6 7 9 10 11a 12a 13 14 18 21 22 23 24 28 29 32 33 36 37 40 N10".split()
        for cid in cases:
            with self.subTest(case=cid), tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp) / "initial"
                shutil.copytree(FIXTURES / cid, folder)
                answer = folder / "answer.md"
                row = {"answer": answer.read_text() if answer.exists() else ""}
                files = [p for p in folder.iterdir() if p.is_file() and p != answer]
                if cid in defects:
                    with self.assertRaisesRegex(ValueError, defects[cid]):
                        check_delivery(CASES_BY_ID[cid], row, folder, files)
                else:
                    self.assertTrue(check_delivery(CASES_BY_ID[cid], row, folder, files))

    def test_media_attachment_with_unpreviewable_receipt(self):
        client = Client()
        media = FIXTURES / "29" / "beep.wav"
        responses = {
            "/api/v1/files/beep/content?attachment=true": media.read_bytes(),
            "/earendel/artifacts": {
                "artifacts": [
                    {"id": "beep", "relative": "beep.wav", "preview": None, "chat_id": "c", "project": "p"}
                ]
            },
        }
        client.call = lambda path, **kwargs: responses[path]
        with tempfile.TemporaryDirectory() as tmp:
            files, project = client.download(
                "c", {"files": [{"id": "beep", "type": "file", "name": "beep.wav"}]}, Path(tmp), "p"
            )
            self.assertEqual(project, "p")
            self.assertEqual(verify("wav", files[0], CASES_BY_ID["29"]["expect"])["frequency_hz"], 440)

    def test_recheck_empty_saved_message(self):
        client = Client()
        for node, error in [
            ({"done": True, "role": "assistant", "content": ""}, "ended with no text or attachment"),
            ({"done": True, "role": "assistant", "output": [{"type": "unknown"}]}, "could not read"),
            (
                {
                    "done": True,
                    "role": "assistant",
                    "output": [{"type": "message", "content": [{"type": "output_text", "text": ""}]}],
                },
                "ended with no text or attachment",
            ),
            (None, "could not read"),
        ]:
            with self.subTest(node=node):
                client.call = Mock(return_value={"chat": {"history": {"messages": {"a": node}}}})
                with self.assertRaisesRegex(ValueError, error):
                    client.recheck_empty("c", "a")
                client.call.assert_called_once_with("/api/v1/chats/c", web=True)
        client.call = Mock(
            return_value={
                "chat": {
                    "history": {
                        "messages": {"a": {"done": True, "role": "assistant", "content": "Recovered text"}}
                    }
                }
            }
        )
        self.assertEqual(client.recheck_empty("c", "a")["content"], "Recovered text")

    def test_report_quotes_and_pipe(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            report(folder, [{"id": "7", "language": "en", "status": "BLOCKING", "error": "a | b"}], {})
            self.assertIn('"error": "a \\| b"', (folder / "report.md").read_text())

    def test_recalculated_row_month_and_annual_totals(self):
        from openpyxl import load_workbook

        case = CASES_BY_ID["4"]
        original = FIXTURES / "4" / "monthly_budget.xlsx"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / original.name
            for cell, formula, valid in [
                ("N7", "=SUM(N2:N6)", True),
                ("B7", "=SUMPRODUCT(B2:B6)", True),
                ("N7", "=SUM(N2:N5)", False),
                ("N3", "=SUM(B3:L3)", False),
                ("B7", "=SUM(B2:B5)", False),
            ]:
                with self.subTest(cell=cell, formula=formula):
                    book = load_workbook(original)
                    book.active[cell] = formula
                    book.save(path)
                    if valid:
                        self.assertTrue(verify("xlsx", path, case["expect"]))
                    else:
                        with self.assertRaisesRegex(ValueError, cell):
                            verify("xlsx", path, case["expect"])

    def test_budget_with_unlabelled_category_column(self):
        from openpyxl import load_workbook

        case = CASES_BY_ID["4"]
        original = FIXTURES / "4" / "monthly_budget.xlsx"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / original.name
            book = load_workbook(original)
            book.active["A1"] = None
            book.save(path)
            self.assertIn("B7", dict(verify("xlsx", path, case["expect"])["recalculated"]))

    def test_svg_painted_colours(self):
        expect = CASES_BY_ID["24"]["expect"]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "logo.svg"
            for paint in ['fill="#2B6CB0"', 'stroke="rgb(43,108,176)" stroke-width="8"', 'fill="url(#ink)"']:
                gradient = (
                    '<defs><linearGradient id="ink"><stop style="stop-color:#2B6CB0"/></linearGradient></defs>'
                    if "url" in paint
                    else ""
                )
                path.write_text(
                    f'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100">{gradient}<circle cx="50" cy="50" r="45" {paint}/><circle cx="50" cy="50" r="15" fill="white"/></svg>'
                )
                self.assertTrue(verify("svg", path, expect))
            path.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg"><desc>blue white</desc><circle cx="10" cy="10" r="8" fill="red"/></svg>'
            )
            with self.assertRaises(ValueError):
                verify("svg", path, expect)
