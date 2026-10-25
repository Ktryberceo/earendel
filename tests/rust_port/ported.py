"""Which Python host functions have a Rust implementation, and how to call them through the bridge.

One file per ported unit in specs/<name>.py defines SPEC. By default <name> is both the Python
module and the Rust bridge prefix; `module` and `rust` override them (e.g. specs/ollama.py ports
functions of developer_tools and developer_jobs under the Rust prefix `ollama`).
`functions`: names replaced in the module. `state`: module globals sent with every call (the
Rust functions take them as explicit arguments). `hooks`: add bridge-only parameters, such as
object identity that JSON cannot carry. `results`: convert a JSON result back (tuples, objects); a two-parameter converter also gets
the caller's argument objects (to write mutations back in place).
`handles`: True lets non-JSON arguments travel as handles Rust can call back (earendel_core::rpc).
`tests`: the test modules that must pass with the Rust functions in place.
"""
import importlib.util
from pathlib import Path

PORTED = {}
for _path in sorted((Path(__file__).resolve().parent / 'specs').glob('*.py')):
    _spec = importlib.util.spec_from_file_location(f'rust_port_spec_{_path.stem}', _path)
    _module = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_module)
    PORTED[_path.stem] = _module.SPEC
