"""Relocated source uses explicit old state; extracted releases stay isolated."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("scene_local_paths", ROOT / "api/app/local_paths.py")
paths = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(paths)


class LocalRuntimeTests(unittest.TestCase):
    def source(self, directory):
        root = Path(directory)
        service = root / "modules/scene-editor/services/scene-editor-service"
        service.mkdir(parents=True)
        (service / ".source-checkout").write_text("aw-hil.scene-editor.source/1\n")
        (root / "PRODUCT_SPEC.md").touch()
        (root / "modules/platform/services/platform-api").mkdir(parents=True)
        (root / "modules/platform/services/platform-api/run.sh").touch()
        legacy = root / "modules/scene-editor"
        legacy.mkdir(parents=True, exist_ok=True)
        return service, legacy

    def test_known_source_compatibility_does_not_move_existing_candidate_data(self):
        with tempfile.TemporaryDirectory() as temporary:
            service, legacy = self.source(temporary)
            (legacy / ".modeling").mkdir()
            (legacy / ".modeling/draft.json").write_text("fixture")
            with patch.object(paths, "SERVICE_ROOT", service), \
                    patch.object(paths, "legacy_checkout_root", return_value=legacy):
                self.assertEqual(paths.machine_file(".modeling"), legacy / ".modeling")
                self.assertEqual((paths.machine_file(".modeling") / "draft.json").read_text(), "fixture")
                self.assertFalse((service / ".modeling").exists())

    def test_extracted_service_never_searches_a_parent_checkout(self):
        with tempfile.TemporaryDirectory() as temporary:
            service, legacy = self.source(temporary)
            (service / ".source-checkout").unlink()
            (legacy / ".local-tools.json").write_text("{}")
            self.assertIsNone(paths.legacy_checkout_root(service))
            with patch.object(paths, "SERVICE_ROOT", service), \
                    patch.object(paths, "legacy_checkout_root", return_value=None):
                self.assertEqual(paths.machine_file(".local-tools.json"), service / ".local-tools.json")

    def test_arbitrary_machine_paths_are_not_compatibility_plugins(self):
        with self.assertRaises(ValueError):
            paths.machine_file("../foreign.py")
