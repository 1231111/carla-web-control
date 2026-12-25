"""The platform process owns its local data catalog and replay code."""
import json
from pathlib import Path
import unittest


class StorageTreeTests(unittest.TestCase):
    def test_storage_contract_and_platform_runtime_remain_owned(self):
        root = Path(__file__).resolve().parents[1]
        spec = json.loads((root / "module.json").read_text(encoding="utf-8"))
        self.assertEqual(set(spec["components"]), {"modules/data_center", "modules/replay"})
        self.assertEqual(spec["runtimeHost"], "platform-api")
        for name in spec["components"]:
            child = root / name
            definition = json.loads((child / "module.json").read_text(encoding="utf-8"))
            for surface in ("api", "business", "contracts", "tests", "deploy"):
                self.assertTrue((child / definition[surface]).exists())
