description: Python command-line script, standard library first: argparse, csv with the right delimiter, Decimal money, decimal commas, glob, strptime, unittest that imports the script.

# Python CLI with the standard library

Standard library first; pandas, click, requests work from `build/venv` (skill offline-packages).
`python_test` runs `unittest` discovery on `tests/`; `run_command` runs `python3 script.py ARGS` from the project root.

## Rules
- Give the script `main(argv=None) -> int` and `if __name__ == "__main__": sys.exit(main())`.
  A small tool fits in one script. In the job's usual terminal `python3 script.py` runs as in
  any terminal, so `import helpers` of a sibling file works; in the strictest terminal, and
  where the instructions say there is no shell, `run_command python3 script.py` starts Python
  isolated (`-I`) and the script's folder is NOT on `sys.path`. So when a sibling import fails
  with `ModuleNotFoundError`, keep the code in one file or load the sibling by path (as the test
  below loads the script); a program meant for others is safest in one file anyway.
- Results to stdout, warnings and errors to stderr (`print(..., file=sys.stderr)`).
  Exit 0 ok, 1 runtime error; argparse itself exits 2 on bad usage.
- Money: `Decimal` from the original string, never `float`. `Decimal("0.1") + Decimal("0.2")`
  is exactly 0.3; `Decimal(0.1)` is not. Round with `quantize`; `round()` is banker's rounding.
- Open CSV files with `newline=""` (the csv module handles line endings) and
  `encoding="utf-8-sig"` (drops a byte-order mark from Excel exports).
- Choose the delimiter from the header line, or from the request: European exports use `;`
  because `,` is the decimal mark.
- Iterate folders with `sorted(Path(folder).glob("*.csv"))`: glob order is not defined.
- A bad row is reported with file and line, then skipped or fatal as the request says; never
  crash with a traceback on user data.

## Complete, verified example

```python
"""Sum amounts per category from every CSV file in a folder."""
import argparse
import csv
import sys
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path


def parse_amount(text):
    """'1.234,56' -> 1234.56, '1,234.56' -> 1234.56, '-7,5' -> -7.5. No locale module."""
    s = text.strip().replace(" ", "").replace(" ", "")
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):          # 1.234,56: comma is the decimal mark
            s = s.replace(".", "").replace(",", ".")
        else:                                     # 1,234.56: comma groups thousands
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")                   # 7,5
    try:
        return Decimal(s)
    except InvalidOperation:
        raise ValueError(f"invalid amount: {text!r}") from None


def parse_date(text):
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            pass
    raise ValueError(f"invalid date: {text!r}")


def sniff_delimiter(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        first = f.readline()
    return ";" if first.count(";") > first.count(",") else ","


def read_rows(path, errors):
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f, delimiter=sniff_delimiter(path))
        for lineno, row in enumerate(reader, start=2):        # line 1 is the header
            try:
                yield parse_date(row["date"]), row["category"].strip(), parse_amount(row["amount"])
            except (KeyError, ValueError, AttributeError) as exc:   # missing column -> None
                errors.append(f"{path.name}:{lineno}: {exc}")


def summarize(folder, since=None):
    totals, errors = {}, []
    for path in sorted(Path(folder).glob("*.csv")):
        for day, category, amount in read_rows(path, errors):
            if since and day < since:
                continue
            totals[category] = totals.get(category, Decimal("0")) + amount
    return totals, errors


def format_money(value):
    q = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{q:,.2f}"                                           # 1,234.50


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", help="folder with .csv files")
    parser.add_argument("--since", type=parse_date, help="YYYY-MM-DD or DD/MM/YYYY")
    args = parser.parse_args(argv)
    if not Path(args.folder).is_dir():
        print(f"error: not a folder: {args.folder}", file=sys.stderr)
        return 1
    totals, errors = summarize(args.folder, args.since)
    for message in errors:
        print(f"warning: {message}", file=sys.stderr)
    for category in sorted(totals, key=lambda c: (-totals[c], c)):  # total desc, then name
        print(f"{category}\t{format_money(totals[category])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

## Test file: tests/test_report.py

```python
import importlib.util, io, unittest
from contextlib import redirect_stderr, redirect_stdout
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("report", ROOT / "report.py")
report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report)        # load by path: works however the tests are started


class ReportTests(unittest.TestCase):
    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = report.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_amounts(self):
        self.assertEqual(report.parse_amount("1.234,56"), Decimal("1234.56"))
        self.assertEqual(report.parse_amount("-7,5"), Decimal("-7.5"))

    def test_folder(self):
        folder = ROOT / "build" / "test-data"           # tests keep their files under build/
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "a.csv").write_text("date;category;amount\n2024-01-05;food;1.000,50\n"
                                      "bad;food;1\n", encoding="utf-8")
        code, out, err = self.run_main(str(folder))
        self.assertEqual((code, out), (0, "food\t1,000.50\n"))
        self.assertIn("a.csv:3", err)

    def test_bad_option_exits_2(self):
        with self.assertRaises(SystemExit) as ctx, redirect_stderr(io.StringIO()):
            report.main(["x", "--since", "yesterday"])
        self.assertEqual(ctx.exception.code, 2)
```
