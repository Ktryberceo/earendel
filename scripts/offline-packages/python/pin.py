"""Re-pin the wheelhouse: resolve the top-level list (top-level.txt) with pip for one interpreter
tag, keeping every version already pinned in wheels-<tag>.txt, and rewrite that file with the
sha256 and licence of each wheel. Only PyPI, binary wheels for macOS arm64.

Usage: python3 -I pin.py <stage-dir> <cp312|cp315>
"""
import hashlib, os, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import manifest  # noqa: E402  (same folder tree; licence policy and metadata reader)


def main():
    stage, tag = sys.argv[1], sys.argv[2]
    ver = "3." + tag[3:]
    pins = os.path.join(HERE, f"wheels-{tag}.txt")
    top = []
    for line in open(os.path.join(HERE, "top-level.txt")):
        line = line.split("#")[0].strip()
        if not line:
            continue
        name, _, only = line.partition(";")
        if only.strip() and only.strip() != tag:
            continue
        top.append(name.strip())
    old = {}
    if os.path.exists(pins):
        for line in open(pins):
            m = re.match(r"^([A-Za-z0-9_.-]+)==(\S+)", line)
            if m:
                old[m.group(1).lower()] = m.group(2)
    dest = os.path.join(stage, tag)
    os.makedirs(dest, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as c:
        c.write("".join(f"{n}=={v}\n" for n, v in old.items()))
    subprocess.run([sys.executable, "-m", "pip", "download", "--quiet", "--only-binary=:all:",
                    "--platform", "macosx_14_0_arm64", "--python-version", ver, "--implementation", "cp",
                    "--index-url", "https://pypi.org/simple", "-c", c.name, "-d", dest, *top], check=True)
    os.unlink(c.name)
    out = ["# Pinned wheels (macOS arm64) for Earendel's offline wheelhouse; sha256 of each file.",
           "# Written by pin.py from top-level.txt. Fetch: python3 -m pip download --no-deps --only-binary=:all: --require-hashes -r <this file> ..."]
    for row in sorted(manifest.wheel_rows(dest), key=lambda r: r["name"].lower()):
        digest = hashlib.sha256(open(os.path.join(dest, row["file"]), "rb").read()).hexdigest()
        out.append(f'{row["name"]}=={row["version"]} --hash=sha256:{digest}  # {row["file"]} | {row["license"]}')
    open(pins, "w").write("\n".join(out) + "\n")
    print(f"{tag}: {len(out) - 2} wheels pinned in {pins}")


if __name__ == "__main__":
    main()
