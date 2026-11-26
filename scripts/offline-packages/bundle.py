"""Copy the offline package mirror into the app, verified against the pins kept in this folder.

Usage: python3 bundle.py <mirror> <destination>

<mirror> is the folder scripts/offline-packages.sh fills; <destination> (for the build,
Earendel.app/Contents/Resources/offline-packages) must not exist yet. Copied, and only when every
file matches its pin:
- python/cp312: each wheel of python/wheels-cp312.txt, by its sha256 (the app's Python is 3.12;
  the cp315 set serves Homebrew's Python on a developer's Mac and is not shipped);
- cargo/vendor: each crate of cargo/Cargo.lock: its .cargo-checksum.json package hash equals the
  lock's checksum and every file it lists has its sha256;
- npm/cache/_cacache: every content file hashes to the sha512 its path names, every integrity of
  npm/package-lock.json is there (but optional packages npm does not fetch on a Mac with Apple
  silicon: other systems' binaries, wasm runtimes), and the index (index-v5) comes along;
- manifest.json and MANIFEST.md.
Anything missing or different stops the copy with the file named, and exit code 1.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import sys
import tomllib

HERE = os.path.dirname(os.path.abspath(__file__))


def fail(message):
    print(f"offline-packages bundle: {message}", file=sys.stderr)
    sys.exit(1)


def digest(path, name="sha256"):
    h = hashlib.new(name)
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def wheels(mirror):
    pins = []
    for line in open(os.path.join(HERE, "python", "wheels-cp312.txt"), encoding="utf-8"):
        found = re.match(r"^(\S+)==\S+ --hash=sha256:([0-9a-f]{64})\s+#\s+(\S+\.whl)", line)
        if found:
            pins.append((found.group(3), found.group(2)))
    if not pins:
        fail("no pinned wheel in python/wheels-cp312.txt")
    for name, sha in pins:
        path = os.path.join(mirror, "python", "cp312", name)
        if not os.path.isfile(path):
            fail(f"missing wheel {path}")
        if digest(path) != sha:
            fail(f"wheel {name} does not match its pin")
    return [os.path.join("python", "cp312", name) for name, _ in pins]


def crates(mirror):
    lock = tomllib.load(open(os.path.join(HERE, "cargo", "Cargo.lock"), "rb"))
    copied = []
    for package in lock["package"]:
        if "checksum" not in package:
            continue  # the smoke projects themselves
        folder = os.path.join("cargo", "vendor", f"{package['name']}-{package['version']}")
        sums = os.path.join(mirror, folder, ".cargo-checksum.json")
        if not os.path.isfile(sums):
            fail(f"missing crate {folder}")
        listed = json.load(open(sums, encoding="utf-8"))
        if listed.get("package") != package["checksum"]:
            fail(f"crate {folder} does not match Cargo.lock")
        for relative, sha in listed["files"].items():
            path = os.path.join(mirror, folder, relative)
            if not os.path.isfile(path) or digest(path) != sha:
                fail(f"crate file {folder}/{relative} does not match its checksum")
        copied.append(folder)
    if not copied:
        fail("no crate in cargo/Cargo.lock")
    return copied


def npm(mirror):
    cache = os.path.join(mirror, "npm", "cache", "_cacache")
    content = os.path.join(cache, "content-v2", "sha512")
    present = set()
    for top, _, names in os.walk(content):
        for name in names:
            path = os.path.join(top, name)
            expected = os.path.relpath(path, content).replace(os.sep, "")
            if digest(path, "sha512") != expected:
                fail(f"npm cache file {path} does not match its hash")
            present.add(expected)
    lock = json.load(open(os.path.join(HERE, "npm", "package-lock.json"), encoding="utf-8"))
    for key, package in lock["packages"].items():
        integrity = package.get("integrity")
        if not key or not integrity:
            continue
        if not integrity.startswith("sha512-"):
            fail(f"npm {key}: integrity {integrity[:12]}… is not sha512")
        if base64.b64decode(integrity[7:]).hex() in present:
            continue
        # npm fetches no optional package built for another platform (linux, win32, darwin-x64).
        here = all(want in package.get(field, [want]) for field, want in (("os", "darwin"), ("cpu", "arm64")))
        if not package.get("optional") or (here and ("os" in package or "cpu" in package)):
            fail(f"npm {key} is not in the cache")
    if not os.path.isdir(os.path.join(cache, "index-v5")):
        fail("npm cache has no index-v5")
    return [os.path.join("npm", "cache", "_cacache", "content-v2"), os.path.join("npm", "cache", "_cacache", "index-v5")]


def main():
    if len(sys.argv) != 3:
        fail("usage: bundle.py <mirror> <destination>")
    mirror, destination = (os.path.abspath(a) for a in sys.argv[1:])
    if not os.path.isdir(os.path.join(mirror, "cargo", "vendor")):
        fail(f"no mirror at {mirror} (run scripts/offline-packages.sh)")
    if os.path.exists(destination):
        fail(f"{destination} already exists")
    items = wheels(mirror) + crates(mirror) + npm(mirror)
    for name in ("manifest.json", "MANIFEST.md"):
        if not os.path.isfile(os.path.join(mirror, name)):
            fail(f"missing {name}")
        items.append(name)
    partial = destination + ".partial"
    shutil.rmtree(partial, ignore_errors=True)
    for item in items:
        source, target = os.path.join(mirror, item), os.path.join(partial, item)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if os.path.isdir(source):
            shutil.copytree(source, target, symlinks=False)
        else:
            shutil.copy2(source, target)
    os.rename(partial, destination)
    print(f"offline-packages bundle: {len(items)} entries verified and copied to {destination}")


if __name__ == "__main__":
    main()
