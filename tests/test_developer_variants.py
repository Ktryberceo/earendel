"""Input variants (M1.12): the same data written the way real exports differ, and the tool that
runs the program on each one. 2026-10-23: a script tested only on its own sample read "33:42"
as 3342 on a real export; this tool shows that difference to the model before finish."""
import csv
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import developer_variants as variants
import developer_tools as tools
from developer_tools import ToolLoopJob
from developer_workspace import Workspace, WorkspaceError
from test_developer_tools import MemoryWorkspace, Scripted, call, contract, tool_results, turn

RUNS = 'Data;Distanza (km);Durata;Note\n01/03/2026;5,2;33:42;facile\n15/03/2026;10,5;1:07:05;lungo\n'


def by_name(text):
    made, skipped = variants.variants(text)
    return {v['name']: v for v in made}, {s['name']: s['why'] for s in skipped}


def rows(text, delimiter):
    lines = [line for line in text.lstrip('﻿').splitlines() if line.strip()]
    return list(csv.reader(io.StringIO('\n'.join(lines)), delimiter=delimiter))


class VariantGeneration(unittest.TestCase):
    def test_a_table_gets_every_applicable_variant(self):
        made, skipped = by_name(RUNS)
        for name in ('delimiter-comma', 'delimiter-tab', 'decimal-point', 'date-iso', 'date-dot',
                     'date-time', 'duration-hms', 'duration-ms', 'bom', 'crlf', 'blank-lines',
                     'no-final-newline', 'header-words', 'column-order', 'extra-column'):
            self.assertIn(name, made)
        self.assertNotIn('delimiter-semicolon', made)
        self.assertIn('thousands', skipped)  # no value reaches 1000: nothing to group

    def test_variants_keep_the_values(self):
        made, _ = by_name(RUNS)
        original = rows(RUNS, ';')
        self.assertEqual(rows(made['delimiter-comma']['text'], ','), original)
        self.assertIn('"5,2"', made['delimiter-comma']['text'])
        self.assertEqual(rows(made['delimiter-tab']['text'], '\t'), original)
        self.assertEqual(rows(made['bom']['text'], ';'), original)
        self.assertTrue(made['bom']['text'].startswith('﻿'))
        self.assertEqual(made['crlf']['text'], RUNS.replace('\n', '\r\n'))
        self.assertEqual(rows(made['blank-lines']['text'], ';'), original)
        self.assertEqual(made['no-final-newline']['text'], RUNS.rstrip('\n'))
        point = rows(made['decimal-point']['text'], ';')
        self.assertEqual([r[1] for r in point[1:]], ['5.2', '10.5'])
        self.assertEqual([r[0] for r in rows(made['date-iso']['text'], ';')[1:]], ['2026-03-01', '2026-03-15'])
        self.assertEqual([r[0] for r in rows(made['date-dot']['text'], ';')[1:]], ['01.03.2026', '15.03.2026'])
        self.assertEqual([r[0] for r in rows(made['date-time']['text'], ';')[1:]],
                         ['01/03/2026 00:00', '15/03/2026 00:00'])
        self.assertEqual([r[2] for r in rows(made['duration-hms']['text'], ';')[1:]], ['0:33:42', '1:07:05'])
        self.assertEqual([r[2] for r in rows(made['duration-ms']['text'], ';')[1:]], ['33:42', '67:05'])

    def test_column_changes_keep_every_value_under_its_header(self):
        made, _ = by_name(RUNS)
        original = [dict(zip(rows(RUNS, ';')[0], r)) for r in rows(RUNS, ';')[1:]]
        for name in ('column-order', 'extra-column'):
            table = rows(made[name]['text'], ';')
            records = [dict(zip(table[0], r)) for r in table[1:]]
            for before, after in zip(original, records):
                self.assertEqual({k: after[k] for k in before}, before, name)
        self.assertNotEqual(rows(made['column-order']['text'], ';')[0], rows(RUNS, ';')[0])
        self.assertEqual(len(rows(made['extra-column']['text'], ';')[0]), 5)
        header = rows(made['header-words']['text'], ';')[0]
        self.assertNotEqual(header, rows(RUNS, ';')[0])
        self.assertEqual([h.lower() for h in header], [h.lower() for h in rows(RUNS, ';')[0]])

    def test_minutes_column_is_rendered_as_clock_durations(self):
        made, _ = by_name('date,Durata (min),valore\n2026-03-01,33.7,4\n2026-03-02,67.25,5\n')
        self.assertEqual([r[1] for r in rows(made['duration-ms']['text'], ',')[1:]], ['33:42', '67:15'])
        self.assertEqual([r[1] for r in rows(made['duration-hms']['text'], ',')[1:]], ['0:33:42', '1:07:15'])
        self.assertEqual([r[2] for r in rows(made['duration-ms']['text'], ',')[1:]], ['4', '5'])

    def test_no_invented_values(self):
        # 67.0833 minutes is not a whole number of seconds; a time of day is not a duration;
        # a column of plain numbers without a unit is not a duration either.
        _, skipped = by_name('date,minutes,value\n2026-03-01,33.7,4\n2026-03-02,67.0833,5\n')
        self.assertIn('duration-ms', skipped)
        _, skipped = by_name('Giorno;Ora;Valore\n01/03/2026;14:30;4\n02/03/2026;09:05;5\n')
        self.assertIn('duration-ms', skipped)

    def test_thousands_separators_for_large_values(self):
        made, _ = by_name('Data;Importo\n01/03/2026;1234,5\n02/03/2026;-20,1\n')
        self.assertEqual([r[1] for r in rows(made['thousands']['text'], ';')[1:]], ['1.234,5', '-20,1'])
        self.assertEqual([r[1] for r in rows(made['decimal-point']['text'], ';')[1:]], ['1234.5', '-20.1'])

    def test_plain_text_gets_only_line_variants(self):
        made, skipped = by_name('GET /a 200\nGET /b 404\n')
        self.assertEqual(set(made), {'bom', 'crlf', 'blank-lines', 'no-final-newline'})
        self.assertIn('not a table', skipped['delimiter-comma'])

    def test_comparison_ignores_spacing_and_values_echoed_as_written(self):
        self.assertTrue(variants.same_output('Ritmo: 6:15 min/km\n', 'Ritmo:  6:15 min/km\r\n\n', {}))
        self.assertTrue(variants.same_output('Picco il 01/03/2026: 5,2\n', 'Picco il 2026-03-01: 5,2\n',
                                             {'01/03/2026': '2026-03-01'}))
        self.assertFalse(variants.same_output('Totale 15,25\n', 'Totale 15.25\n', {'5,2': '5.2'}))
        self.assertFalse(variants.same_output('Ritmo: 6:15\n', 'Ritmo: 837\n', {}))


PROGRAM = r'''import csv, datetime, io, re, sys, unicodedata

def norm(name):
    text = unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode().lower()
    return ' '.join(re.findall(r'[a-z0-9]+', text))

def number(cell):
    cell = cell.strip()
    if ',' in cell and '.' in cell:
        cell = cell.replace('.', '').replace(',', '.') if cell.rfind(',') > cell.rfind('.') else cell.replace(',', '')
    return float(cell.replace(',', '.'))

def seconds(cell):
    if ':' in cell:
        total = 0
        for part in cell.split(':'):
            total = total * 60 + int(part)
        return total
    return number(cell) * 60

def date(cell):
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d.%m.%Y'):
        try:
            return datetime.datetime.strptime(cell.strip()[:10], fmt).date()
        except ValueError:
            pass
    raise SystemExit('bad date ' + cell)

text = open(sys.argv[1], encoding='utf-8-sig').read() if len(sys.argv) > 1 else sys.stdin.read().lstrip('﻿')
lines = [line for line in text.splitlines() if line.strip()]
delimiter = max(';\t,', key=lines[0].count)
table = list(csv.reader(io.StringIO('\n'.join(lines)), delimiter=delimiter))
names = [norm(h) for h in table[0]]
col = lambda word: next(i for i, n in enumerate(names) if n.split() and n.split()[0] == word)
when, km, dur = col('data'), col('distanza'), col('durata')
for row in table[1:]:
    pace = round(SECONDS(row[dur]) / number(row[km]))
    print(date(row[when]).isoformat(), 'pace %d:%02d/km' % divmod(pace, 60))
'''
ROBUST = PROGRAM.replace('SECONDS', 'seconds')
# The 2026-10-23 defect: written against a sample in whole minutes, it reads 33:42 as 3342.
NAIVE = PROGRAM.replace('SECONDS(row[dur])', "number(row[dur].replace(':', '')) * 60")
SAMPLE = 'Data;Distanza (km);Durata (min)\n01/03/2026;5,2;33,7\n15/03/2026;10,5;67,25\n'


@unittest.skipUnless(shutil.which('sandbox-exec'), 'needs sandbox-exec')
class InputVariantsTool(unittest.IsolatedAsyncioTestCase):
    async def run_tool(self, program, arguments, plant=None):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('main.py', program)
            workspace.write_file('corse.csv', SAMPLE)
            outside = Path(directory) / 'outside'
            outside.mkdir()
            if plant:
                os.symlink(outside, workspace.root / 'build' / 'input-variants')
            chat = Scripted([turn(call('try_input_variants', **arguments))] + [turn()] * 3)
            job = ToolLoopJob(workspace, contract(runtime='python'), 'm', chat=chat, reviewer=None)
            await job.run()
            result = tool_results(chat.seen[1])[-1]
            sources = {row['path'] for row in workspace.list_files()}
            return result, sources, sorted(os.listdir(outside)), workspace

    async def test_a_program_that_reads_real_exports_passes_every_variant(self):
        # A link the program left in build/ is removed, never followed.
        result, sources, outside, _ = await self.run_tool(
            ROBUST, {'command': 'python3 main.py corse.csv', 'input': 'corse.csv'}, plant=True)
        self.assertTrue(result['ok'], json.dumps(result, indent=1))
        self.assertIn('duration-ms', result['variants'])
        self.assertNotIn('changed', result['variants'])
        self.assertEqual(sources, {'main.py', 'corse.csv'})  # variants never become sources
        self.assertEqual(outside, [])

    async def test_minutes_and_seconds_read_as_a_number_are_reported(self):
        result, _, _, _ = await self.run_tool(NAIVE, {'command': 'python3 main.py corse.csv', 'input': 'corse.csv'})
        self.assertFalse(result['ok'])
        table = {line.split('|')[0].strip(): line for line in result['variants'].splitlines()[1:]}
        self.assertIn('changed', table['duration-ms'])
        self.assertIn('changed', table['duration-hms'])
        self.assertIn('same', table['delimiter-comma'])
        shown = json.dumps(result['differences'])
        self.assertIn('pace 6:29/km', shown)  # the original answer next to the wrong one
        self.assertIn('33:42', shown)  # and the input line that caused it

    async def test_input_on_standard_input(self):
        result, _, _, _ = await self.run_tool(ROBUST, {'command': 'python3 main.py', 'input': 'corse.csv', 'how': 'stdin'})
        self.assertTrue(result['ok'], json.dumps(result, indent=1))

    def test_host_writes_only_under_build(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            for path in ('main.py', '.earendel/x', 'build', '../x', 'build/../main.py'):
                with self.assertRaises(WorkspaceError):
                    workspace.write_output(path, b'x')
            workspace.write_output('build/input-variants/a/data.csv', b'x')
            self.assertEqual((workspace.root / 'build/input-variants/a/data.csv').read_bytes(), b'x')
            workspace.remove_output('build/input-variants')
            self.assertFalse((workspace.root / 'build/input-variants').exists())


class InputVariantsArguments(unittest.IsolatedAsyncioTestCase):
    async def test_bad_arguments_are_explained(self):
        workspace = MemoryWorkspace()
        workspace.files['corse.csv'] = SAMPLE
        chat = Scripted([turn(call('try_input_variants', command='python3 main.py', input='corse.csv')),
                         turn(call('try_input_variants', command='python3 main.py x.csv', input='x.csv')),
                         turn(call('try_input_variants', command='python3 main.py corse.csv', input='corse.csv',
                                   how='pipe'))] + [turn()] * 3)
        await ToolLoopJob(workspace, contract(runtime='python'), 'm', chat=chat, reviewer=None).run()
        reasons = [tool_results(chat.seen[i])[-1]['reason'] for i in (1, 2, 3)]
        self.assertEqual(reasons, ['input_not_in_command', 'file_missing', 'invalid_how'])

    def test_tool_description_is_generic(self):
        tool = next(t for t in tools.TOOLS if t['function']['name'] == 'try_input_variants')
        text = json.dumps(tool).lower()
        for word in ('pace', 'running', 'km', 'durata', 'corse', 'bank', 'temperat'):
            self.assertNotIn(word, text)


if __name__ == '__main__':
    unittest.main()
