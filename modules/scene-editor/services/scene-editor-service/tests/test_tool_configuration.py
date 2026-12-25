"""The CLI writer and runtime reader select the same explicit machine state."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ConfigurePathTests(unittest.TestCase):
    def source(self, directory):
        root = Path(directory)
        service = root / "modules/scene-editor/services/scene-editor-service"
        legacy = root / "modules/scene-editor"
        (service / "tools").mkdir(parents=True)
        (service / "api/app").mkdir(parents=True)
        legacy.mkdir(parents=True, exist_ok=True)
        (service / ".source-checkout").write_text("aw-hil.scene-editor.source/1\n")
        (root / "PRODUCT_SPEC.md").touch()
        (root / "modules/platform/services/platform-api").mkdir(parents=True)
        (root / "modules/platform/services/platform-api/run.sh").touch()
        (legacy / ".local-tools.json").write_text("{}")
        for name in ("local_paths.py", "tool_configuration.py"):
            shutil.copyfile(ROOT / "api/app" / name, service / "api/app" / name)
        (service / "api/app/__init__.py").touch()
        shutil.copyfile(ROOT / "tools/configure.py", service / "tools/configure.py")
        executable = root / "fixture-esmini.exe"
        executable.write_bytes(b"explicit test path, not a real tool")
        env = {key: value for key, value in os.environ.items()
               if not key.startswith(("SCENE_EDITOR_", "ESMINI_", "PYTHON"))}
        return service, legacy, executable, env

    def test_default_output_is_read_back_from_the_preserved_machine_location(self):
        with tempfile.TemporaryDirectory() as temporary:
            service, legacy, executable, env = self.source(temporary)
            result = subprocess.run([sys.executable, "-IB", str(service / "tools/configure.py"),
                                     "--esmini", str(executable)], env=env, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            value = json.loads((legacy / ".local-tools.json").read_text(encoding="utf-8"))
            self.assertEqual(value["ESMINI_BIN"], str(executable))
            self.assertFalse((service / ".local-tools.json").exists())
            code = ("import os,sys; sys.path.insert(0,sys.argv[1]); "
                    "from app.tool_configuration import configure_tools; configure_tools(); "
                    "assert os.environ['ESMINI_BIN']==sys.argv[2]")
            read = subprocess.run([sys.executable, "-IB", "-c", code, str(service / "api"), str(executable)],
                                  env=env, capture_output=True, timeout=30)
            self.assertEqual(read.returncode, 0, read.stderr)

    def test_explicit_output_does_not_modify_the_preserved_machine_configuration(self):
        with tempfile.TemporaryDirectory() as temporary:
            service, legacy, executable, env = self.source(temporary)
            output = Path(temporary) / "explicit-tools.json"
            result = subprocess.run([sys.executable, "-IB", str(service / "tools/configure.py"),
                                     "--esmini", str(executable), "--output", str(output)],
                                    env=env, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["ESMINI_BIN"], str(executable))
            self.assertEqual((legacy / ".local-tools.json").read_text(), "{}")

