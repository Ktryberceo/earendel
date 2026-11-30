"""Regenerate the audited bundle tables using the licence-inventory release procedure."""
import argparse
from collections import defaultdict
import csv
from email.parser import BytesParser
import gzip
import hashlib
from pathlib import Path
import re
import shutil
import struct
import subprocess
import zipfile

import licences


FIRST_PARTY = "Earendel repository / build-mac-app.sh"


def write_table(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def wheel_owners(site, resources):
    owners = defaultdict(set)
    for info in site.glob("*.dist-info"):
        metadata = BytesParser().parsebytes((info / "METADATA").read_bytes(), headersonly=True)
        owner = f"wheel {metadata['Name'].lower()} {metadata['Version']}"
        with (info / "RECORD").open(encoding="utf-8", newline="") as stream:
            for name, *_ in csv.reader(stream):
                owners[(site / name).relative_to(resources).as_posix()].add(owner)
    return owners


def native_metadata(path):
    """Collect install version and linked libraries from the arm64 slice used by the alpha."""
    with path.open("rb") as stream:
        header = stream.read(32)
        if header[:4] not in licences.MACH_O:
            return None
        if header[:4].hex() in ("cafebabe", "cafebabf"):
            wide = header[:4].hex() == "cafebabf"
            stream.seek(8)
            for _ in range(struct.unpack_from(">I", header, 4)[0]):
                entry = stream.read(32 if wide else 20)
                if struct.unpack_from(">I", entry)[0] == 0x0100000C:
                    stream.seek(struct.unpack_from(">Q" if wide else ">I", entry, 8)[0])
                    header = stream.read(32)
                    break
        if header[:4].hex() != "cffaedfe":
            raise ValueError(f"Unsupported native payload / Formato nativo non supportato: {path}")
        count, size = struct.unpack_from("<II", header, 16)
        data = stream.read(size)
    offset, version, dependencies = 0, "", set()
    for _ in range(count):
        cmd, length = struct.unpack_from("<II", data, offset)
        if length < 8 or offset + length > len(data):
            raise ValueError(f"Invalid Mach-O / Mach-O non valido: {path}")
        if cmd & 0x7fffffff in (12, 13, 24, 31, 35):
            name, _, current, _ = struct.unpack_from("<IIII", data, offset + 8)
            if cmd == 13:
                version = f"{current >> 16}.{current >> 8 & 255}.{current & 255}"
            else:
                dylib = data[offset + name:offset + length].split(b"\0")[0].decode()
                dependencies.add(Path(dylib).name)
        offset += length
    return {"Mach-O current_version": version, "loaded libraries": ", ".join(sorted(dependencies)),
            "executable section hashes": licences.native_code_hash(path)}


def regenerate(resources, dest):
    # Preserve the separately researched source and licence declarations. New attributions
    # require human review, never an inferred licence based on a path.
    shutil.copytree(licences.RELEASE, dest)
    site = resources / "open-webui/site-packages"
    owners = wheel_owners(site, resources)
    previous = {row["path"]: row["distribution"] for row in licences.read_table(dest / "files.tsv")}
    components = [row for row in licences.read_table(dest / "components.tsv") if row["kind"] != "optional-weights"]
    catalog_owners = {" ".join((row["kind"], row["component"], row["version"])) for row in components}
    catalog_owners.add(FIRST_PARTY)
    files, native = [], []
    for name in sorted(licences.file_inventory(resources)):
        reviewed = set(previous.get(name, "").split(" | ")) - {""}
        recorded = owners[name]
        if name.startswith("open-webui/site-packages/"):
            reviewed = {owner for owner in reviewed if not owner.startswith("wheel ")}
        labels = reviewed | recorded
        if not labels and re.fullmatch(r"developer-support/bin/(web_check|screen_pattern)-[0-9a-f]+", name):
            labels.add(FIRST_PARTY)
        if not labels:
            raise ValueError(f"Review owner in files.tsv / Verificare il titolare in files.tsv: {name}")
        unknown = labels - catalog_owners
        if unknown:
            raise ValueError(f"Unregistered owner / Titolare non registrato: {name}: {', '.join(sorted(unknown))}")
        files.append({"path": name, "distribution": " | ".join(sorted(labels))})
    write_table(dest / "files.tsv", ("path", "distribution"), files)
    for row in [*files, {"path": "../MacOS/Earendel", "distribution": FIRST_PARTY}]:
        metadata = native_metadata(resources / row["path"])
        if metadata:
            native.append(row | metadata)
    write_table(dest / "macho.tsv", ("path", "distribution", "Mach-O current_version",
                                     "loaded libraries", "executable section hashes"), native)
    front = site / "open_webui/frontend"
    browser = ({"path": str(path.relative_to(front)), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
               for path in sorted(front.rglob("*")) if path.is_file()
               and path.suffix in {".js", ".mjs", ".map", ".wasm", ".whl"})
    write_table(dest / "browser-payload.tsv", ("path", "sha256"), browser)
    paths = ("\n".join(sorted(licences.bundle_paths(resources.parent))) + "\n").encode()
    with (dest / "bundle-paths.txt.gz").open("wb") as out:
        with gzip.GzipFile(filename="", fileobj=out, mode="wb", mtime=0, compresslevel=6) as compressed:
            compressed.write(paths)
    write_table(dest / "components.tsv", list(components[0]), components)
    required = {name for row in components for name in row["notices"].split()}
    notices = dest / "notices.zip"
    with zipfile.ZipFile(notices) as archive:
        if set(archive.namelist()) <= required:
            return
        retained = [(name, archive.read(name)) for name in archive.namelist() if name in required]
    with zipfile.ZipFile(notices, "w") as archive:
        for name, blob in retained:
            archive.writestr(zipfile.ZipInfo(name), blob, compress_type=zipfile.ZIP_DEFLATED)


def verify_runtime(contents):
    for name in licences.bundle_paths(contents):
        path = contents / name
        if not path.is_file() or path.is_symlink():
            continue
        with path.open("rb") as stream:
            if stream.read(4) not in licences.MACH_O:
                continue
        subprocess.run(["codesign", "--verify", "--strict", "--all-architectures", path], check=True)
        arches = subprocess.check_output(["lipo", "-archs", path], text=True).split()
        if not arches:
            raise ValueError(f"Missing architectures / Architetture mancanti: {path}")
        for arch in arches:
            report = subprocess.check_output(["codesign", "-dvv", "--arch", arch, path],
                                             stderr=subprocess.STDOUT, text=True)
            flags = re.findall(r"\bflags=0x([\da-fA-F]+)\b", report)
            if not flags or not all(int(flag, 16) & 0x10000 for flag in flags):
                raise ValueError(f"Missing hardened runtime / Hardened runtime assente: {path} ({arch})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("resources", type=Path)
    parser.add_argument("destination", type=Path, nargs="?")
    parser.add_argument("--verify-runtime", action="store_true")
    args = parser.parse_args()
    if args.verify_runtime:
        verify_runtime(args.resources.parent)
    elif args.destination:
        regenerate(args.resources, args.destination)
    else:
        parser.error("specify a new output directory / indicare una nuova cartella")
