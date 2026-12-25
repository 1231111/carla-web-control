"""Top-level management feature owns the declared business submodules."""
import json
from pathlib import Path
import unittest


class PlatformTreeTests(unittest.TestCase):
    def test_declared_components_keep_all_owned_surfaces(self):
        root = Path(__file__).resolve().parents[1]
        manifest = json.loads((root / "module.json").read_text(encoding="utf-8"))
        self.assertEqual(len(manifest["components"]), 9)
        for relative in manifest["components"]:
            with self.subTest(component=relative):
                child = root / relative
                definition = json.loads((child / "module.json").read_text(encoding="utf-8"))
                for surface in ("api", "business", "contracts", "tests", "deploy"):
                    self.assertTrue((child / definition[surface]).exists())
