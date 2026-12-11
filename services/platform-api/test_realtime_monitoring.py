"""Validation of requested native Run duration."""

from __future__ import annotations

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
