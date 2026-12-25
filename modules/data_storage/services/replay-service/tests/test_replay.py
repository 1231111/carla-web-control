from pathlib import Path
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from main import create_app
from replay import application


class ReplayTests(unittest.TestCase):
    def test_only_read_routes_are_registered(self):
        with patch.object(application, "token_from_env", side_effect=["inbound", "upstream"]), \
                patch.object(application.Endpoint, "from_env"), \
                patch.dict(os.environ, {"AW_HIL_REPLAY_TIER": "archive"}):
            app = create_app()
        self.assertEqual({route.path for route in app.routes}, {
            "/internal/v1/capabilities",
            "/internal/v1/runs/{run_id}/raw-manifest",
            "/internal/v1/runs/{run_id}/streams/{kind}/packets/{frame}",
        })
        self.assertTrue(all(route.methods == {"GET"} for route in app.routes))

    def test_mixed_source_and_equal_credentials_are_rejected(self):
        with patch.dict(os.environ, {"AW_HIL_REPLAY_TIER": "auto"}), self.assertRaises(ValueError):
            create_app()
        with patch.dict(os.environ, {"AW_HIL_REPLAY_TIER": "ingest"}), \
                patch.object(application, "token_from_env", return_value="same"), self.assertRaises(ValueError):
            create_app()
