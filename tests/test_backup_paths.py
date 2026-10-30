"""Where the backup scripts look for the chat's files and the version.

S4 (2026-10-29): `./scripts/backup.sh` run from the repository stopped on "missing upload": it read
`$EARENDEL_ROOT/data/open-webui`, the repository, while the running chat keeps its files in the
folder mounted into the Open WebUI container (the app's support folder). Run with the support
folder as root, it stopped instead on the missing `VERSION` file (the app's own "copy" menu too).
"""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FAKE_DOCKER = """#!/bin/bash
# Answers only the inspect calls the path helpers make; anything else fails loudly.
if [[ "$1" == inspect && "$*" == *"/app/backend/data"* && "${@: -1}" == earendel-open-webui ]]; then
  [[ -n "${FAKE_MOUNT:-}" ]] && printf '%s\\n' "$FAKE_MOUNT" && exit 0
  echo "Error: No such object: earendel-open-webui" >&2; exit 1
fi
echo "unexpected docker call: $*" >&2; exit 2
"""


class BackupPaths(unittest.TestCase):
    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp())
        bin_dir = self.scratch / "bin"
        bin_dir.mkdir()
        (bin_dir / "docker").write_text(FAKE_DOCKER)
        (bin_dir / "docker").chmod(0o755)
        self.path = f"{bin_dir}:{os.environ['PATH']}"

    def tearDown(self):
        subprocess.run(["rm", "-rf", str(self.scratch)], check=False)

    def ask(self, function, root, mount=""):
        env = {"PATH": self.path, "HOME": str(self.scratch), "EARENDEL_ROOT": str(root), "FAKE_MOUNT": mount}
        done = subprocess.run(["bash", "-c", f'source "{ROOT}/scripts/backup-common.sh" && {function}'],
                              env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def test_files_are_where_the_running_chat_mounts_them(self):
        support = self.scratch / "Application Support" / "Earendel" / "data" / "open-webui"
        support.mkdir(parents=True)
        self.assertEqual(self.ask("earendel_files_root", ROOT, str(support)), str(support))

    def test_without_a_container_the_root_keeps_its_own_files(self):
        self.assertEqual(self.ask("earendel_files_root", self.scratch), f"{self.scratch}/data/open-webui")

    def test_a_mount_that_does_not_exist_here_is_not_used(self):
        self.assertEqual(self.ask("earendel_files_root", self.scratch, "/nonexistent/open-webui"),
                         f"{self.scratch}/data/open-webui")

    def test_version_without_a_version_file(self):
        self.assertEqual(self.ask("earendel_version", self.scratch), "unknown")
        self.assertEqual(self.ask("earendel_version", ROOT), (ROOT / "VERSION").read_text().strip())

    def find_setup(self, root, **extra):
        env = {"PATH": "/usr/bin:/bin", "HOME": str(self.scratch), "EARENDEL_ROOT": str(root), **extra}
        return subprocess.run(["bash", "-c", f'source "{ROOT}/scripts/backup-common.sh" && earendel_setup'],
                              env=env, capture_output=True, text=True, timeout=30)

    def fake_setup(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n")
        path.chmod(0o755)
        return path

    def test_earendel_setup_is_found_beside_the_scripts_then_in_a_build(self):
        # 2026-10-30: the backup scripts' Python moved into earendel-setup (backup-state,
        # backup-extract, check-backup, backup-stage).
        root = self.scratch / "checkout"
        release = self.fake_setup(root / "host/target/release/earendel-setup")
        self.assertEqual(self.find_setup(root).stdout.strip(), str(release))
        beside = self.fake_setup(root / "scripts/earendel-setup")
        self.assertEqual(self.find_setup(root).stdout.strip(), str(beside))
        chosen = self.fake_setup(self.scratch / "chosen/earendel-setup")
        self.assertEqual(self.find_setup(root, EARENDEL_SETUP=str(chosen)).stdout.strip(), str(chosen))

    def test_without_earendel_setup_the_scripts_stop_with_a_message(self):
        done = self.find_setup(self.scratch / "empty", EARENDEL_APP=str(self.scratch / "no.app"))
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("earendel-setup", done.stderr)

    def test_the_backup_scripts_run_no_python(self):
        for name in ("backup.sh", "check-backup.sh", "restore.sh", "backup-common.sh"):
            text = (ROOT / "scripts" / name).read_text()
            calls = [line for line in text.splitlines()
                     if "python3" in line and not line.lstrip().startswith("#")]
            self.assertEqual(calls, [], name)
            for step in ("backup-state", "backup-extract", "check-backup", "backup-stage"):
                self.assertNotIn(f"{step}.py", text, name)

    def test_every_script_reads_files_through_the_helper(self):
        for name in ("backup.sh", "check-backup.sh", "restore.sh"):
            text = (ROOT / "scripts" / name).read_text()
            self.assertNotIn("${EARENDEL_ROOT}/data/open-webui", text, name)
            self.assertNotIn("${EARENDEL_ROOT}/VERSION", text, name)


if __name__ == "__main__":
    unittest.main()
