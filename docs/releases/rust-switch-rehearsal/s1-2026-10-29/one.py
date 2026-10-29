"""Run a rust_port runner with unittest's loader limited to one test name, then print every Rust call
counter it loaded: one.py <runner> <pattern> <runner args...>"""
import runpy, sys, unittest
runner, pattern = sys.argv[1], sys.argv[2]
unittest.TestLoader.testNamePatterns = [f'*{pattern}*']
sys.argv = [runner] + sys.argv[3:]
code = 0
try:
    runpy.run_path(runner, run_name='__main__')
except SystemExit as stop:
    code = stop.code
for name, module in list(sys.modules.items()):
    calls = getattr(module, 'CALLS', None)
    if hasattr(calls, 'items'):
        nonzero = {k: v for k, v in calls.items() if v}
        print(f'COUNTER {name}: {sum(nonzero.values())} calls {dict(list(nonzero.items())[:6])}')
sys.exit(code)
