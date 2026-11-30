"""Original requests from the Nov 29–30 live trials and their translations."""

import json
from pathlib import Path

CASES = json.loads(Path(__file__).with_suffix(".json").read_text())
