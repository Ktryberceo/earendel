"""Run unchanged Python test modules with `FrontendPreview`, `OwnedAPI` and `Workspace` replaced
by the Rust ones (rust_preview.py), and the same modules on Python as the baseline.

    EARENDEL_PREVIEW_HELPER=<target>/release/earendel-preview-helper \\
        python3 tests/rust_port/preview/run_tests.py [--python <interpreter>] [module ...]

Default modules: test_developer_preview, test_developer_api. Output as sandbox/run_tests.py:
per module the passes on Python and on Rust, and every test that passes on Python only.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import traceback
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TESTS = ROOT / 'tests'
sys.path.insert(0, str(HERE.parent / 'sandbox'))
import run_tests as sandbox_runs  # noqa: E402

DEFAULT = ['test_developer_preview', 'test_developer_api']


def worker(impl, module, out):
    os.chdir(TESTS)
    sys.path.insert(0, str(TESTS))
    sys.path.insert(0, str(ROOT / 'scripts'))
    if impl == 'rust':
        sys.path.insert(0, str(HERE))
        import rust_preview
        rust_preview.install()
    try:
        suite = unittest.defaultTestLoader.loadTestsFromName(module)
    except Exception:  # noqa: BLE001 - an import failure is a result
        Path(out).write_text(json.dumps({'import_error': traceback.format_exc()[-3000:]}))
        return
    with open(os.devnull, 'w') as sink:
        runner = unittest.TextTestRunner(stream=sink, resultclass=sandbox_runs.Recorder, verbosity=0)
        result = runner.run(suite)
    Path(out).write_text(json.dumps({'outcomes': result.outcomes}))


def main():
    if '--worker' in sys.argv:
        parser = argparse.ArgumentParser()
        parser.add_argument('modules', nargs='*')
        parser.add_argument('--worker')
        parser.add_argument('--out')
        args = parser.parse_args()
        worker(args.worker, args.modules[0], args.out)
        return 0
    # The sandbox runner's driver, with this file's worker and default modules.
    sandbox_runs.__file__ = __file__
    sandbox_runs.modules_building_workspaces = lambda: list(DEFAULT)
    return sandbox_runs.main()


if __name__ == '__main__':
    sys.exit(main())
