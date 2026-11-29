"""Check a packaged Resources tree and the release cargo dependency list against the inventory."""
import argparse
import csv
import hashlib
from email.parser import BytesParser
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / "docs/third-party/release"
# These are file signatures, independent of executable permissions or filename suffix.
MACH_O = {bytes.fromhex(value) for value in
          ("feedface", "cefaedfe", "feedfacf", "cffaedfe", "cafebabe", "bebafeca",
           "cafebabf", "bfbafeca")}


def read_table(path):
    with path.open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source, delimiter="\t"))


def file_inventory(resources):
    """Collect native code, browser assets and wheel archives without executing app code."""
    for path in resources.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        if path.suffix.lower() in {".js", ".mjs", ".wasm", ".whl", ".woff", ".woff2", ".ttf", ".otf",
                                   ".svg", ".icns", ".onnx", ".tflite", ".bin"}:
            yield path.relative_to(resources).as_posix()
        else:
            with path.open("rb") as stream:
                if stream.read(4) in MACH_O:
                    yield path.relative_to(resources).as_posix()


def missing_entries(resources, components, files):
    missing = []
    for metadata in resources.rglob("*.dist-info/METADATA"):
        if metadata.is_symlink():
            continue
        with metadata.open("rb") as stream:
            pkg = BytesParser().parse(stream, headersonly=True)
        key = ("wheel", pkg["Name"].lower(), pkg["Version"])
        if key not in components:
            missing.append(" ".join(key))
    missing.extend("file " + path for path in file_inventory(resources) if path not in files)
    return sorted(missing)


def missing_crates(components, packages):
    missing = set()
    for line in packages:
        if not line.strip():
            continue
        name, version, *rest = line.split()
        # Local workspace packages have their source path in cargo tree's {p} field.
        if any(field.startswith("(/") for field in rest):
            continue
        key = ("crate", name, version.removeprefix("v"))
        if key not in components:
            missing.add(" ".join(key))
    return sorted(missing)


def check_notice_archive(release):
    rows = read_table(release / "components.tsv")
    errors = []
    with zipfile.ZipFile(release / "notices.zip") as archive:
        contents = set(archive.namelist())
        for name in contents:
            data = archive.read(name)
            if not data or hashlib.sha256(data).hexdigest() + ".txt" != name:
                errors.append("invalid archived notice " + name)
        for row in rows:
            for name in row["notices"].split():
                if name not in contents:
                    errors.append("missing archived notice for " + row["component"] + " " + name)
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("resources", type=Path)
    parser.add_argument("--cargo-tree", type=Path, required=True)
    args = parser.parse_args()
    if not (args.resources / "open-webui/MANIFEST.tsv").is_file():
        parser.error("expected Contents/Resources from a packaged Earendel app")
    graph = args.cargo_tree.read_text().splitlines()
    if not any(line.startswith("earendel-verify v") for line in graph):
        parser.error("the supplied cargo tree is missing the shipped host package")
    rows = read_table(RELEASE / "components.tsv")
    components = {(row["kind"], row["component"], row["version"]) for row in rows}
    files = {row["path"] for row in read_table(RELEASE / "files.tsv")}
    errors = (check_notice_archive(RELEASE) + missing_entries(args.resources, components, files)
              + missing_crates(components, graph))
    # The npm input is a conservative candidate set: only a source-to-chunk map
    # could turn every lockfile entry into positive linkage evidence.
    errors.extend("unresolved notice " + " ".join((row["kind"], row["component"], row["version"]))
                  for row in rows if not row["notices"])
    for error in errors:
        print(error, file=sys.stderr)
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
