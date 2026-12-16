import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from infrastructure.carla.ego_preference import preferred_blueprint, preserve_checkpoint, remember_blueprint


class EgoPreferenceTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def checkpoint(self, blueprint):
        (self.root / "session-resume.json").write_text(json.dumps({
            "version": 1, "mode": "ego", "ego": {"id": 17, "type_id": blueprint},
        }), encoding="utf-8")

    def test_empty_state_never_guesses_a_vehicle(self):
        self.assertIsNone(preferred_blueprint(self.root))
        self.assertFalse((self.root / "last-ego.json").exists())

    def test_checkpoint_preserves_model3_without_actor_id(self):
        self.checkpoint("vehicle.tesla.model3")
        self.assertEqual(preserve_checkpoint(self.root), "vehicle.tesla.model3")
        self.assertEqual(preferred_blueprint(self.root), "vehicle.tesla.model3")

    def test_checkpoint_preserves_patrol(self):
        self.checkpoint("vehicle.nissan.patrol")
        self.assertEqual(preferred_blueprint(self.root), "vehicle.nissan.patrol")
        self.assertFalse((self.root / "last-ego.json").exists())
        self.assertEqual(preserve_checkpoint(self.root), "vehicle.nissan.patrol")
        self.assertEqual(json.loads((self.root / "last-ego.json").read_text()),
                         {"version": 1, "blueprint": "vehicle.nissan.patrol"})

    def test_spectator_checkpoint_does_not_replace_existing_preference(self):
        remember_blueprint(self.root, "vehicle.nissan.patrol")
        (self.root / "session-resume.json").write_text(json.dumps({
            "version": 1, "mode": "spectator", "ego": None,
        }), encoding="utf-8")
        self.assertIsNone(preserve_checkpoint(self.root))
        self.assertEqual(preferred_blueprint(self.root), "vehicle.nissan.patrol")

    def test_preference_wins_over_old_checkpoint(self):
        remember_blueprint(self.root, "vehicle.nissan.patrol")
        self.checkpoint("vehicle.tesla.model3")
        self.assertEqual(preferred_blueprint(self.root), "vehicle.nissan.patrol")

    def test_invalid_preference_is_rejected(self):
        (self.root / "last-ego.json").write_text('{"version":1,"blueprint":"vehicle.unknown"}', encoding="utf-8")
        with self.assertRaises(ValueError):
            preferred_blueprint(self.root)

    def test_invalid_checkpoint_ego_is_rejected(self):
        self.checkpoint("vehicle.unknown")
        with self.assertRaises(ValueError):
            preserve_checkpoint(self.root)

    def test_corrupt_preference_is_rejected(self):
        (self.root / "last-ego.json").write_text("not-json", encoding="utf-8")
        with self.assertRaises(ValueError):
            preferred_blueprint(self.root)

    def test_remember_rejects_unknown_blueprint(self):
        with self.assertRaises(ValueError):
            remember_blueprint(self.root, "vehicle.unknown")

    def test_remember_is_idempotent(self):
        remember_blueprint(self.root, "vehicle.tesla.model3")
        before = (self.root / "last-ego.json").stat().st_mtime_ns
        remember_blueprint(self.root, "vehicle.tesla.model3")
        self.assertEqual((self.root / "last-ego.json").stat().st_mtime_ns, before)

    def test_spectator_only_history_does_not_create_a_preference(self):
        (self.root / "session-resume.json").write_text(
            '{"version":1,"mode":"spectator","ego":null}', encoding="utf-8")
        self.assertIsNone(preferred_blueprint(self.root))
        self.assertFalse((self.root / "last-ego.json").exists())

    def test_legacy_checkpoint_without_mode_is_accepted(self):
        (self.root / "session-resume.json").write_text(
            '{"version":1,"ego":{"id":8,"type_id":"vehicle.nissan.patrol"}}', encoding="utf-8")
        self.assertEqual(preferred_blueprint(self.root), "vehicle.nissan.patrol")

    def test_invalid_checkpoint_is_never_treated_as_no_history(self):
        ego = {"id": 12, "type_id": "vehicle.tesla.model3"}
        for data in ({"version": 1}, {"version": True, "ego": ego}, {"version": 2, "ego": ego},
                     {"version": 1, "mode": "spectator", "ego": ego},
                     {"version": 1, "ego": {**ego, "id": False}},
                     {"version": 1, "ego": {**ego, "id": -1}}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                (self.root / "session-resume.json").write_text(json.dumps(data), encoding="utf-8")
                preferred_blueprint(self.root)
        self.assertFalse((self.root / "last-ego.json").exists())

    def test_oversized_and_noncanonical_versions_are_rejected(self):
        for data in (' ' * 65537, '{"version":true,"blueprint":"vehicle.tesla.model3"}'):
            (self.root / "last-ego.json").write_text(data, encoding="utf-8")
            with self.assertRaises(ValueError):
                preferred_blueprint(self.root)

    def test_atomic_write_failure_preserves_old_record_and_cleans_draft(self):
        remember_blueprint(self.root, "vehicle.tesla.model3")
        for failure in ("fsync", "replace"):
            with self.subTest(failure=failure), patch(
                    "infrastructure.carla.ego_preference.os." + failure, side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    remember_blueprint(self.root, "vehicle.nissan.patrol")
                self.assertEqual(preferred_blueprint(self.root), "vehicle.tesla.model3")
                self.assertEqual(list(self.root.glob("*.tmp")), [])
