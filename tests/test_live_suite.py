"""The live suite's own logic, without the app: known answers, number reading, safety guards.

tests/live drives a running Earendel.app and is not part of check.sh; what it decides by itself
(the totals it expects, how it reads «2.064,54», which session it may delete) is tested here.
"""

import contextlib
import csv
import io
import random
import re
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent / "live"))

import known_answers as fixtures  # noqa: E402
import livekit  # noqa: E402
import scenarios  # noqa: E402
import suite  # noqa: E402


class KnownAnswers(unittest.TestCase):
    def test_csv_totals_match_the_file(self):
        text, totals = fixtures.utility_csv(random.Random(7))
        again: dict[int, Decimal] = {}
        for row in csv.DictReader(io.StringIO(text), delimiter=";"):
            year = int(row["data"][:4])
            again[year] = again.get(year, Decimal(0)) + Decimal(row["importo"].replace(",", "."))
        self.assertEqual(totals, again)
        self.assertEqual(sorted(totals), [2023, 2024, 2025])
        self.assertEqual(len(text.splitlines()), 1 + 3 * 10 * 4)

    def test_every_run_has_new_numbers(self):
        self.assertNotEqual(fixtures.utility_csv(random.Random(1))[1], fixtures.utility_csv(random.Random(2))[1])

    def test_long_document_plants_each_fact_once_away_from_the_ends(self):
        text, facts = fixtures.long_document(random.Random(3), kilobytes=60)
        self.assertGreater(len(text.encode()), 60 * 1024)
        tenth = len(text) // 10
        for _, answer in facts:
            at = text.find(answer)
            self.assertGreater(at, tenth, answer)
            self.assertLess(at, len(text) - tenth, answer)

    def test_arithmetic(self):
        question, product = fixtures.arithmetic(random.Random(5))
        a, b = [int(n) for n in re.findall(r"\d+", question)]
        self.assertEqual(a * b, product)


class ReadingNumbers(unittest.TestCase):
    def test_italian_and_english_forms(self):
        for text in ("Nel 2023 hai speso 2.064,54 €.", "2064,54 euro", "total 2,064.54", "2064.54", "2 064,54"):
            self.assertTrue(fixtures.has_number(text, Decimal("2064.54")), text)

    def test_other_numbers_do_not_match(self):
        self.assertFalse(fixtures.has_number("2.064,45 e 1.946,69", Decimal("2064.54")))
        self.assertFalse(fixtures.has_number("circa 2.064 euro", Decimal("2064.54")))

    def test_integers(self):
        self.assertTrue(fixtures.has_number("Fa 2.162.", 2162))
        self.assertTrue(fixtures.has_number("10080", 10080))

    def test_format_it(self):
        self.assertEqual(fixtures.format_it(Decimal("2064.5")), "2.064,50")
        self.assertEqual(fixtures.format_it(Decimal("12.3"), thousands=False), "12,30")

    def test_names(self):
        self.assertTrue(fixtures.has_text("Il guardiano era OTTAVIA MERLINI.", "Ottavia Merlini"))


class FakeDriver(livekit.Driver):
    """Answers find/texts from a script; records every action."""

    def __init__(self, sheet_text: str, page: list[str]):
        super().__init__(dry=False)
        self.sheet_text, self.page, self.actions = sheet_text, page, []

    def run(self, *args, pid=True, quiet=False):
        self.actions.append(args)
        return 0, ""

    def menu(self, item, bar=None):
        self.actions.append(("menu", item))

    def texts(self, window=None, web=False, sheet=False, within=None):
        return [self.sheet_text] if sheet else self.page

    def find(self, *a, **kw):
        return []

    def wait(self, check, timeout, every=0.5):
        return check()


def ctx_with(driver) -> scenarios.Ctx:
    ctx = scenarios.Ctx(d=driver, opts=scenarios.Options(), run_dir=Path(tempfile.mkdtemp()), run_id="r0", rng=random.Random(0))
    ctx.result = livekit.Result("t", "t")
    return ctx


class OnlyTestSessions(unittest.TestCase):
    def pressed(self, driver):
        return [a[2] for a in driver.actions if a[0] == "press"]

    def test_delete_refused_when_the_sheet_names_another_session(self):
        d = FakeDriver("Eliminare «Lista della spesa»? La sessione e i suoi messaggi vengono cancellati.", [])
        ok, detail = ctx_with(d).delete_shown()
        self.assertFalse(ok)
        self.assertIn("refused", detail)
        self.assertEqual(self.pressed(d), ["=Annulla"])

    def test_delete_goes_ahead_for_a_test_session(self):
        d = FakeDriver("Eliminare «[prova] chat r0»?", [])
        ok, _ = ctx_with(d).delete_shown()
        self.assertTrue(ok)
        self.assertEqual(self.pressed(d), ["=Elimina"])

    def test_cleanup_leaves_a_chat_that_is_not_this_runs(self):
        d = FakeDriver("Eliminare «[prova] x»?", ["Ciao, come stai?", "Bene."])
        ctx = ctx_with(d)
        ctx.finish_session("[prova] Quanto fa 12 per 13?", "chat")
        self.assertFalse(any(a[0] == "menu" for a in d.actions), d.actions)
        self.assertEqual(ctx.result.checks[-1].status, "NOTE")

    def test_messages_carry_the_test_prefix(self):
        self.assertEqual(livekit.TEST_PREFIX, "[prova]")


class DryRun(unittest.TestCase):
    def test_quick_dry_run_touches_nothing_and_reports(self):
        out = Path(tempfile.mkdtemp())
        argv = ["suite.py", "--dry-run", "--quick", "--report-dir", str(out)]
        with mock.patch.object(sys, "argv", argv), mock.patch("time.sleep"), contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(livekit.subprocess, "run", wraps=livekit.subprocess.run) as run:
            code = suite.main()
        self.assertEqual(code, 0)
        tool_calls = [c for c in run.call_args_list if str(livekit.TOOL) in str(c)]
        self.assertEqual(tool_calls, [])
        report = next(out.glob("*-dry/report.md")).read_text()
        for name, title, quick, _ in scenarios.SCENARIOS:
            self.assertEqual(quick, title in report, title)
        self.assertIn("Cleanup", report)


if __name__ == "__main__":
    unittest.main()
