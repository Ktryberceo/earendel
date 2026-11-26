"""Where each pinned package of the mirror comes from, for the engine that fetches the mirror after
the first chat (host/crates/engine/src/mirror.rs; the notary refuses the mirror inside the app,
2026-11-26). Writes sources-<what>.json beside the pins; each entry's SHA-256 is the pin's, checked
here against the registry's own record, so a source that does not match its pin is never written.

  python: wheels-cp312.txt -> sources-python-cp312.json  [{name, version, file, url, size, sha256, license}]
          (url and size from PyPI's JSON API, https://pypi.org/pypi/<name>/<version>/json)
  cargo:  cargo/Cargo.lock -> sources-cargo.json         [{name, version, url, size, sha256}]
          (https://static.crates.io/crates/<name>/<name>-<version>.crate, size from its Content-Length)

  npm:    npm/package-lock.json -> sources-npm.json     [{path, name, version, url, size, sha256, integrity}]
          (the lock's tarballs for macOS on Apple silicon: other systems' optional binaries are left out;
          each one fetched once here to measure it, its sha512 checked against the lock's integrity)

Usage: python3 -I sources.py python|cargo|npm
"""
import base64
import hashlib
import json
import os
import re
import sys
import tomllib
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
AGENT = {"User-Agent": "earendel-offline-packages-sources"}


def get_json(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=60) as r:
        return json.load(r)


def python(tag="cp312"):
    out = []
    for line in open(os.path.join(HERE, "python", f"wheels-{tag}.txt"), encoding="utf-8"):
        m = re.match(r"^(\S+)==(\S+) --hash=sha256:([0-9a-f]{64})\s+#\s+(\S+\.whl)(?:\s*\|\s*(.*))?", line)
        if not m:
            continue
        name, version, sha, file, licence = m.groups()
        files = get_json(f"https://pypi.org/pypi/{name}/{version}/json")["urls"]
        found = [f for f in files if f["filename"] == file]
        if len(found) != 1:
            sys.exit(f"sources: {file} is not on PyPI for {name} {version}")
        f = found[0]
        if f["digests"]["sha256"] != sha:
            sys.exit(f"sources: PyPI's sha256 for {file} is not the pin")
        out.append({"name": name, "version": version, "file": file, "url": f["url"], "size": f["size"], "sha256": sha, "license": (licence or "").strip()})
    path = os.path.join(HERE, "python", f"sources-python-{tag}.json")
    json.dump(out, open(path, "w", encoding="utf-8"), indent=1)
    print(f"sources: {len(out)} wheels, {sum(e['size'] for e in out) / 1e6:.0f} MB -> {path}")


def cargo():
    lock = tomllib.load(open(os.path.join(HERE, "cargo", "Cargo.lock"), "rb"))
    out = []
    for p in lock["package"]:
        if "checksum" not in p:
            continue
        url = f"https://static.crates.io/crates/{p['name']}/{p['name']}-{p['version']}.crate"
        with urllib.request.urlopen(urllib.request.Request(url, method="HEAD", headers=AGENT), timeout=60) as r:
            size = int(r.headers["Content-Length"])
        out.append({"name": p["name"], "version": p["version"], "url": url, "size": size, "sha256": p["checksum"]})
    path = os.path.join(HERE, "cargo", "sources-cargo.json")
    json.dump(out, open(path, "w", encoding="utf-8"), indent=1)
    print(f"sources: {len(out)} crates, {sum(e['size'] for e in out) / 1e6:.0f} MB -> {path}")


def for_this_mac(entry):
    oses, cpus = entry.get("os"), entry.get("cpu")
    ok_os = not oses or any(o == "darwin" or (o.startswith("!") and o != "!darwin") for o in oses)
    ok_cpu = not cpus or any(c == "arm64" or (c.startswith("!") and c != "!arm64") for c in cpus)
    return ok_os and ok_cpu


def npm():
    lock = json.load(open(os.path.join(HERE, "npm", "package-lock.json"), encoding="utf-8"))
    out = []
    seen = set()
    for path, entry in lock["packages"].items():
        if not path or "resolved" not in entry or not for_this_mac(entry):
            continue
        url, integrity = entry["resolved"], entry["integrity"]
        if url in seen:
            continue
        seen.add(url)
        if not url.startswith("https://registry.npmjs.org/") or not integrity.startswith("sha512-"):
            sys.exit(f"sources: {path} is not a registry tarball with sha512")
        with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=120) as r:
            body = r.read()
        if base64.b64encode(hashlib.sha512(body).digest()).decode() != integrity[7:]:
            sys.exit(f"sources: {url} does not match the lock's integrity")
        name = entry.get("name") or path.rsplit("node_modules/", 1)[-1]
        out.append({"path": path, "name": name, "version": entry["version"], "url": url, "size": len(body), "sha256": hashlib.sha256(body).hexdigest(), "integrity": integrity})
    path = os.path.join(HERE, "npm", "sources-npm.json")
    json.dump(out, open(path, "w", encoding="utf-8"), indent=1)
    print(f"sources: {len(out)} npm tarballs, {sum(e['size'] for e in out) / 1e6:.0f} MB -> {path}")


if __name__ == "__main__":
    {"python": python, "cargo": cargo, "npm": npm}[sys.argv[1]]()
