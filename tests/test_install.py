"""Use a disposable Codex home. Never install into the developer's directories."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import install


class InstallTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "临时 Codex"
        self.dest = self.home / "skills"
        self.manager = Path(temp.name) / "管理平台"
        self.manager.mkdir()
        self.sync = self.dest / install.SYNC
        self.workflow = self.home / ".review-skills/workflows/associate.md"

    def checkout(self):
        src = self.manager / "checkout"
        src.mkdir()
        for file in ("VERSION", "manifest.json"):
            shutil.copy2(install.ROOT / file, src / file)
        for folder in ("skills", "workflows"):
            shutil.copytree(install.ROOT / folder, src / folder)
        return src

    def test_full_install_and_noop(self):
        preview = install.install(self.home, check_only=True)
        self.assertEqual(set(preview["changed"]), set(install.REQUIRED))
        self.assertTrue(preview["workflowsChanged"])
        self.assertFalse(self.workflow.exists())
        self.assertFalse(self.dest.exists())
        result = install.install(self.home, manager=self.manager)
        self.assertEqual(result["changed"], preview["changed"])
        self.assertEqual(set(p.name for p in self.dest.iterdir()), set(install.REQUIRED))
        self.assertEqual(result["workflows"]["associate"], "workflows/associate.md")
        self.assertEqual(self.workflow.read_bytes(), (install.ROOT / result["workflows"]["associate"]).read_bytes())
        repeated = install.install(self.home, update=True)
        self.assertEqual(repeated["changed"], [])
        self.assertFalse(repeated["workflowsChanged"])
        self.assertEqual((self.sync / "manager.path").read_text("utf-8"), str(self.manager.resolve()))

    def test_workflow_only_update(self):
        install.install(self.home)
        self.workflow.write_bytes(b"previous")
        preview = install.install(self.home, check_only=True)
        self.assertTrue(preview["workflowsChanged"])
        self.assertEqual(preview["changed"], [])
        self.assertEqual(self.workflow.read_bytes(), b"previous")
        with self.assertRaisesRegex(ValueError, "--update"):
            install.install(self.home)
        updated = install.install(self.home, update=True)
        self.assertEqual(updated["changed"], [])
        self.assertEqual((Path(updated["backup"]) / "workflows/associate.md").read_bytes(), b"previous")
        self.assertEqual(self.workflow.read_bytes(), (install.ROOT / "workflows/associate.md").read_bytes())

    def test_preserve_manager_and_backup(self):
        self.sync.mkdir(parents=True)
        (self.sync / "manager.path").write_bytes(b"local config")
        (self.sync / "custom.md").write_bytes(b"local edits")
        with self.assertRaisesRegex(ValueError, "--update"):
            install.install(self.home)
        result = install.install(self.home, update=True)
        self.assertEqual((self.sync / "manager.path").read_bytes(), b"local config")
        backup = Path(result["backup"]) / install.SYNC
        self.assertEqual((backup / "custom.md").read_bytes(), b"local edits")
        self.assertFalse((self.sync / "custom.md").exists())

    def test_bad_package_never_replaces_a_skill(self):
        src = self.checkout()
        (src / "skills/cloudflare-page-upload/scripts/publish.py").unlink()
        with patch.object(install, "ROOT", src):
            with self.assertRaisesRegex(ValueError, "publish.py"):
                install.install(self.home, update=True)
        self.assertFalse(self.dest.exists())

    def test_bad_workflow_preserves_previous_installation(self):
        install.install(self.home)
        previous = self.workflow.read_bytes()
        marker = self.sync / "local.txt"
        marker.write_bytes(b"keep")
        src = self.checkout()
        workflow = src / "workflows/associate.md"
        with patch.object(install, "ROOT", src):
            workflow.unlink()
            with self.assertRaisesRegex(ValueError, "Missing workflows/associate.md"):
                install.install(self.home, update=True)
            workflow.write_bytes(b"  ")
            with self.assertRaisesRegex(ValueError, "Empty workflows/associate.md"):
                install.install(self.home, update=True)
        self.assertEqual(marker.read_bytes(), b"keep")
        self.assertEqual(self.workflow.read_bytes(), previous)

    def test_receipt_failure_restores_workflow_and_skills(self):
        install.install(self.home)
        marker = self.sync / "local.txt"
        marker.write_bytes(b"keep")
        self.workflow.write_bytes(b"old workflow")
        with patch.object(Path, "replace", side_effect=OSError("receipt failed")):
            with self.assertRaisesRegex(OSError, "receipt failed"):
                install.install(self.home, update=True)
        self.assertEqual(marker.read_bytes(), b"keep")
        self.assertEqual(self.workflow.read_bytes(), b"old workflow")

    def test_mid_update_error_rolls_back_all_directories(self):
        names = list(install.REQUIRED)
        for name in names:
            path = self.dest / name
            path.mkdir(parents=True)
            (path / "prior").write_text(name)
        rename = Path.rename

        def fail_on_second(path, target):
            if target == self.dest / names[1] and not path.parent.name.startswith("backup-"):
                raise OSError("simulated write failure")
            return rename(path, target)

        with patch.object(Path, "rename", fail_on_second):
            with self.assertRaisesRegex(OSError, "simulated"):
                install.install(self.home, update=True)
        for name in names:
            self.assertEqual((self.dest / name / "prior").read_text(), name)
        self.assertFalse((self.home / ".review-skills/install.lock").exists())
        saved = install.install(self.home, update=True)
        manifest = json.loads((self.home / ".review-skills/installed.json").read_text("utf-8"))
        self.assertEqual(saved, manifest)
