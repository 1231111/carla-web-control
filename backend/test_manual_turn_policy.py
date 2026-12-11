from hashlib import sha256
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from backend.infrastructure.carla import manual_turn_policy as policy


class ManualTurnPolicyTests(unittest.TestCase):
    def test_verified_map_binds_only_the_configured_junction_lanes_and_movements(self):
        # The live probe checks the real packaged OpenDRIVE revision and topology.
        xodr = "<OpenDRIVE>测试地图内容</OpenDRIVE>"
        checksum = sha256(xodr.encode("utf-8")).hexdigest()
        native_map = SimpleNamespace(name=policy.MAP_NAME, to_opendrive=Mock(return_value=xodr))
        with patch.object(policy, "MAP_SHA256", checksum):
            result = policy.load_turn_policy(native_map)
        native_map.to_opendrive.assert_called_once_with()
        self.assertIsNotNone(result)
        self.assertEqual(result.map_sha256, checksum)
        self.assertEqual(result.junction_id, 23)
        self.assertEqual(result.incoming_lanes, {(22, 0, 1): "left", (22, 0, 2): "right"})
        self.assertEqual(result.left_exits, {(6, 0, 1), (6, 0, 2)})
        self.assertEqual(result.right_exits, {(7, 0, -1), (7, 0, -2)})
        self.assertEqual(result.red_light_movements, {((22, 0, 1), "left")})
        with self.assertRaises(TypeError):
            result.incoming_lanes[(22, 0, 2)] = "left"

    def test_same_name_with_unverified_revision_is_unsupported(self):
        native_map = SimpleNamespace(name=policy.MAP_NAME, to_opendrive=Mock(return_value="<OpenDRIVE/>"))
        self.assertIsNone(policy.load_turn_policy(native_map))

    def test_other_map_names_do_not_request_open_drive(self):
        for name in ("Carla/Maps/Town10HD", "Town10HD_Opt", "Other/Town10HD_Opt"):
            with self.subTest(name=name):
                native_map = SimpleNamespace(name=name, to_opendrive=Mock())
                self.assertIsNone(policy.load_turn_policy(native_map))
                native_map.to_opendrive.assert_not_called()

    def test_native_failure_or_invalid_value_is_unsupported(self):
        for side_effect in (RuntimeError("disconnected"), OSError("unavailable"), [None], ["\ud800"]):
            with self.subTest(side_effect=side_effect):
                native_map = SimpleNamespace(name=policy.MAP_NAME, to_opendrive=Mock(side_effect=side_effect))
                self.assertIsNone(policy.load_turn_policy(native_map))
