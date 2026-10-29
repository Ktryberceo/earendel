"""Classify every Python test of the suite and generate tests/port-map.tsv.

Usage (from anywhere):
    python3 tests/rust_port/classify.py            # regenerate tests/port-map.tsv (keeps status/rust_proof)
    python3 tests/rust_port/classify.py --verify   # also compare the AST test ids with unittest discovery
    python3 tests/rust_port/classify.py --stats    # print counts per kind and module, no write

Test ids are `module.Class.test_name`, exactly what `scripts/check.sh` runs (tests/test_*.py and
tests/test_developer_data.py; module names without package). Everything is static (AST), so listing
is cheap and needs no host import. Classification, per test, over the test body, the decorators of
the test and its class, the class's setUp/tearDown/setUpClass and every helper reachable from them
(methods called through self, module-level functions, classes and globals of the test file or of
another test file it imports from):

  kind        pure       no patch, no private attribute read, no real process/server/Workspace
              boundary   real sandbox-exec / Workspace / subprocess / sockets / HTTP servers, no patch
              whitebox   uses mock.patch (patch, patch.object, patch.dict) or reads private attributes
  modules     host modules (scripts/*.py) the test touches through imports it uses
  patches     number of patch calls/decorators reached
  private     number of reads of `x._name` (x not self/cls) plus uses of `_name` imported from a host module

The map keeps the human/agent-edited columns (status, rust_proof) across regenerations.
"""
import ast
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / 'tests'
SCRIPTS = ROOT / 'scripts'
MAP = TESTS / 'port-map.tsv'
HEADER = ['python_test', 'kind', 'modules', 'status', 'rust_proof', 'patches', 'private']
STATUSES = ('python_only', 'shim', 'rust_test', 'scenario', 'plugin')

HOST = {p.stem.replace('-', '_') for p in SCRIPTS.glob('*.py')}
TEST_BASES = {'TestCase', 'IsolatedAsyncioTestCase', 'AsyncTestCase'}
# Library modules / names that mean "a real process, socket or server is involved".
BOUNDARY_LIBS = {'subprocess', 'socket', 'socketserver', 'http.server', 'http.client', 'multiprocessing'}
BOUNDARY_NAMES = {'Popen', 'HTTPServer', 'ThreadingHTTPServer', 'BaseHTTPRequestHandler', 'start_server',
                  'create_subprocess_exec', 'create_subprocess_shell', 'sandbox-exec', 'Workspace',
                  'start_new_session'}


def test_files():
    return sorted(TESTS.glob('test_*.py'))


class FileIndex:
    """Static facts about one test file."""

    def __init__(self, path):
        self.path = path
        self.name = path.stem
        self.tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        self.imports = {}       # alias -> ('host', module, orig|None) | ('lib', top, full) | ('test', module, orig)
        self.funcs = {}         # top-level function name -> node
        self.classes = {}       # top-level class name -> ClassDef
        self.globals = {}       # top-level assigned/other statements: name -> [stmt]
        self.global_stmts = []
        for node in self.tree.body:
            self._top(node)

    def _top(self, node):
        if isinstance(node, ast.Import):
            for a in node.names:
                self._add_import(a.asname or a.name.split('.')[0], a.name, None)
        elif isinstance(node, ast.ImportFrom):
            if node.module is None:
                return
            for a in node.names:
                self._add_import(a.asname or a.name, node.module, a.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self.funcs[node.name] = node
        elif isinstance(node, ast.ClassDef):
            self.classes[node.name] = node
        elif isinstance(node, (ast.If, ast.Try, ast.With)):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.stmt):
                    self._top(child)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Expr)):
            self.global_stmts.append(node)
            targets = node.targets if isinstance(node, ast.Assign) else [getattr(node, 'target', None)]
            for t in targets:
                for n in ast.walk(t) if t is not None else []:
                    if isinstance(n, ast.Name):
                        self.globals.setdefault(n.id, []).append(node)

    def _add_import(self, alias, module, orig):
        parts = module.split('.')
        if parts[0] == 'scripts' and len(parts) == 2 and parts[1] in HOST:
            self.imports[alias] = ('host', parts[1], None)
        elif parts[0] == 'scripts' and len(parts) == 1 and orig and orig in HOST:   # from scripts import developer_data as d
            self.imports[alias] = ('host', orig, None)
        elif parts[0] in HOST and len(parts) == 1:
            self.imports[alias] = ('host', parts[0], orig)
        elif module.startswith('test_') and (TESTS / f'{parts[0]}.py').exists():
            self.imports[alias] = ('test', parts[0], orig)
        else:
            self.imports[alias] = ('lib', parts[0], module + ('.' + orig if orig else ''))


_INDEX = {}


def index(path):
    if path not in _INDEX:
        _INDEX[path] = FileIndex(path)
    return _INDEX[path]


def class_bases(idx, cls):
    """Names of the bases of a ClassDef as written."""
    out = []
    for b in cls.bases:
        if isinstance(b, ast.Name):
            out.append(b.id)
        elif isinstance(b, ast.Attribute):
            out.append(b.attr)
    return out


def resolve_class(idx, name):
    """(FileIndex, ClassDef) for a class name visible in idx, following test-module imports."""
    if name in idx.classes:
        return idx, idx.classes[name]
    imp = idx.imports.get(name)
    if imp and imp[0] == 'test':
        other = index(TESTS / f'{imp[1]}.py')
        return resolve_class(other, imp[2] or name)
    return None


def mro(idx, cls, seen=None):
    """Class chain [(idx, cls), ...] from the class to its project-local bases."""
    chain = [(idx, cls)]
    for base in class_bases(idx, cls):
        found = resolve_class(idx, base)
        if found and found[1] is not cls:
            chain.extend(mro(found[0], found[1]))
    return chain


def is_test_class(idx, cls):
    for i, c in mro(idx, cls):
        if any(b in TEST_BASES for b in class_bases(i, c)):
            return True
    return False


def enumerate_tests(path):
    """[(class_name, method_name)] in the order unittest would list them (sorted by name per class)."""
    idx = index(path)
    out = []
    for name, cls in idx.classes.items():
        if not is_test_class(idx, cls):
            continue
        methods = set()
        for i, c in mro(idx, cls):
            for n in c.body:
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith('test'):
                    methods.add(n.name)
        out.extend((name, m) for m in sorted(methods))
    # imported test classes are also collected by the loader under this module's namespace
    for alias, imp in idx.imports.items():
        if imp[0] == 'test':
            found = resolve_class(idx, alias)
            if found and is_test_class(*found) and alias not in idx.classes:
                methods = set()
                for i, c in mro(*found):
                    for n in c.body:
                        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith('test'):
                            methods.add(n.name)
                out.extend((alias, m) for m in sorted(methods))
    return out


def all_test_ids():
    ids = []
    for path in test_files():
        ids.extend(f'{path.stem}.{c}.{m}' for c, m in enumerate_tests(path))
    return ids


# ---------------------------------------------------------------- classification

def chain(node):
    """Attribute chain as a list of names, e.g. mock.patch.object -> ['mock', 'patch', 'object']."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return list(reversed(parts))


def is_patch_call(node):
    if not isinstance(node, ast.Call):
        return False
    c = chain(node.func)
    if not c:
        return False
    if c[-1] == 'patch':
        return True
    return len(c) >= 2 and c[-2] == 'patch' and c[-1] in ('object', 'dict', 'multiple')


class Facts:
    def __init__(self):
        self.modules = set()
        self.patches = 0
        self.private = 0
        self.boundary = False

    def merge(self, other):
        self.modules |= other.modules
        self.patches += other.patches
        self.private += other.private
        self.boundary = self.boundary or other.boundary


class Walker:
    """Collects facts from a set of AST nodes and follows project-local helpers once each."""

    def __init__(self):
        self.facts = Facts()
        self.visited = set()

    def visit_nodes(self, idx, nodes, cls_chain):
        for root in nodes:
            self._walk(idx, root, cls_chain)

    def _follow_func(self, idx, node, cls_chain):
        key = (str(idx.path), id(node))
        if key in self.visited:
            return
        self.visited.add(key)
        self.visit_nodes(idx, [node], cls_chain)

    def _follow_class(self, idx, cls):
        key = (str(idx.path), id(cls))
        if key in self.visited:
            return
        self.visited.add(key)
        for n in cls.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.visit_nodes(idx, [n], mro(idx, cls))

    def _follow_global(self, idx, name):
        for stmt in idx.globals.get(name, []):
            key = (str(idx.path), id(stmt))
            if key in self.visited:
                continue
            self.visited.add(key)
            self._walk(idx, stmt, [])

    def _name(self, idx, name, cls_chain):
        imp = idx.imports.get(name)
        if imp:
            kind = imp[0]
            if kind == 'host':
                self.facts.modules.add(imp[1])
                if imp[2] and imp[2].startswith('_') and not imp[2].startswith('__'):
                    self.facts.private += 1
                if imp[2] in BOUNDARY_NAMES:
                    self.facts.boundary = True
            elif kind == 'lib':
                if imp[2] in BOUNDARY_LIBS or imp[1] in BOUNDARY_LIBS or name in BOUNDARY_NAMES \
                        or imp[2].split('.')[-1] in BOUNDARY_NAMES:
                    self.facts.boundary = True
            elif kind == 'test':
                other = index(TESTS / f'{imp[1]}.py')
                target = imp[2] or name
                if target in other.funcs:
                    self._follow_func(other, other.funcs[target], [])
                elif target in other.classes:
                    self._follow_class(other, other.classes[target])
                else:
                    self._follow_global(other, target)
            return
        if name in BOUNDARY_NAMES:
            self.facts.boundary = True
        if name in idx.funcs:
            self._follow_func(idx, idx.funcs[name], [])
        elif name in idx.classes:
            self._follow_class(idx, idx.classes[name])
        elif name in idx.globals:
            self._follow_global(idx, name)

    def _method(self, name, cls_chain):
        for i, c in cls_chain:
            for n in c.body:
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name:
                    self._follow_func(i, n, cls_chain)
                    return

    def _walk(self, idx, root, cls_chain):
        for node in ast.walk(root):
            if is_patch_call(node):
                self.facts.patches += 1
            if isinstance(node, ast.Name):
                self._name(idx, node.id, cls_chain)
            elif isinstance(node, ast.Attribute):
                base = node.value
                if isinstance(base, ast.Name) and base.id in ('self', 'cls'):
                    self._method(node.attr, cls_chain)
                elif node.attr.startswith('_') and not (node.attr.startswith('__') and node.attr.endswith('__')):
                    self.facts.private += 1
                if node.attr in BOUNDARY_NAMES:
                    self.facts.boundary = True
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                s = node.value
                if s == 'sandbox-exec' or s.endswith('/sandbox-exec'):
                    self.facts.boundary = True
                if s.endswith('.py') and '/' not in s.strip('/').split('/')[-1]:
                    stem = s[:-3].replace('-', '_')
                    if stem in HOST:
                        self.facts.modules.add(stem)


def classify(path, cls_name, method):
    idx = index(path)
    found = resolve_class(idx, cls_name)
    cidx, cls = found
    cc = mro(cidx, cls)
    walker = Walker()
    # the test itself, with its decorators and its class's decorators
    fn = None
    for i, c in cc:
        for n in c.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == method:
                fn, fidx = n, i
                break
        if fn:
            break
    walker.visit_nodes(fidx, [fn], cc)
    for i, c in cc:
        walker.visit_nodes(i, c.decorator_list, cc)
    # fixtures: setUp / tearDown / setUpClass / tearDownClass / asyncSetUp, each at its nearest definition
    for hook in ('setUp', 'tearDown', 'setUpClass', 'tearDownClass', 'asyncSetUp', 'asyncTearDown'):
        walker._method(hook, cc)
    # module-level setup of the file (e.g. importlib loading a script) counts for module detection only
    f = walker.facts
    if f.patches or f.private:
        kind = 'whitebox'
    elif f.boundary:
        kind = 'boundary'
    else:
        kind = 'pure'
    return kind, sorted(f.modules), f.patches, f.private


# ---------------------------------------------------------------- map file

def read_map(path=MAP):
    rows = {}
    if not path.exists():
        return rows
    lines = path.read_text(encoding='utf-8').splitlines()
    for line in lines[1:]:
        if not line.strip():
            continue
        cols = line.split('\t')
        cols += [''] * (len(HEADER) - len(cols))
        rows[cols[0]] = dict(zip(HEADER, cols))
    return rows


def build_rows():
    old = read_map()
    rows = []
    for path in test_files():
        for cls, method in enumerate_tests(path):
            tid = f'{path.stem}.{cls}.{method}'
            kind, modules, patches, private = classify(path, cls, method)
            prev = old.get(tid, {})
            rows.append({'python_test': tid, 'kind': kind, 'modules': ','.join(modules),
                         'status': prev.get('status') or 'python_only', 'rust_proof': prev.get('rust_proof', ''),
                         'patches': str(patches), 'private': str(private)})
    return rows, old


def write_map(rows):
    out = ['\t'.join(HEADER)] + ['\t'.join(r[h] for h in HEADER) for r in rows]
    MAP.write_text('\n'.join(out) + '\n', encoding='utf-8')


def verify_with_unittest(ids):
    import os
    import unittest
    sys.path.insert(0, str(TESTS))
    sys.path.insert(0, str(SCRIPTS))
    sys.path.insert(0, str(ROOT))
    os.chdir(TESTS)
    os.environ.setdefault('EARENDEL_AGENT_OFF', '1')
    sys.dont_write_bytecode = True
    loaded = []

    def walk(suite):
        for t in suite:
            if isinstance(t, unittest.TestSuite):
                walk(t)
            else:
                loaded.append(t.id())
    walk(unittest.defaultTestLoader.loadTestsFromNames([p.stem for p in test_files()]))
    return sorted(set(loaded) ^ set(ids)), len(loaded)


def stats(rows):
    by_kind = defaultdict(int)
    for r in rows:
        by_kind[r['kind']] += 1
    return dict(by_kind)


def main(argv):
    rows, old = build_rows()
    if '--stats' not in argv:
        write_map(rows)
        gone = sorted(set(old) - {r['python_test'] for r in rows})
        print(f'wrote {MAP.relative_to(ROOT)}: {len(rows)} tests; dropped {len(gone)} vanished rows')
    print('total', len(rows), 'kinds', stats(rows))
    if '--verify' in argv:
        diff, n = verify_with_unittest([r['python_test'] for r in rows])
        print(f'unittest discovery found {n} tests; symmetric difference with AST ids: {len(diff)}')
        for d in diff[:40]:
            print('  ', d)
        return 1 if diff else 0
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
