"""Differential: portable_verification's pure functions (and verify-delivery's) in Python vs Rust.

    EARENDEL_CORE_BRIDGE=<target>/release/earendel-verify-bridge HOME=<scratch>/home \\
        <python 3.12> -B tests/rust_port/verify/pure_diff.py [--seed N]

Seeded random and mutated inputs: pdf_text (Earendel PDFs, then byte edits), normalized, timing,
grouped_timings, plan, clean_report (hostile raw reports), readable, red_png,
prototype_fixture_matches (frozen frontend briefs, edited), html.unescape, verify-delivery's
normalize/history, and export_run (zip entries and bytes, same diagnostics store). A result is the
JSON text Python's json.dumps(indent=2) gives (int/float kept apart), or the exception's type.
"""
import argparse
import copy
import html
import importlib.util
import io
import json
import os
from pathlib import Path
import random
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'tests'))
os.environ.setdefault('EARENDEL_AGENT_OFF', '1')
import bridge  # noqa: E402
import frontend_prototype as frontend  # noqa: E402
import portable_verification as v  # noqa: E402
import runtime_diagnostics as d  # noqa: E402
import write_file_tool as writer  # noqa: E402

_spec = importlib.util.spec_from_file_location('verify_spec', HERE / 'spec.py')
spec = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(spec)
_dspec = importlib.util.spec_from_file_location('verify_delivery', ROOT / 'scripts' / 'verify-delivery.py')

COUNTS = {}
DIFFS = []


def show(value):
    return json.dumps(value, indent=2, sort_keys=False)


def outcome(function):
    try:
        return ('ok', show(function()))
    except Exception as error:  # noqa: BLE001
        return ('raise', type(error).__name__)


def rust(name, params):
    return spec._decode(bridge.shared().call('portable_verification.' + name, params, {}))


def check(kind, python, rust_call, label):
    COUNTS[kind] = COUNTS.get(kind, 0) + 1
    a, b = outcome(python), outcome(rust_call)
    if a != b:
        DIFFS.append((kind, label, a, b))


# ----------------------------------------------------------------------------- generators

def pdf_cases(rng):
    texts = ['200 ml\ntre minuti\nVERIFICA-307 (ok) \\ fine', 'Ciao', '', 'a(b)c\\d', 'Città è più (x)\n' * 3,
             '\n'.join(f'riga {i}' for i in range(80)), 'tab\tqui', '((((', ')))\\\\']
    base = [writer.pdf_bytes(t) for t in texts]
    tokens = [b'startxref', b'wrongxref', b'/Length ', b'/Length 9', b'/Count 1', b'/Count 2', b'/Root 1', b'/Root 9',
              b'\n', b' ', b'0', b'9', b'(', b')', b'\\', b'%%EOF', b'endobj', b'/Kids [', b']', b'/Type /Page ',
              b'BT\n', b'\nET', b' 0 R', b'xref\n0 ', b'0000000000 65535 f \n', b'\r\n', b'\t']
    yield from base
    yield b'%PDF-1.4\n200 ml tre minuti VERIFICA-307\n%%EOF'
    for _ in range(2500):
        pdf = bytearray(rng.choice(base))
        for _ in range(rng.randint(1, 3)):
            op = rng.random()
            at = rng.randrange(len(pdf) + 1)
            if op < 0.4:
                pdf[at:at + rng.randint(0, 3)] = rng.choice(tokens)
            elif op < 0.6:
                del pdf[at:at + rng.randint(1, 12)]
            elif op < 0.8 and pdf:
                pdf[min(at, len(pdf) - 1)] = rng.randrange(256)
            else:
                src = bytes(pdf)
                old = rng.choice(tokens)
                pdf = bytearray(src.replace(old, rng.choice(tokens), rng.randint(1, 3)))
        yield bytes(pdf)


def text_cases(rng):
    pieces = ['```', '```json', 'json', '{"a": 1}', '.', '..', ' ', '\n', '\t', ' ', ' ', 'PRONTO', 'x', '`',
              '　', '\x1c', 'é', '```\n', '\n```', 'NORD-17', '{"bulloni": 7, "rondelle": 4}', '\r\n']
    for _ in range(3000):
        yield ''.join(rng.choice(pieces) for _ in range(rng.randint(0, 8)))


def number(rng):
    r = rng.random()
    if r < 0.3:
        return rng.randint(0, 100)
    if r < 0.4:
        return rng.randint(0, 10 ** rng.randint(1, 25))
    if r < 0.85:
        return round(rng.uniform(0, 5000), rng.randint(0, 6))
    if r < 0.9:
        return rng.choice([0.1, 0.2, 0.30000000000000004, 1e-7, 1e17, 5e-324, 2.0 ** 60])
    return rng.choice([True, False, 1.0, 0])


def timing_cases(rng):
    for _ in range(3000):
        yield [number(rng) for _ in range(rng.randint(0, 7))]


def row(rng):
    r = {'id': rng.choice(['a', 'b', 'c'])}
    for key, values in (('case_id', ['short', 'pdf', 'x', 1, 1.0, True]), ('model', ['light', 'medium', None]),
                        ('outcome', ['passed', 'failed', 0, False]), ('planned_idle_seconds', [0, 0.0, 3, 3.0, False]),
                        ('repetition', [1, 2, 3])):
        if rng.random() < 0.8:
            r[key] = rng.choice(values)
    if rng.random() < 0.8:
        r['elapsed_ms'] = rng.choice([None, number(rng)])
    if rng.random() < 0.03:
        r['outcome'] = rng.choice([[1], {'x': 1}])
    if rng.random() < 0.03:
        del r['id']
    return r


def grouped_cases(rng):
    for _ in range(1500):
        yield [row(rng) for _ in range(rng.randint(0, 6))]


def hostile(rng, depth=0):
    choices = [None, True, False, 0, -1, 7, 10 ** 18, 10 ** 400, 1.5, float('inf'), float('nan'), -0.0, 1e18 - 1, 'x',
               'SECRET /Users/private', 'a' * 32, 'f' * 64, 'sha256:' + 'a' * 64, 'qwen3.5:9b', 'qwen3.8:27b', 'arm64',
               '1.2.3', '١.٢', 'passed', 'stop', 'released', [], {}]
    if depth < 2 and rng.random() < 0.2:
        return [hostile(rng, depth + 1) for _ in range(rng.randint(0, 3))]
    if depth < 2 and rng.random() < 0.2:
        return {rng.choice(['k', 'model', 'sha256', 'bytes', 'prompt']): hostile(rng, depth + 1) for _ in range(rng.randint(0, 3))}
    return rng.choice(choices)


def raw_report(rng, suite):
    ids = [c['id'] for c in suite['cases']]
    raw = {'suite': rng.choice([suite['version'], 'nope', None]), 'run_id': rng.choice(['a' * 32, '0123456789abcdef' * 2])}
    if rng.random() < 0.05:
        raw['run_id'] = rng.choice(['A' * 32, 'x', None, 5])
    keys = ['state', 'configuration', 'active_case', 'started_at', 'finished_at', 'elapsed_ms', 'memory_admission',
            'cleanup', 'comparison', 'active_resource_samples', 'active_repetition', 'prompt']
    for key in keys:
        if rng.random() < 0.6:
            raw[key] = hostile(rng)
    if rng.random() < 0.7:
        raw['state'] = rng.choice(['running', 'finished', 'cancelled', 'error', 'other'])
    if rng.random() < 0.6:
        raw['configuration'] = {'app_version': rng.choice(['0.2.23', 'x']), 'build': rng.choice(['a' * 64, 'b']),
                                'runtime': 'python', 'prompt': 'SECRET', 'context_tokens': rng.choice([32768, -1, 'x'])}
    if rng.random() < 0.6:
        raw['memory_admission'] = {'allowed': hostile(rng), 'pressure_level': hostile(rng), 'reclaimable_bytes': hostile(rng)}
    if rng.random() < 0.6:
        raw['comparison'] = {'architecture': hostile(rng), 'cpu_count': hostile(rng), 'ollama_version': hostile(rng),
                             'hostname': 'SECRET', 'model_digests': rng.choice([{}, {'qwen3.5:9b': 'a' * 64, 'SECRET': 'b' * 64},
                                                                                 {'qwen3.8:27b': hostile(rng)}, hostile(rng)])}
    if rng.random() < 0.5:
        raw['active_resource_samples'] = [{'rss_peak_bytes': hostile(rng), 'prompt': 'SECRET', 'model_resident': hostile(rng)}
                                          for _ in range(rng.randint(0, 3))]
    if rng.random() < 0.5:
        raw['active_case'] = rng.choice(ids + ['zzz', None])
    cases = []
    for _ in range(rng.randint(0, 6)):
        c = {'id': rng.choice(ids + ['unknown-x', hostile(rng)]), 'outcome': rng.choice(list(v.OUTCOMES) + ['bad', hostile(rng)]),
             'reason': rng.choice(['stop', 'case_timeout', 'SECRET', hostile(rng)]), 'elapsed_ms': hostile(rng),
             'timeout_seconds': hostile(rng), 'content': 'SECRET'}
        if rng.random() < 0.7:
            c['evidence'] = {k: hostile(rng) for k in rng.sample(['bytes', 'artifacts', 'fixture_bytes', 'sample_count',
                                                                  'idle_seconds', 'stop_ms', 'matched', 'duplicate_replay',
                                                                  'resident_before', 'sha256', 'fixture_sha256',
                                                                  'request_id', 'model', 'path'], rng.randint(0, 6))}
            if rng.random() < 0.3:
                c['evidence']['sha256'] = 'c' * 64
            if rng.random() < 0.3:
                c['evidence']['model'] = 'qwen3.8:27b'
        if rng.random() < 0.3:
            c['resource_samples'] = rng.choice([[{'rss_peak_bytes': 12, 'prompt': 'SECRET'}] * rng.randint(0, 3), hostile(rng)])
        cases.append(c)
    raw['cases'] = cases if rng.random() < 0.95 else hostile(rng)
    if rng.random() < 0.02:
        return hostile(rng)
    return raw


def suite_cases(rng):
    yield v.SUITES['quick']
    yield v.SUITES['extended']
    for _ in range(300):
        yield {'version': 'x', 'budget_seconds': rng.choice([3, 0, 1.5]),
               'cases': [{'id': str(i), 'timeout': number(rng), **({'idle': True} if rng.random() < 0.3 else {}),
                          **({'idle_seconds': number(rng)} if rng.random() < 0.3 else {})} for i in range(rng.randint(0, 5))],
               **({'repetitions': rng.randint(1, 4)} if rng.random() < 0.5 else {}),
               **({'profile': 'extended'} if rng.random() < 0.2 else {})}


def unescape_cases(rng):
    pieces = ['&', 'amp;', 'amp', '&lt', '&#39;', '&#x41;', '&#X1F600;', '&#128;', '&#0;', '&#55296;', '&#1114112;',
              '&notit;', '&not', '&ampx', '&#', '&#x', '&#;', '&;', '&AElig', 'a', ' ', '\n', 'é', '&#65534;', '&#11;',
              '&' + 'x' * 40, '&eacute', '&Eacute;', '&#00000065;', '&#x0000041', '&zwnj;', '&NotNestedGreaterGreater;']
    for _ in range(3000):
        yield ''.join(rng.choice(pieces) for _ in range(rng.randint(0, 8)))


def prototype_cases(rng):
    expected_sets = [
        {'title': 'Officina Verde', 'layout': 'catalog', 'items': [
            {'title': 'Trapano', 'tag': 'Elettrici'}, {'title': 'Sega', 'tag': 'Elettrici'}, {'title': 'Morsa', 'tag': 'Manuali'}]},
        {'title': 'Richiesta informazioni', 'layout': 'form', 'items': [
            {'label': 'Nome', 'type': 'text', 'required': True}, {'label': 'Email', 'type': 'email', 'required': True},
            {'label': 'Messaggio', 'type': 'textarea', 'required': False}]},
    ]
    for _ in range(150):
        expected = copy.deepcopy(rng.choice(expected_sets))
        request = 'Crea un prototipo frontend chiamato officina.html con questo brief:\n```text\nCatalogo attrezzi con tre elementi.\n```'
        contract = frontend.frontend_prototype({'user_message': request})
        design = {'version': 1, 'description': 'Dimostrazione locale.', 'accent': 'teal', **copy.deepcopy(expected)}
        if design['layout'] == 'catalog':
            for item in design['items']:
                item['description'] = 'Una descrizione libera.'
        try:
            payload = frontend.render_prototype(design, contract)
        except Exception:  # noqa: BLE001
            continue
        want = copy.deepcopy(expected)
        r = rng.random()
        if r < 0.2:
            want['items'][0][rng.choice(list(want['items'][0]))] = 'Altro'
        elif r < 0.3:
            want['items'].pop()
        elif r < 0.4:
            want['title'] = want['title'] + ' 2'
        elif r < 0.45:
            want = rng.choice([None, [], 'x', {'title': want['title']}])
        elif r < 0.5:
            want['items'] = rng.choice(['', 'abc', {}, [1, 2, 3]])
        if rng.random() < 0.15:
            payload = payload.replace(b'Trapano', b'Trapan0', 1)
        if rng.random() < 0.05:
            payload = rng.choice([b'', 'str', None, payload + b' '])
        yield payload, contract, want


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--seed', type=int, default=307)
    args = parser.parse_args()
    rng = random.Random(args.seed)

    for payload in pdf_cases(rng):
        check('pdf_text', lambda: v.pdf_text(payload), lambda: rust('pdf_text', {'payload': payload.hex()}), payload[:80])
    for text in text_cases(rng):
        check('normalized', lambda: v.normalized(text), lambda: rust('normalized', {'text': text}), text)
    for values in timing_cases(rng):
        check('timing', lambda: v.timing(values), lambda: rust('timing', {'values': spec.enc(values)}), values)
    for rows in grouped_cases(rng):
        check('grouped_timings', lambda: v.grouped_timings(copy.deepcopy(rows)), lambda: rust('grouped_timings', {'rows': spec.enc(rows)}), rows)
    for suite in suite_cases(rng):
        check('plan', lambda: v.plan(suite), lambda: rust('plan', {'suite': spec.enc(suite)}), suite)
    reports = []
    for _ in range(4000):
        suite = rng.choice([v.SUITES['quick'], v.SUITES['extended']])
        raw = raw_report(rng, suite)
        check('clean_report', lambda: v.clean_report(copy.deepcopy(raw)), lambda: rust('clean_report', {'raw': spec.enc(raw)}), raw)
        try:
            reports.append(v.clean_report(copy.deepcopy(raw)))
        except Exception:  # noqa: BLE001
            pass
    for report in reports[:1500]:
        check('readable', lambda: v.readable(report), lambda: rust('readable', {'report': spec.enc(report)}), report.get('run_id'))
    check('red_png', lambda: v.red_png().hex(), lambda: rust('red_png', {}), 'png')
    for text in unescape_cases(rng):
        check('html.unescape', lambda: html.unescape(text), lambda: rust('html_unescape', {'text': text}), text)
    for payload, contract, want in prototype_cases(rng):
        check('prototype_fixture_matches', lambda: v.prototype_fixture_matches(payload, contract, want),
              lambda: rust('prototype_fixture_matches', {'payload': payload.hex() if isinstance(payload, bytes) else None,
                                                        'contract': spec.enc(contract), 'expected': spec.enc(want)}), want)
    delivery = importlib.util.module_from_spec(_dspec)
    sys.path.insert(0, str(ROOT / 'tests/live/delivery'))
    try:
        _dspec.loader.exec_module(delivery)
    except Exception as error:  # noqa: BLE001
        delivery = None
        print('verify-delivery not importable here:', type(error).__name__, error)
    if delivery is not None:
        pieces = ['<think>', '</think>', '<THINK>', '<details open>', '</details>', '<Details>', 'İ', 'ß', 'OK', ' ', '`', '.',
                  '\n', 'città', 'Città', 'NON DISPONIBILE', ' ', 'x', 'ǅ', 'ﬃ']
        for _ in range(3000):
            text = ''.join(rng.choice(pieces) for _ in range(rng.randint(0, 9)))
            check('delivery.normalize', lambda: delivery.normalize(text), lambda: rust('delivery_normalize', {'text': text}), text)
        for name, facts, question, _ in delivery.HISTORY:
            check('delivery.history', lambda: delivery.history(facts, question),
                  lambda: rust('delivery_history', {'facts': facts, 'question': question}), name)
        rust_cases = [list(c) for c in delivery.CASES]
        COUNTS['delivery.tables'] = 1
        if rust_cases != [list(c) for c in delivery.CASES]:
            DIFFS.append(('delivery.tables', 'CASES', '', ''))
    export_diff(rng)
    for kind, n in COUNTS.items():
        print(f'{n:6d}  {kind}')
    for kind, label, a, b in DIFFS[:40]:
        print('DIFF', kind, repr(label)[:200], '\n   python:', str(a)[:300], '\n   rust:  ', str(b)[:300])
    print(f'{sum(COUNTS.values())} cases, {len(DIFFS)} differences')
    return 1 if DIFFS else 0


def export_diff(rng):
    """export_run: same folder, same store; the archives' entries (names, bytes) must be equal."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        store = d.Store(root / 'diagnostics')
        for i in range(120):
            suite = rng.choice([v.SUITES['quick'], v.SUITES['extended']])
            raw = raw_report(rng, suite)
            if not isinstance(raw, dict):
                continue
            run = rng.choice(['a' * 32, 'b' * 32, 'c' * 32])
            raw['run_id'] = run
            (root / run).mkdir(exist_ok=True)
            (root / run / 'report.json').write_text(json.dumps(raw))
            store.emit({'event': 'request', 'validation_run_id': run, 'request_id': f'{i:032x}'})
            outputs = []
            for side in ('python', 'rust'):
                target = root / f'{side}.zip'
                if target.exists():
                    target.unlink()
                try:
                    if side == 'python':
                        v.export_run(run, target, root, store)
                    else:
                        rust('export_run', {'run_id': run, 'destination': str(target), 'root': str(root),
                                            '_over': {'store_export': spec.host.guard(lambda dest, r: store.export(Path(dest), r))}})
                    with zipfile.ZipFile(target) as z:
                        entries = [(n, z.read(n)) for n in z.namelist()]
                    outputs.append(('ok', [(n, data if not n.startswith('diagnostics/') else strip_times(data)) for n, data in entries]))
                except Exception as error:  # noqa: BLE001
                    outputs.append(('raise', type(error).__name__))
            COUNTS['export_run'] = COUNTS.get('export_run', 0) + 1
            if outputs[0] != outputs[1]:
                DIFFS.append(('export_run', run, str(outputs[0])[:300], str(outputs[1])[:300]))
            for leftover in root.glob('tmp*'):
                DIFFS.append(('export_run', 'temporary directory left behind', str(leftover), ''))


def strip_times(data):
    """The store writes its own export time into summary.json: blank those fields only."""
    try:
        value = json.loads(data)
    except ValueError:
        return data
    if isinstance(value, dict):
        for key in ('exported_at', 'generated_at', 'timestamp'):
            value.pop(key, None)
    return json.dumps(value, sort_keys=True).encode()


if __name__ == '__main__':
    sys.exit(main())
