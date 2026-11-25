"""Writes <offline-packages>/manifest.json and MANIFEST.md from what is actually on disk.

manifest.json: every crate, wheel and npm package with version and licence, and whether the licence
passes the policy (permissive, AGPL-3.0 compatible). MANIFEST.md: the short text a job's model reads.
Exit 1 if a package has a licence outside the policy, so a new pin cannot slip one in unseen.

Usage: python3 -I manifest.py <scripts/offline-packages> <offline-packages dir>
"""

import email
import json
import os
import re
import sys
import tomllib
import zipfile

# Permissive licences. Copyleft ones (LGPL, MPL) are listed in REVIEWED with the reason they are kept.
ALLOWED = {
    "MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "Zlib", "ISC", "Unicode-3.0", "BSL-1.0",
    "CC0-1.0", "Unlicense", "MIT-0", "0BSD", "NCSA", "CDLA-Permissive-2.0", "OFL-1.1",
    "Ubuntu-font-1.0", "MIT-CMU", "PSF-2.0", "Python-2.0", "BlueOak-1.0.0",
}
CLASSIFIER = {
    "MIT License": "MIT", "BSD License": "BSD-3-Clause", "Apache Software License": "Apache-2.0",
    "Python Software Foundation License": "PSF-2.0", "ISC License (ISCL)": "ISC",
}
REVIEWED = {
    "pygame": "LGPL-2.1: used as an unmodified, dynamically loaded library; compatible with AGPL-3.0",
    "pygame-ce": "LGPL-2.1: used as an unmodified, dynamically loaded library; compatible with AGPL-3.0",
    "caniuse-lite": "CC-BY-4.0: browser data used by the build tools; attribution only, compatible with AGPL-3.0",
    "lightningcss": "MPL-2.0: file-level copyleft, unmodified CSS tool inside vite; compatible with AGPL-3.0",
    "certifi": "MPL-2.0: file-level copyleft, unmodified CA bundle used by requests; compatible with AGPL-3.0",
}


def licence_ok(expr):
    if not expr:
        return False
    expr = expr.replace("/", " OR ").replace("(", " ").replace(")", " ")
    expr = re.sub(r"\s+WITH\s+\S+", "", expr)
    for conj in re.split(r"\s+AND\s+", expr.strip()):
        options = [o.strip() for o in re.split(r"\s+OR\s+", conj) if o.strip()]
        if not any(CLASSIFIER.get(o, o) in ALLOWED for o in options):
            return False
    return True


def crates(op):
    out = []
    vendor = os.path.join(op, "cargo", "vendor")
    for d in sorted(os.listdir(vendor)) if os.path.isdir(vendor) else []:
        with open(os.path.join(vendor, d, "Cargo.toml"), "rb") as f:
            pkg = tomllib.load(f)["package"]
        lic = pkg.get("license") or ""
        out.append({"name": pkg["name"], "version": pkg["version"], "license": lic, "ok": licence_ok(lic)})
    return out


def wheels(op, tag):
    return wheel_rows(os.path.join(op, "python", tag))


def wheel_rows(folder):
    out = []
    for f in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if not f.endswith(".whl"):
            continue
        with zipfile.ZipFile(os.path.join(folder, f)) as z:
            meta = [n for n in z.namelist() if n.endswith(".dist-info/METADATA")][0]
            m = email.message_from_bytes(z.read(meta))
        lic = m.get("License-Expression") or " OR ".join(
            CLASSIFIER.get(c.split(" :: ")[-1], c.split(" :: ")[-1])
            for c in (m.get_all("Classifier") or []) if c.startswith("License ::")) or (m.get("License") or "").strip()
        name = m["Name"].lower()
        ok = licence_ok(lic) or name in REVIEWED
        out.append({"name": m["Name"], "version": m["Version"], "file": f, "license": lic, "ok": ok,
                    **({"note": REVIEWED[name]} if name in REVIEWED else {})})
    return out


def npm(here):
    with open(os.path.join(here, "npm", "package-lock.json")) as f:
        lock = json.load(f)
    out = []
    for path, p in sorted(lock.get("packages", {}).items()):
        if not path:
            continue
        name = path.split("node_modules/")[-1]
        lic = p.get("license") or ""
        ok = licence_ok(lic) or name in REVIEWED
        out.append({"name": name, "version": p.get("version", ""), "license": lic, "ok": ok,
                    **({"note": REVIEWED[name]} if name in REVIEWED else {}),
                    **({"optional_platform": True} if p.get("os") or p.get("cpu") else {})})
    return out


def smoke_lines(here):
    """The [dependencies] lines of every smoke project: verified to build offline."""
    lines = {}
    base = os.path.join(here, "cargo", "smoke")
    for d in sorted(os.listdir(base)):
        with open(os.path.join(base, d, "Cargo.toml"), "rb") as f:
            deps = tomllib.load(f)["dependencies"]
        for name, spec in deps.items():
            if isinstance(spec, str):
                line = f'{name} = "{spec}"'
            else:
                parts = [f'version = "{spec["version"]}"']
                if spec.get("default-features") is False:
                    parts.append("default-features = false")
                if spec.get("features"):
                    parts.append("features = [" + ", ".join(f'"{x}"' for x in spec["features"]) + "]")
                line = f'{name} = {{ {", ".join(parts)} }}'
            if line not in lines.values():
                lines[name if name not in lines else f"{name} ({d})"] = line
    return lines


def main():
    here, op = sys.argv[1], sys.argv[2]
    data = {"crates": crates(op), "python": {t: wheels(op, t) for t in ("cp312", "cp315")}, "npm": npm(here)}
    bad = [p for p in data["crates"] + data["npm"] + data["python"]["cp312"] + data["python"]["cp315"]
           if not p["ok"] and not p.get("optional_platform")]
    with open(os.path.join(op, "manifest.json"), "w") as f:
        json.dump(data, f, indent=1)
    lines = smoke_lines(here)
    py312 = ", ".join(f'{w["name"]}=={w["version"]}' for w in data["python"]["cp312"])
    py315 = ", ".join(f'{w["name"]}=={w["version"]}' for w in data["python"]["cp315"])
    top_npm = json.load(open(os.path.join(here, "npm", "package.json")))
    npm_top = {**top_npm.get("dependencies", {}), **top_npm.get("devDependencies", {})}
    md = [
        "# Librerie disponibili offline",
        "",
        f"Folder: {op}. Written by scripts/offline-packages.sh; full list with licences in manifest.json.",
        "Nothing else can be downloaded: a crate, wheel or npm package not listed here fails to install.",
        "",
        "## Rust (cargo build --offline)",
        "Write these lines in Cargo.toml [dependencies] exactly; each one is built and run offline.",
        "",
        "```toml",
        *[lines[k] for k in sorted(lines)],
        "```",
        "",
        f"{len(data['crates'])} crates in total (dependencies included). Source of any crate, to look up its API: "
        f"{op}/cargo/vendor/<name>-<version>/ (src/, examples/ when shipped, README.md).",
        "2D games: macroquad is the quickest (small, stable API, builds in about ten seconds);",
        "bevy 0.20 is a full engine (first build: about 2 min with the 2d-features line, 6 min with all; its API differs from older",
        "tutorials: events are Messages, `MessageWriter<AppExit>`). rand 0.10: `use rand::RngExt;` for",
        "`random_range`; rand 0.8 (`gen_range`, `thread_rng`) is also there.",
        "reqwest works only against localhost here: there is no internet.",
        "",
        "## Python (pip from the wheelhouse, into build/venv)",
        "In a job: `install_package` (name), or `python3 -m venv build/venv && pip install <names>`: pip reads only",
        "the wheelhouse (PIP_NO_INDEX, PIP_FIND_LINKS are set). build/venv/bin comes first on run_command's PATH,",
        "and run_check python_test uses it. requirements.txt: one name per line, no versions needed.",
        f"Python 3.12 (the app's own Python), {op}/python/cp312: {py312}.",
        f"Python 3.15 (Homebrew), {op}/python/cp315: {py315}.",
        "pygame has no 3.15 build: on 3.15 use pygame-ce (`pip install pygame-ce`, then `import pygame`).",
        "",
        "## Node (npm install --offline, into build/node_modules)",
        "In a job: `install_package` (name, ecosystem npm), or `npm install --prefix build <names>`: the project",
        "folder is read-only, packages go to build/node_modules. `require('express')` works from the project",
        "(NODE_PATH); ES `import` does not search build/, so use require (or createRequire in an .mjs file).",
        "Programs of the packages (tsc, vitest, jest) are on run_command's PATH.",
        "Packages: " + ", ".join(f"{k} {v}" for k, v in npm_top.items()) + ".",
        "SQLite: use the built-in `node:sqlite` (better-sqlite3 needs a native download, not available offline).",
        "Install scripts do not run (npm asks for approval; nobody approves them in a job).",
    ]
    with open(os.path.join(op, "MANIFEST.md"), "w") as f:
        f.write("\n".join(md) + "\n")
    n = len(data["crates"]), len(data["python"]["cp312"]), len(data["python"]["cp315"]), len(data["npm"])
    print(f"manifest: {n[0]} crates, {n[1]}+{n[2]} wheels, {n[3]} npm packages; licence problems: {len(bad)}")
    for p in bad:
        print(f"  licence not in policy: {p['name']} {p['version']}: {p['license']!r}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
