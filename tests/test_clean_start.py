import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/dev/clean-start.sh"
DOMAIN = "com.formray.earendel"


class CleanStart(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.lib = self.home / "Library"
        self.ps = self.home / "ps"
        self.set_processes("")
        self.targets = [
            "Application Support/Earendel", "Caches/Earendel", "Logs/Earendel", f"Caches/{DOMAIN}",
            f"Preferences/{DOMAIN}.plist", f"Saved Application State/{DOMAIN}.savedState",
            f"WebKit/{DOMAIN}", f"HTTPStorages/{DOMAIN}", f"HTTPStorages/{DOMAIN}.binarycookies",
            f"LaunchAgents/{DOMAIN}.ollama-limits.plist",
        ]
        self.test_domain = "Preferences/earendel.onboarding.check.launch.plist"
        self.others = [f"Preferences/{DOMAIN}-unrelated.plist", "Application Support/Earendel-2",
                       "Preferences/com.Formray.Show.plist", "Application Support/Docker", self.test_domain]
        for name in self.targets + self.others:
            target = self.lib / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.suffix:
                target.write_text(name)
            else:
                target.mkdir()
                (target / "contents").write_text(name)

    def set_processes(self, output, status=0):
        self.ps.write_text(f"#!/bin/sh\necho '{output}'\nexit {status}\n")
        self.ps.chmod(0o755)

    def invoke(self, *args):
        return subprocess.run(["bash", SCRIPT, *args], env=dict(os.environ, HOME=str(self.home),
                              PATH=str(self.home) + ":" + os.environ["PATH"]), capture_output=True, text=True)

    def test_preview_and_manifest(self):
        preview = self.invoke()
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertFalse((self.home / ".Trash").exists())
        moved = self.invoke("--move-to-trash")
        self.assertEqual(moved.returncode, 0, moved.stderr)
        manifest, = (self.home / ".Trash").glob("*/manifest.jsonl")
        rows = [json.loads(line) for line in manifest.read_text().splitlines()]
        self.assertEqual({r["source"] for r in rows}, {str(self.lib / p) for p in self.targets})
        for row in rows:
            self.assertIn(row["source"], preview.stdout)
            self.assertIn(str(row["size_kib"]), preview.stdout)
            self.assertTrue(Path(row["destination"]).exists())
            self.assertFalse(Path(row["source"]).exists())
        for name in self.others:
            self.assertTrue((self.lib / name).exists())

    def test_explicit_test_domain(self):
        result = self.invoke("--include-test-domains", "--move-to-trash")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("earendel.onboarding.check.launch", result.stdout)
        self.assertFalse((self.lib / self.test_domain).exists())
        self.assertTrue((self.lib / self.others[0]).exists())

    def test_process_refusals(self):
        for process in ("Earendel", "/somewhere/earendel-host", "/Some App/Earendel.app/Contents/Resources/python/bin/python3"):
            self.set_processes(process)
            for args in ([], ["--move-to-trash"]):
                result = self.invoke(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(process, result.stderr)
        self.set_processes("", 1)
        self.assertNotEqual(self.invoke("--move-to-trash").returncode, 0)
        self.assertFalse((self.home / ".Trash").exists())

    def test_invalid_home(self):
        for home in ("/", "relative/path"):
            failed = subprocess.run(["bash", SCRIPT, "--move-to-trash"], capture_output=True,
                                    text=True, env=dict(os.environ, HOME=home))
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("Invalid HOME", failed.stderr)

    def test_link_at_listed_path_moves_only_the_link(self):
        target = self.lib / self.targets[4]
        target.unlink()
        other = self.lib / self.others[0]
        target.symlink_to(other)
        self.assertEqual(self.invoke("--move-to-trash").returncode, 0)
        self.assertTrue(other.is_file())
        link, = (self.home / ".Trash").glob("*/Library/" + self.targets[4])
        self.assertTrue(link.is_symlink())

    def test_invalid_argument(self):
        for flag in ("--all", "--move", "--include-test"):
            self.assertNotEqual(self.invoke(flag).returncode, 0)
        self.assertFalse((self.home / ".Trash").exists())

    def test_symlink_parents(self):
        for name in (".Trash", "Library/Caches"):
            path = self.home / name
            if path.exists():
                path.rename(path.with_name("original"))
            path.symlink_to(self.home)
            self.assertNotEqual(self.invoke("--move-to-trash").returncode, 0)
            self.assertTrue((self.lib / self.targets[0]).exists())
            path.unlink()
