"""Write the four big-table fixtures (invented data) for the live run: `python3 tests/live/make_big_table_fixtures.py <folder> [--full]`.

Without --full the movements file has 200,000 rows; with it, 2,000,000 (about 120 MB). The true figures
for the questions in big_tables_questions.json are printed and written to <folder>/truth.json.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import big_table_fixtures as fx  # noqa: E402


def main(argv):
    folder = Path(argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    rows = 2_000_000 if '--full' in argv else 200_000
    text, ledger = fx.ledger()
    (folder / 'scadenziario.csv').write_text(text, encoding='utf-8')
    text, moves = fx.movements(rows)
    (folder / 'movimenti.csv').write_text(text, encoding='utf-8')
    data, book = fx.workbook()
    (folder / 'registro.xlsx').write_bytes(data)
    text, xml = fx.invoices_xml()
    (folder / 'fatture.xml').write_text(text, encoding='utf-8')
    truth = {'scadenziario.csv': ledger, 'movimenti.csv': moves, 'registro.xlsx': book, 'fatture.xml': xml}
    out = json.dumps(truth, default=str, ensure_ascii=False, indent=1)
    (folder / 'truth.json').write_text(out, encoding='utf-8')
    print(out)


if __name__ == '__main__':
    main(sys.argv)
