
# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_dynamics_evidence.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from app import main
from app.dynamics_evidence import validate_replay_dynamics
from app.execution_preflight import content_hash


class NativeMassEvidenceTests(TestCase):
    def setUp(self):
        self.settings = {"schemaVersion": "aw-hil.native-mass/1", "blueprintId": "vehicle.nissan.patrol",
                         "massKg": 2001, "source": "Synthetic test"}
        self.config = {"model": "nissan-patrol", "nativePhysics": self.settings}
        self.resource = {"kind": "vehicle", "id": "r", "version": 1, "sha256": content_hash(self.config),
                         "value": self.config}
        common = {"resourceId": "r", "resourceVersion": 1, "resourceSha256": self.resource["sha256"],
                  "blueprintId": self.settings["blueprintId"], "beforeMassKg": 2000, "targetMassKg": 2001,
                  "driftDetected": False}
        def receipt(state, kg, start):
            return {**common, "state": state, "readbackMassKg": kg,
                    "preparationFrames": [{"frame": i, "simulationTime": i * .05, "readbackMassKg": kg}
                                          for i in (start, start + 1)]}
        self.record = {"simulationSnapshot": {"components": {"vehicle": {"value": {"physics": {"massKg": 2000}}}}},
                       "recording": {"start": {"frame": 10, "simulationTime": .5},
                                     "end": {"frame": 30, "simulationTime": 1.5},
                                     "dynamicsReceipts": {"initialize": receipt("applied", 2001, 9),
                                                          "stop": receipt("restored", 2000, 31)}}}

    def test_replay_requires_consecutive_native_evidence_outside_business_window(self):
        with patch("app.dynamics_evidence.dynamics_resource", return_value=self.resource):
            validate_replay_dynamics(self.record)
            for corrupt in (
                lambda d: d.pop("dynamicsReceipts"), lambda d: d.pop("start"),
                lambda d: d["end"].update(frame=31),
                lambda d: d["dynamicsReceipts"]["stop"].update(resourceVersion=True),
                lambda d: d["dynamicsReceipts"]["stop"].update(readbackMassKg=2001),
                lambda d: d["dynamicsReceipts"]["initialize"]["preparationFrames"][0].update(readbackMassKg=2000),
                lambda d: d["dynamicsReceipts"]["stop"]["preparationFrames"][1].update(simulationTime=1.9),
            ):
                record = deepcopy(self.record)
                corrupt(record["recording"])
                with self.assertRaises(ValueError):
                    validate_replay_dynamics(record)
        with self.assertRaises(ValueError):
            validate_replay_dynamics({"recording": self.record["recording"]})

    def test_archived_versions_must_keep_their_vehicle_and_provenance(self):
        record = {"config": self.config, "version": 2, "history": [{"version": 1, "config": deepcopy(self.config)}]}
        main._verify_stored_vehicle(record)
        self.assertFalse(record["capabilities"]["nativePhysics"]["applied"])
        record["history"][0]["config"]["nativePhysics"]["source"] = ""
        with self.assertRaises(ValueError):
            main._verify_stored_vehicle(record)
