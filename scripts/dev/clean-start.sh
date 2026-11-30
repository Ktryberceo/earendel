#!/bin/sh
# Inventory a release installation; the only mutation is the explicit move to Trash.
exec python3 - "$(dirname "$0")/../../packaging/Info.plist" "$@" <<'PY'
import argparse
import json
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import tempfile

parser = argparse.ArgumentParser(allow_abbrev=False, prog="clean-start.sh", description="List Earendel data / Elenca i dati di Earendel.")
parser.add_argument("--move-to-trash", action="store_true", help="Move the listed paths to Trash / Sposta nel Cestino")
parser.add_argument("--include-test-domains", action="store_true", help="Include known UI test preferences")
options = parser.parse_args(sys.argv[2:])
with open(sys.argv[1], "rb") as file:
    domain = plistlib.load(file)["CFBundleIdentifier"]
home = Path(os.environ["HOME"])
if not home.is_absolute() or home == Path("/"):
    sys.exit("Invalid HOME / HOME non valida")
home = home.resolve(strict=True)
library = home / "Library"
trash = home / ".Trash"

def check_processes():
    result = subprocess.run(["ps", "-ww", "-x", "-U", str(os.getuid()), "-o", "comm="],
                            capture_output=True, text=True, check=True)
    for line in result.stdout.splitlines():
        executable = line.strip()
        name = Path(executable).name
        if (name == "Earendel" or name.startswith("earendel-")
                or "/Earendel.app/Contents/" in executable
                or str(library / "Application Support/Earendel") + "/" in executable):
            sys.exit("Close Earendel / Chiudi Earendel: " + executable)

def check_parent(path):
    for parent in path.parents:
        if parent == home:
            break
        if parent.is_symlink():
            sys.exit("Linked parent / Cartella collegata: " + str(parent))

check_processes()
paths = [
    library / "Application Support/Earendel", library / "Caches/Earendel", library / "Logs/Earendel",
    library / "Caches" / domain, library / "Preferences" / (domain + ".plist"),
    library / "Saved Application State" / (domain + ".savedState"), library / "WebKit" / domain,
    library / "HTTPStorages" / domain, library / "HTTPStorages" / (domain + ".binarycookies"),
    # A previous release installed this exact agent via install-ollama-limits.sh.
    library / "LaunchAgents" / (domain + ".ollama-limits.plist"),
]
if options.include_test_domains:
    prefs = library / "Preferences"
    check_parent(prefs / "x")
    # These are suites used by the native UI checks, including old per-process domains.
    literal = "account-name account-skip apps apps-back apps-down aspetto continua-accent data data-earlier data-new data-prefs-lost edit edit-back english greet guard language-switch language-switch-none language-switch-older launch launch-skip layout-custom layout-default layout-develop layout-focus layout-simple render-dark render-light voice-first-nil voice-first-Optional(false) voice-first-Optional(true) live narrow native novoice redo redo-layout redo-voice save skip typing voice-again wide".split()
    domains = {"earendel.onboarding.check." + name for name in literal}
    test_suite = re.compile(r"earendel-(first-run-check|setup-layout-check|setup-view-check|sidebar-check|window-chrome-check|window-limits|session-tabs|panel-check|limits|terminal-font|render)-[0-9]+|earendel\.l10n\.check\.[0-9]+")
    if prefs.is_dir():
        domains.update(p.stem for p in prefs.iterdir() if p.suffix == ".plist" and test_suite.fullmatch(p.stem))
    print("Test domains / Domini di prova:", ", ".join(sorted(domains)))
    paths.extend(prefs / (d + ".plist") for d in sorted(domains))

items = []
for path in paths:
    check_parent(path)
    if os.path.lexists(path):
        size = int(subprocess.check_output(["du", "-sk", str(path)], text=True).split(None, 1)[0])
        print(f"{size} KiB\t{path}", flush=True)
        items.append((path, size))
if options.move_to_trash and items:
    check_parent(trash / "x")
    check_processes()
    trash.mkdir(mode=0o700, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="Earendel-clean-start-", dir=trash))
    manifest = folder / "manifest.jsonl"
    print("Manifest:", manifest, flush=True)
    with manifest.open("x") as log:
        for path, size in items:
            check_processes()
            check_parent(path)
            destination = folder / path.relative_to(home)
            destination.parent.mkdir(parents=True, exist_ok=True)
            path.rename(destination)
            log.write(json.dumps({"source": str(path), "destination": str(destination), "size_kib": size}) + "\n")
            log.flush()
            os.fsync(log.fileno())
PY
