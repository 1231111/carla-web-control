"""Offline release gates independent of implementation file enumeration."""
import argparse
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


class ToolDeliveryTests(unittest.TestCase):
    def test_all_deployment_entrypoints_explicitly_override_worker_environment(self):
        import shlex
        import uvicorn
        bat = (ROOT / "deploy/start_scene_editor.bat").read_text()
        shell = (ROOT / "deploy/start_scene_editor.sh").read_text()
        docker = (ROOT / "deploy/Dockerfile").read_text()
        self.assertIn("--workers 1", bat)
        self.assertIn("--workers 1", shell)
        command = json.loads(next(line[4:] for line in docker.splitlines() if line.startswith("CMD ")))
        self.assertEqual(command[command.index("--workers") + 1], "1")
        with patch.dict(os.environ, {"WEB_CONCURRENCY": "3"}):
            self.assertEqual(uvicorn.Config("app.site:app", workers=int(command[command.index("--workers") + 1])).workers, 1)

    def test_offline_validator_installer_checks_archive_before_extracting(self):
        file = ROOT / "tools/esmini/install.py"
        spec = importlib.util.spec_from_file_location("esmini_install", file)
        installer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(installer)
        with tempfile.TemporaryDirectory() as work:
            work = Path(work).resolve()
            archive = work / "wrong.zip"
            archive.write_bytes(b"not the locked distribution")
            target = work / "outside-version"
            with self.assertRaisesRegex(ValueError, "摘要不符"):
                installer.install(target, archive)
            self.assertFalse(target.exists())
            self.assertEqual([p.name for p in work.iterdir()], ["wrong.zip"])

    def test_fixed_resources_and_original_license_are_present_in_both_release_types(self):
        spec = importlib.util.spec_from_file_location("editor_delivery", ROOT / "tools/editor.py")
        editor = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(editor)
        required = {"tools/esmini/install.py", "tools/esmini/upstream-lock.json", "tools/esmini/LICENSE.md",
                    "tools/content_pack/pipeline.py", "tools/content_pack/executor.py", "tools/content_pack/cli.py",
                    "tools/content_pack/prepare_blender.py", "tools/content_pack/ue_adapter.py", "tools/content_pack/log_driver.py", "tools/content_pack/upstream-lock.json",
                    "tools/carla_import_verify.py",
                    "contracts/xosc-1.0.xsd", "contracts/xosc-1.0.lock.json",
                    "api/app/tool_process.py", "api/app/tool_lock.py", "api/app/tool_jobs.py", "api/app/tool_job_routes.py"}
        for kind in ("source", "runtime"):
            files = dict(editor.files(kind))
            self.assertTrue(required <= files.keys(), required - files.keys())
            lock = json.loads(files["tools/esmini/upstream-lock.json"])
            self.assertEqual(sha256(files["tools/esmini/LICENSE.md"]).hexdigest(), lock["license"]["sha256"])
            schema = json.loads(files["contracts/xosc-1.0.lock.json"])
            self.assertEqual(sha256(files["contracts/xosc-1.0.xsd"]).hexdigest(), schema["sha256"])
            self.assertFalse(any(name.lower().endswith((".exe", ".dll", ".lib")) for name in files))


if __name__ == "__main__":
    unittest.main()
