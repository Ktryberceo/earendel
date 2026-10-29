"""Differential: model_roles' pure functions in Python and in Rust over a grid of Macs and catalogues.

    cd tests && HOME=<scratch>/home EARENDEL_TEST_ISOLATION=1 EARENDEL_CORE_BRIDGE=<target>/release/earendel-core-bridge \
        <app python3.12> -B rust_port/model_roles_diff.py

`gpu_budget_gib`, `memory_class`, `speed` and `recommend` (results, or exception class and message)
for RAM sizes from 8 to 512 GB (exact and fractional), wired limits, and catalogues mutated the way
test_model_roles does (ranked candidates, measured speeds, holders, licences, an emptied Light).
No I/O: `this_mac` is model_roles_sysctl_diff.py.
"""
import copy
import itertools
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'scripts'))

import bridge  # noqa: E402
import model_roles  # noqa: E402
from specs import model_roles as spec  # noqa: E402

GIB = 1024 ** 3
ORIGINAL = copy.deepcopy(model_roles.CATALOG)


def rust(function, **params):
    spec._hook(model_roles, params)
    return spec.SPEC['results'][function](bridge.shared().call(f'model_roles.{function}', params, {}))


def outcome(call):
    try:
        return ('ok', call())
    except Exception as error:  # noqa: BLE001 - compared as data
        return ('raise', type(error).__name__, str(error))


def catalogs():
    yield 'shipped', copy.deepcopy(ORIGINAL)
    c = copy.deepcopy(ORIGINAL)
    c[5] = dict(c[5], rank=-1, tok_s={64: 5})
    yield 'slow ranked medium', c
    c = copy.deepcopy(ORIGINAL)
    c[5] = dict(c[5], rank=-1, tok_s={64: 12, 32: 3})
    yield 'fast ranked medium', c
    c = copy.deepcopy(ORIGINAL)
    c[3] = dict(c[3], rank=0, tok_s={128: 60, 64: 25})
    c[6] = dict(c[6], rank=1, tok_s={128: 30})
    yield 'ranked heavy candidates', c
    c = copy.deepcopy(ORIGINAL)
    c[8] = dict(c[8], rank=-5, tok_s={128: 99})
    yield 'unshippable ranked first', c
    c = copy.deepcopy(ORIGINAL)
    c[1] = dict(c[1], tok_s={64: 2.5}, rank=0.0)
    c[2] = dict(c[2], tok_s={}, rank=False)
    yield 'holders slow or unmeasured', c
    c = copy.deepcopy(ORIGINAL)
    c[0] = dict(c[0], resident_gib=30)
    yield 'big light (int gib)', c
    c = copy.deepcopy(ORIGINAL)
    del c[0]['holder']
    yield 'no light holder', c
    c = copy.deepcopy(ORIGINAL)
    c[4] = dict(c[4], roles=['medium', 'heavy'], rank=-1, tok_s={64: 30, 128: 30.0})
    yield 'two-role candidate', c


MEMSIZES = [8 * GIB, 16 * GIB, 24 * GIB, 36 * GIB, 48 * GIB, 63 * GIB, 64 * GIB - 1, 64 * GIB, 96 * GIB,
            127 * GIB + GIB // 2, 128 * GIB, 192 * GIB, 512 * GIB, 0, 1, 34359738368 + 12345, 68719476736 * 3 // 2]
WIRED = [0, 1, 1024, 24 * 1024, 40 * 1024, 56 * 1024, 100 * 1024, 300 * 1024, 49151]


def main():
    cases = differences = 0

    def compare(label, py, rs):
        nonlocal cases, differences
        cases += 1
        if py != rs:
            differences += 1
            print(f'DIFF  {label}\n   python: {py}\n   rust:   {rs}')

    for memsize, wired in itertools.product(MEMSIZES, WIRED):
        compare(f'gpu_budget_gib({memsize}, {wired})', outcome(lambda: model_roles.gpu_budget_gib(memsize, wired)),
                outcome(lambda: rust('gpu_budget_gib', memsize=memsize, wired_limit_mb=wired)))
    for memsize in MEMSIZES + [70.5 * GIB, 12.9 * GIB]:
        compare(f'memory_class({memsize})', outcome(lambda: model_roles.memory_class(memsize)),
                outcome(lambda: rust('memory_class', memsize=memsize)))
    for model, klass in itertools.product([dict(ORIGINAL[2]), dict(ORIGINAL[0]), dict(ORIGINAL[3]),
                                           dict(ORIGINAL[1], tok_s={32: 4, 64: 9, 128: 9.0, 16: None}),
                                           dict(ORIGINAL[1], tok_s={64: None, 128: None})], [16, 36, 64, 128, 256]):
        compare(f"speed({model['tag']}, {klass})", outcome(lambda: model_roles.speed(model, klass)),
                outcome(lambda: rust('speed', model=model, klass=klass)))
    for (name, catalog), memsize, wired in itertools.product(list(catalogs()), MEMSIZES, WIRED[:6]):
        model_roles.CATALOG = catalog
        try:
            compare(f'recommend[{name}]({memsize}, {wired})', outcome(lambda: model_roles.recommend(memsize, wired)),
                    outcome(lambda: rust('recommend', memsize=memsize, wired_limit_mb=wired)))
        finally:
            model_roles.CATALOG = ORIGINAL
    print(f'{cases} cases, {differences} differences')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
