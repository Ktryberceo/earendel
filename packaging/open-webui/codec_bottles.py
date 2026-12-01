"""Install four pinned Homebrew bottles into an unsigned OpenCV staging directory."""
import argparse
import csv
import hashlib
import json
import pathlib
import subprocess
import tarfile
import tempfile


def dependencies(binary):
    rows = subprocess.check_output(["otool", "-L", binary], text=True).splitlines()[1:]
    return [row.strip().split(" (compatibility version", 1)[0] for row in rows]


def verified_bottle(record, cache):
    digest = record["archive sha256"]
    path = cache / (digest + ".tgz")
    if not path.exists():
        url = record["registry URL"]
        repository = url.removeprefix("https://ghcr.io/v2/").split("/blobs/", 1)[0]
        scope = "https://ghcr.io/token?service=ghcr.io&scope=repository:" + repository + ":pull"
        token = json.loads(subprocess.check_output(["curl", "-fsSL", "--retry", "2", scope]))["token"]
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            download = pathlib.Path(tmp) / "download"
            subprocess.run(["curl", "-fsSL", "--retry", "2", "--config", "-", url, "-o", download],
                           input=f'header = "Authorization: Bearer {token}"\n', text=True, check=True)
            with download.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                    raise ValueError(f"Incorrect downloaded bottle digest for {record['formula']}")
            download.replace(path)
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError(f"Incorrect cached bottle digest: {path}")
    return path


def stage(bottles, destination):
    manifest = pathlib.Path(__file__).with_name("codec-bottles.tsv")
    with tempfile.TemporaryDirectory(dir=destination) as tmp, manifest.open() as stream:
        pending = []
        for record in csv.DictReader(stream, delimiter="\t"):
            bottle = verified_bottle(record, bottles)
            with tarfile.open(bottle) as archive:
                for name in record["files"].split(","):
                    old = destination / name
                    original = dependencies(old)
                    members = [m for m in archive if m.isfile() and m.name.endswith("/lib/" + name)]
                    if len(members) != 1:
                        raise ValueError(f"Expected one bottle member for {name}")
                    out = pathlib.Path(tmp) / name
                    out.write_bytes(archive.extractfile(members[0]).read())
                    upstream = dependencies(out)
                    new_edges = {pathlib.Path(edge).name: edge for edge in original[1:]}
                    if {pathlib.Path(edge).name for edge in upstream[1:]} != set(new_edges):
                        raise ValueError(f"Dependencies changed in {name}")
                    args = ["install_name_tool", "-id", original[0]]
                    for edge in upstream[1:]:
                        replacement = new_edges[pathlib.Path(edge).name]
                        if replacement != edge:
                            args.extend(["-change", edge, replacement])
                    subprocess.run([*args, out], check=True)
                    if dependencies(out) != original:
                        raise ValueError(f"Relocated dependency list changed for {name}")
                    out.chmod(old.stat().st_mode & 0o777)
                    pending.append((out, old))
        for out, old in pending:
            out.replace(old)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=pathlib.Path,
                        default=pathlib.Path.home() / "Library/Caches/Earendel/codec-bottles")
    parser.add_argument("opencv_dylibs", type=pathlib.Path)
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    stage(args.cache, args.opencv_dylibs)
