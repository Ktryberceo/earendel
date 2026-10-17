"""Opt-in developer-mode engine, read once per job from the Earendel support folder.

The menu item in the app writes developer-settings.json. A missing, unreadable or
unknown value means the current engine (plan actor and review v1), so a damaged
file can never turn the experimental path on.
"""
import json

import resident_model as resident

FILE = 'developer-settings.json'
ENGINES = ('plan', 'tools')


def path():
    return resident.support_dir() / FILE


def engine():
    try:
        value = json.loads(path().read_text())
    except (OSError, ValueError):
        return 'plan'
    choice = value.get('engine') if isinstance(value, dict) else None
    return choice if choice in ENGINES else 'plan'
