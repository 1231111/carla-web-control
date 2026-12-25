"""Validation of requested native Run duration."""

from __future__ import annotations

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_realtime_monitoring.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


import unittest

from fastapi import HTTPException

from app.main import _validate_duration_sec


class TestDurationValidation(unittest.TestCase):
    def test_none_means_no_auto_completion(self):
        self.assertIsNone(_validate_duration_sec(None))

    def test_valid_values_pass_through_as_float(self):
        self.assertEqual(_validate_duration_sec(5), 5.0)
        self.assertEqual(_validate_duration_sec(1), 1.0)
        self.assertEqual(_validate_duration_sec(3600), 3600.0)

    def test_out_of_range_rejected(self):
        for bad in (0, 0.5, 3601, -10):
            with self.assertRaises(HTTPException) as ctx:
                _validate_duration_sec(bad)
            self.assertEqual(ctx.exception.status_code, 400)

    def test_non_number_rejected(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_duration_sec("soon")
        self.assertEqual(ctx.exception.status_code, 400)

# ---------------------------------------------------------------------------
# HTTP + real WS: sequence / resync / completion / scan failure
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    unittest.main()
