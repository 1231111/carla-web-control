"""The shipped secret-file configuration is consumed and fails closed."""
from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from modules.algorithm_center.infrastructure.credentials import service_token


class CredentialTests(unittest.TestCase):
    def test_secret_file_takes_precedence_over_environment_and_preserves_token(self):
        with TemporaryDirectory() as temporary:
            secret = Path(temporary) / "credential"
            secret.write_text("fixture-service-token\n", encoding="utf-8")
            with patch.dict(os.environ, {"AW_HIL_ALGORITHM_CENTER_TOKEN_FILE": str(secret),
                                         "AW_HIL_ALGORITHM_CENTER_TOKEN": "older"}):
                self.assertEqual(service_token(), "fixture-service-token")

    def test_missing_or_oversized_secret_does_not_fall_back_to_another_identity(self):
        with TemporaryDirectory() as temporary:
            secret = Path(temporary) / "credential"
            with patch.dict(os.environ, {"AW_HIL_ALGORITHM_CENTER_TOKEN_FILE": str(secret),
                                         "AW_HIL_ALGORITHM_CENTER_TOKEN": "older"}):
                self.assertEqual(service_token(), "")
                secret.write_bytes(b"x" * 16385)
                self.assertEqual(service_token(), "")

    def test_existing_environment_credential_remains_supported(self):
        with patch.dict(os.environ, {"AW_HIL_ALGORITHM_CENTER_TOKEN_FILE": "",
                                     "AW_HIL_ALGORITHM_CENTER_TOKEN": "fixture-service-token"}):
            self.assertEqual(service_token(), "fixture-service-token")
