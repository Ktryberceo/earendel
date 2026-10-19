"""Developer engine, read once per job from the Earendel support folder (M1.3).

The default is the tool loop with reviewer v2 (Arc Heavy reviewing when installed). The
previous plan actor with review v1 stays available behind the app menu item "Usa il motore
di sviluppo precedente", which writes {"engine": "plan"} to developer-settings.json, until the
bench shows parity and it is removed. Only that explicit value selects it: a missing, damaged
or unknown file means the default.
"""
import json

import resident_model as resident

FILE = 'developer-settings.json'
ENGINES = ('plan', 'tools')
DEFAULT = 'tools'


def path():
    return resident.support_dir() / FILE


def engine():
    try:
        value = json.loads(path().read_text())
    except (OSError, ValueError):
        return DEFAULT
    choice = value.get('engine') if isinstance(value, dict) else None
    return choice if choice in ENGINES else DEFAULT
