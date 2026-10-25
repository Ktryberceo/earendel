"""Bridge spec for chat_context (host/crates/host/src/chat_context.rs). The SQL is built in Rust;
`docker exec … psql` runs only through a Python replacement of `subprocess.run` (the bridge
refuses `docker` itself). Module globals travel as state, so a patched profile is honoured."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location('rust_port_host_resident', Path(__file__).with_name('resident_model.py'))
host = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(host)


def _hook(module, params):
    over = {}
    host.stdlib_seams(over, ('run',))
    params['_over'] = over


SPEC = {
    'module': 'chat_context',
    'functions': ['apply_chat_context'],
    'state': ['CHAT_NUM_CTX', 'COMPACT_AT', 'COMPACT_CAP', 'CHAT_MODELS', 'SUMMARY_PROMPT'],
    'handles': True,
    'hooks': {'apply_chat_context': _hook},
    'results': {'apply_chat_context': host.result},
    'tests': ['test_first_launch'],
}
