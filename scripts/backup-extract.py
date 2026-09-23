#!/usr/bin/env python3
"""Validate a tar, then extract it. Links and paths that leave the folder are refused."""

import sys
import tarfile
import tempfile
from pathlib import Path

OUTER = {
    "manifest.json",
    "checksums.sha256",
    "postgres.dump",
    "chats.json",
    "open-webui.tar",
    "qdrant.tar",
}


def problem(member, outer):
    name = member.name
    if not name or name.startswith("/") or name.startswith("\\"):
        return "absolute"
    parts = Path(name).parts
    if ".." in parts:
        return "parent"
    if member.issym() or member.islnk() or member.ischr() or member.isblk() or member.isfifo():
        return "link"
    if not member.isdir() and not member.isfile():
        return "type"
    if outer and name not in OUTER:
        return "name"
    return None


def validate(path, outer=False):
    with tarfile.open(path) as bundle:
        for member in bundle.getmembers():
            reason = problem(member, outer)
            if reason:
                raise SystemExit(f"unsafe archive member {member.name} ({reason})")


def extract(path, dest, outer=False):
    destination = Path(dest)
    destination.mkdir(parents=True, exist_ok=True)
    validate(path, outer)
    with tarfile.open(path) as bundle:
        bundle.extractall(destination, filter="data")


def main(argv):
    if len(argv) < 2:
        raise SystemExit("usage: backup-extract.py check|extract ARCHIVE [DEST] [--outer]")
    command = argv[1]
    if command == "check" and len(argv) >= 3:
        validate(argv[2], outer="--outer" in argv)
        return
    if command == "extract" and len(argv) >= 4:
        extract(argv[2], argv[3], outer="--outer" in argv)
        return
    if command == "self-check":
        self_check()
        return
    raise SystemExit("usage: backup-extract.py check|extract ARCHIVE [DEST] [--outer]")


def self_check():
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        good = root / "good.tar"
        with tarfile.open(good, "w") as bundle:
            payload = root / "manifest.json"
            payload.write_text("{}\n")
            bundle.add(payload, arcname="manifest.json")
        extract(good, root / "out", outer=False)
        assert (root / "out" / "manifest.json").is_file()

        import io

        for name, member_name, link in (
            ("link", "jump", True),
            ("parent", "../manifest.json", False),
            ("absolute", "/tmp/manifest.json", False),
        ):
            folder = root / name
            folder.mkdir()
            archive = folder / "bad.tar"
            with tarfile.open(archive, "w") as bundle:
                if link:
                    info = tarfile.TarInfo(name=member_name)
                    info.type = tarfile.SYMTYPE
                    info.linkname = "manifest.json"
                    bundle.addfile(info)
                else:
                    payload = b"{}\n"
                    info = tarfile.TarInfo(name=member_name)
                    info.size = len(payload)
                    bundle.addfile(info, io.BytesIO(payload))
            try:
                validate(archive, outer=False)
            except SystemExit as error:
                assert "unsafe" in str(error), name
            else:
                raise SystemExit(f"{name} was accepted")

        truncated = root / "cut.tar"
        truncated.write_bytes(good.read_bytes()[:24])
        try:
            validate(truncated, outer=False)
        except (SystemExit, tarfile.TarError):
            pass
        else:
            raise SystemExit("truncated tar was accepted")

        import os
        import shutil
        import subprocess

        if shutil.which("gpg"):
            os.environ["GNUPGHOME"] = str(root / "gnupg")
            (root / "gnupg").mkdir(mode=0o700)
            secret = root / "secret"
            secret.write_text("not-the-real-key\n")
            plain = root / "plain.tar"
            with tarfile.open(plain, "w") as bundle:
                (root / "note.txt").write_text("fixture\n")
                bundle.add(root / "note.txt", arcname="note.txt")
            sealed = root / "sealed.tar.gpg"
            subprocess.run(
                [
                    "gpg",
                    "--batch",
                    "--yes",
                    "--quiet",
                    "--pinentry-mode",
                    "loopback",
                    "--passphrase-file",
                    str(secret),
                    "--symmetric",
                    "--cipher-algo",
                    "AES256",
                    "--output",
                    str(sealed),
                    str(plain),
                ],
                check=True,
            )
            wrong = subprocess.run(
                [
                    "gpg",
                    "--batch",
                    "--yes",
                    "--quiet",
                    "--pinentry-mode",
                    "loopback",
                    "--passphrase",
                    "wrong-key",
                    "--decrypt",
                    str(sealed),
                ],
                capture_output=True,
            )
            assert wrong.returncode != 0
            cut = root / "sealed-cut.gpg"
            data = sealed.read_bytes()
            cut.write_bytes(data[: max(8, len(data) // 3)])
            truncated_gpg = subprocess.run(
                [
                    "gpg",
                    "--batch",
                    "--yes",
                    "--quiet",
                    "--pinentry-mode",
                    "loopback",
                    "--passphrase-file",
                    str(secret),
                    "--decrypt",
                    str(cut),
                ],
                capture_output=True,
            )
            assert truncated_gpg.returncode != 0
    print("ok")


if __name__ == "__main__":
    main(sys.argv)
