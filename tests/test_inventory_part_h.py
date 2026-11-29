"""The live inventory's part H without the app: its rows match tests/live/inventory-H.md one for one,
and the truths its generated files carry are the files' own (tests/live/h_fixtures.py)."""

import random
import re
import sys
import tempfile
import unittest
import zipfile
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "live"))

import h_fixtures as hf  # noqa: E402
from inventory_parts import part_h  # noqa: E402


class PartHRows(unittest.TestCase):
    def test_the_module_has_exactly_the_ids_of_the_inventory(self):
        doc = (ROOT / "tests" / "live" / "inventory-H.md").read_text()
        documented = re.findall(r"^\| (H-\d{3}) \|", doc, re.M)
        coded = [r.id for r in part_h.CHECKS]
        self.assertEqual(len(coded), len(set(coded)), "an ID is used twice in part_h.py")
        self.assertEqual(len(documented), len(set(documented)), "an ID is listed twice in inventory-H.md")
        self.assertEqual(sorted(coded), sorted(documented))
        self.assertEqual(coded, sorted(coded), "rows run in ID order")


class Fixtures(unittest.TestCase):
    def test_the_ledger_totals_are_the_files_own(self):
        text, truth = hf.ledger(random.Random(3), rows=200, currencies=True)
        lines = text.splitlines()
        self.assertTrue(lines[0].startswith("Estratto"))  # title lines above the header
        header = lines[3].split(";")
        total = Decimal(0)
        for line in lines[4:]:
            cells = dict(zip(header, line.split(";")))
            total += Decimal(cells["Importo"].replace(".", "").replace(",", "."))
        self.assertEqual(total, sum(truth["by_currency"].values()))
        self.assertEqual(total, sum(truth["by_cat_year"].values()))
        self.assertEqual(len(lines) - 4, truth["rows"])

    def test_the_big_csv_counts_amounts_over_a_thousand(self):
        text, truth = hf.big_csv(random.Random(5), rows=500)
        amounts = [Decimal(l.split(";")[4].replace(".", "").replace(",", ".")) for l in text.splitlines()[4:]]
        self.assertEqual(truth["over_count"], sum(1 for a in amounts if a > 1000))
        self.assertEqual(truth["over_sum"], sum(a for a in amounts if a > 1000))

    def test_the_workbook_is_a_zip_with_two_sheets_and_its_sums(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "w.xlsx"
            truth = hf.workbook(random.Random(1), path)
            with zipfile.ZipFile(path) as z:
                self.assertIn("xl/worksheets/sheet2.xml", z.namelist())
                sheet = z.read("xl/worksheets/sheet2.xml").decode()
            values = re.findall(r"<is><t>([^<]+)</t></is></c><c r=\"C\d+\"><v>([\d.]+)</v>", sheet)
            sums = {}
            for dep, hours in values:
                sums[dep] = sums.get(dep, Decimal(0)) + Decimal(hours)
            self.assertEqual(sums, truth["Febbraio"])

    def test_the_xml_totals_are_the_lines_own(self):
        text, per_client = hf.xml_export(random.Random(2))
        total = sum(Decimal(v) for v in re.findall(r"<importo>([\d.]+)</importo>", text))
        self.assertEqual(total, sum(per_client.values()))

    def test_the_log_counts_its_error_codes(self):
        text, counts = hf.long_log(random.Random(4))
        self.assertGreater(len(text.encode()), 32 * 1024)  # read_file keeps only head and tail without from_line
        for code, n in counts.items():
            self.assertEqual(text.count(f"ERROR {code} "), n)

    def test_the_number_picture_is_a_png(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "n.png"
            hf.number_png(path, "4071")
            self.assertEqual(path.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")

    def test_figures_leave_out_years_and_small_counts(self):
        found = part_h.figures("Nel 2025 sono 12 righe per 1.234,50 € e 7,5 ore")
        self.assertEqual(len(found), 2)
        self.assertIn(Decimal("1234.50"), found[0])
        self.assertIn(Decimal("7.5"), found[1])


if __name__ == "__main__":
    unittest.main()
