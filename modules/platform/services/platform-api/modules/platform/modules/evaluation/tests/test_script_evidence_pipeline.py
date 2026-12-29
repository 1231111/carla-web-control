"""Stage-1 negative reproductions and real archive-envelope regressions.

All native receipts here are explicit protocol fixtures, never CARLA evidence.
"""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

SERVICE = next(parent for parent in Path(__file__).resolve().parents if (parent / "app/main.py").is_file())
sys.path.insert(0, str(SERVICE))

from app.authoring_execution import validate_frame
from app.evaluation_execution import _script_run_evidence
from app.script_evaluation import evaluate_scene_script
from app import carla_run_archive
from app import simulation_snapshot
from app.authoring_execution import plan_hash, record_evidence
from app.authoring_execution import _validate_signal_custody
from app.authoring_execution import freeze_authoring_plan
from app.gateway_execution import GatewayExecutionAdapter
from app.carla_run_archive import CarlaRunArchive
from app.replay_store import JsonFileReplayStore
from modules.platform.modules.tasks.tests.test_authoring_execution import AuthoringFixture, ROAD
from modules.platform.modules.tasks.tests.test_authoring_lifecycle import Protocol
from tempfile import TemporaryDirectory
from unittest.mock import patch


def envelope(frame=11, seconds=.55, run="run-1"):
    return {"schemaVersion": "aw-hil.scene-script-frame/2", "runId": run,
            "frameId": frame, "simTimeSec": seconds, "inputFrameId": frame - 1,
            "step": {"schemaVersion": "aw-hil.scene-script-step/1", "frame": frame - 1,
                     "simulationTimeS": seconds - .05, "commands": [], "eventReceipts": []},
            "eventReceipts": [{"runId": run, "eventId": "timer", "actorId": "ego",
                               "state": "completed", "frame": frame, "simulationTimeS": seconds,
                               "kind": "scene-script-receipt"}],
            "nativeReadback": [],
            "coverage": {"collision": {"status": "unavailable", "runId": run, "frameId": frame,
                "simTimeSec": seconds, "observer": "carla-collision-sensor", "sensorId": None,
                "actorId": "ego", "nativeActorId": 27, "source": "world-1", "continuous": False,
                "droppedCount": 0, "reason": "native-collision-frame-watermark-unavailable"},
                "trafficLights": [], "redLights": []}}


def actor_row():
    return {"actorId": "ego", "nativeActorId": 27, "blueprintId": "vehicle.fixture", "assetId": "car",
            "assetVersion": 1, "sourceSha256": "b" * 64, "assetSha256": "a" * 64,
            "x": 0., "y": 0., "z": 0., "yawDeg": 0., "vx": 0., "vy": 0., "vz": 0., "speedMps": 0.}


def prepared_actor():
    return {"instanceId": "ego", "nativeActorId": 27, "blueprintId": "vehicle.fixture", "assetId": "car",
            "assetVersion": 1, "assetSourceSha256": "b" * 64}


def count_script():
    return {"schemaVersion": "aw-hil.scene-script/1", "evaluations": [
        {"id": "collision", "metric": "collision-count", "actorId": "ego",
         "comparison": "at-most", "threshold": 0, "required": True},
        {"id": "red", "metric": "red-light-violations", "actorId": "ego",
         "comparison": "at-most", "threshold": 0, "required": True}]}


class ScriptEvidencePipelineTests(unittest.TestCase):
    def test_native_binding_freeze_rejects_other_road_before_asset_access(self):
        with TemporaryDirectory() as private:
            fixture = AuthoringFixture(private)
            light = deepcopy(fixture.document["actors"][0])
            light.update(id="light", role="static", kind="traffic-light", speedMps=0.,
                assetId="test-light", blueprintId="traffic.traffic_light",
                nativeBinding={"schemaVersion": "aw-hil.native-actor-binding/1", "nativeActorId": 44,
                    "worldId": "2", "nativeMapName": "map", "opendriveSha256": "f" * 64})
            light.pop("dynamicsProfile")
            fixture.document["actors"].append(light)
            fixture.freeze_scene()
            with self.assertRaisesRegex(ValueError, "authoring_native_binding"):
                freeze_authoring_plan(fixture.scene, fixture.registry, fixture.sources, fixture.resources)

    def test_versioned_script_frame_is_admitted_by_formal_archive_validator(self):
        plan = {"schemaVersion": "aw-hil.authoring-plan/2", "document": {
            "road": {}, "actors": [{"id": "ego", "kind": "vehicle", "behaviors": []}], "script": {"events": [{"id": "timer", "actorId": "ego"}],
                "stopLines": [], "evaluations": []}}, "assets": [{"assetId": "car", "version": 1, "assetSha256": "a" * 64}]}
        value = {"frame": 11, "simulationTime": .55, "step": 1, "actors": [actor_row()],
                 "triggeredActions": [], "productionAccepted": False, "sceneScript": envelope()}
        prepared = {"actors": [prepared_actor()], "frame": 10, "simulationTime": .5,
                    "runtimeIdentity": {"source": {"worldId": "world-1"}}}
        self.assertEqual(value, validate_frame(plan, prepared, value, frame=11, seconds=.55, step=1))

    def test_runtime_nested_intents_are_preserved_but_not_invented_as_applied_events(self):
        current = envelope()
        current["step"]["eventReceipts"] = [{"eventId": "intent-only", "actorId": "ego",
            "state": "triggered", "frame": 10, "simulationTimeS": 0.0}]
        replay = {"runId": "run-1", "frames": [{"frameId": 11, "simTime": .55,
            "authoringFrame": {"sceneScript": current}}], "events": []}
        projected = _script_run_evidence("run-1", replay)
        self.assertEqual(["timer"], [event["sourceEventId"] for event in projected["events"]])
        self.assertEqual(11, projected["events"][0]["frame"])
        self.assertEqual(.55, projected["events"][0]["simulationTime"])

    def test_unrelated_event_does_not_prove_zero_collision_or_red_light_violation(self):
        replay = {"runId": "run-1", "frames": [
            {"frameId": 11, "simTime": .55, "authoringFrame": {"sceneScript": envelope()}},
            {"frameId": 12, "simTime": .6, "authoringFrame": {"sceneScript": envelope(12, .6)}}],
            "events": []}
        result = evaluate_scene_script(count_script(), _script_run_evidence("run-1", replay))
        self.assertNotEqual("passed", result["verdict"])
        for metric in result["metrics"]:
            self.assertIsNone(metric["actual"])
            self.assertEqual("unavailable", metric["status"])

    def test_legacy_nested_runtime_receipt_is_traceable_as_unverified_intent(self):
        legacy = {"step": {"schemaVersion": "aw-hil.scene-script-step/1", "frame": 10,
            "simulationTimeS": 0.0, "commands": [], "eventReceipts": [{"eventId": "legacy-trigger",
                "actorId": "ego", "state": "triggered", "frame": 10, "simulationTimeS": 0.0}]},
            "nativeReadback": []}
        replay = {"runId": "run-1", "frames": [{"frameId": 11, "simTime": .55,
            "authoringFrame": {"sceneScript": legacy}}], "events": []}
        projected = _script_run_evidence("run-1", replay)
        self.assertEqual("scene-script-intent", projected["events"][0]["kind"])
        self.assertFalse(projected["events"][0]["nativeConfirmed"])

    def test_legacy_continuous_collision_boolean_never_proves_zero_without_native_receipt(self):
        frames = []
        for number, stamp in ((11, .55), (12, .6)):
            script_frame = envelope(number, stamp)
            script_frame["coverage"]["collision"].update(status="observed", sensorId=99, continuous=True, reason=None)
            frames.append({"frameId": number, "simTime": stamp, "authoringFrame": {"sceneScript": script_frame}})
        replay = {"runId": "run-1", "frames": frames, "events": []}
        config = count_script(); config["evaluations"] = config["evaluations"][:1]
        result = evaluate_scene_script(config, _script_run_evidence("run-1", replay))
        self.assertEqual("inconclusive", result["verdict"])
        self.assertIsNone(result["metrics"][0]["actual"])
        self.assertEqual([], result["metrics"][0]["sourceFrameRefs"])
        for field, bad in (("frameId", 10), ("runId", "other"), ("sensorId", 100),
                           ("continuous", False), ("droppedCount", 1), ("reason", "unknown")):
            changed = deepcopy(replay)
            changed["frames"][1]["authoringFrame"]["sceneScript"]["coverage"]["collision"][field] = bad
            with self.subTest(field=field):
                result = evaluate_scene_script(config, _script_run_evidence("run-1", changed))
                self.assertNotEqual("passed", result["verdict"])
                self.assertIsNone(result["metrics"][0]["actual"])

    def test_archive_boundary_checks_v2_run_identity_and_rejects_missing_version(self):
        plan = {"schemaVersion": "aw-hil.authoring-plan/2", "document": {
            "road": {}, "actors": [{"id": "ego", "kind": "vehicle", "behaviors": []}],
            "script": {"events": [{"id": "timer", "actorId": "ego"}], "stopLines": [], "evaluations": []}}, "assets": [{"assetId": "car", "version": 1, "assetSha256": "a" * 64}]}
        prepared = {"actors": [prepared_actor()], "frame": 10, "simulationTime": .5,
                    "runtimeIdentity": {"source": {"worldId": "world-1"}}}
        snapshot = {"components": {"execution": {"value": {"authoringPlan": plan}}}}
        header = {"runId": "run-1", "start": {"frame": 10, "simulationTime": .5},
                  "authoringEvidence": {"authoringPreparation": prepared}}
        native = {"frame": 11, "simulationTime": .55}
        row = {"recordedFrame": native, "authoringFrame": {**native, "step": 1, "actors": [actor_row()],
            "triggeredActions": [], "productionAccepted": False, "sceneScript": envelope()}}
        carla_run_archive._verify_authoring_frame(snapshot, header, row, native)
        for mutate in (lambda item: item.update(runId="other"), lambda item: item.pop("schemaVersion"),
                       lambda item: item.update(extra=True), lambda item: item.update(frameId=12)):
            changed = deepcopy(row); mutate(changed["authoringFrame"]["sceneScript"])
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                carla_run_archive._verify_authoring_frame(snapshot, header, changed, native)

    def test_native_signal_custody_requires_exact_frozen_binding_and_original_restore(self):
        actor = {"id": "light", "kind": "traffic-light", "pose": {"x": 1., "y": 2., "z": 0., "yawDeg": 90.},
            "nativeBinding": {"schemaVersion": "aw-hil.native-actor-binding/1", "nativeActorId": 44,
                "worldId": "2", "nativeMapName": "map", "opendriveSha256": "a" * 64}}
        original = {"schemaVersion": "aw-hil.native-signal-custody/1", "binding": deepcopy(actor["nativeBinding"]),
            "beforeState": "red", "beforeFrozen": False, "poseENU": deepcopy(actor["pose"]),
            "ownership": "borrowed-map-actor", "destroyAllowed": False, "freezeWritten": False}
        restored = {**deepcopy(original), "stateRestored": True, "readbackState": "red",
            "frozenRestored": True, "alive": True, "destroyed": False}
        _validate_signal_custody(actor, original)
        _validate_signal_custody(actor, restored, restored=True, original=original)
        for mutate in (lambda row: row.update(destroyed=True), lambda row: row.update(alive=False),
                       lambda row: row.update(beforeState="green", readbackState="green"),
                       lambda row: row["binding"].update(worldId="3"), lambda row: row.update(freezeWritten=True)):
            bad = deepcopy(restored); mutate(bad)
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                _validate_signal_custody(actor, bad, restored=True, original=original)


if __name__ == "__main__":
    unittest.main()


class ScriptProtocol(Protocol):
    """Two-vehicle v2 protocol fixture through the actual recorder path."""
    def __init__(self, fixture):
        super().__init__(fixture)
        self.source["capabilities"]["support"] = deepcopy(self.plan["support"])
        self.source["evidenceSha256"] = plan_hash({key: value for key, value in self.source.items() if key != "evidenceSha256"})
        self.record["executionBinding"]["preparationSource"] = deepcopy(self.source)

    def frame(self):
        result = super().frame()
        target = deepcopy(result["actors"][0])
        target.update(actorId="target", nativeActorId=28, x=20.)
        result["actors"].append(target)
        if result["step"]:
            number, stamp = self.clock["frame"], self.clock["simulationTime"]
            current = envelope(number, stamp, self.record["pendingRunId"])
            current["coverage"]["collision"]["source"] = "2"
            current["eventReceipts"][0].update(eventId="target-speed", actorId="target",
                kind="script-action-confirmed", state="applied")
            result["sceneScript"] = current
        return result

    def prepare(self, command):
        value, handoffs = super().prepare(command)
        row = deepcopy(value["actors"][0])
        row.update(instanceId="target", nativeActorId=28,
            poseENU=deepcopy(self.plan["document"]["actors"][1]["pose"]),
            currentPoseENU={"x": 20., "y": 2., "z": 0., "yawDeg": 90.})
        value["actors"].append(row)
        mu = deepcopy(value["roadMu"]["actors"][0]); mu.update(instanceId="target", nativeActorId=28)
        value["roadMu"]["actors"].append(mu)
        value["checks"][1].update(expected=2, actual=2)
        value["checks"][3].update(expected=[mu["targetFriction"]] * 2, actual=[mu["targetFriction"]] * 2)
        value["transaction"]["actors"] = self.frame()["actors"]
        value["transaction"]["placementReadback"]["target"] = {
            "observedCarlaPose": {"x": 20., "y": -2., "z": 0., "yaw": -90.}}
        value["transaction"]["dynamicsReceipts"]["target"] = deepcopy(row["dynamicsReceipt"])
        return value, handoffs

    def cleanup(self, *, partial=False):
        value = super().cleanup(partial=partial)
        row = deepcopy(value["actors"][0]); row.update(instanceId="target", nativeActorId=28)
        value["actors"].append(row)
        raw = value["transaction"]
        raw["destroyedActorIds"].append(28)
        raw["custody"]["actorIds"]["target"] = 28
        raw["custody"]["ownedActorIds"].append(28)
        raw["dynamicsRestored"]["target"] = deepcopy(raw["dynamicsRestored"]["ego"])
        return value


class ScriptArchiveIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_v2_frame_survives_append_finish_restart_and_evaluation_projection(self):
        with TemporaryDirectory() as private:
            fixture = AuthoringFixture(private)
            ego = fixture.document["actors"][0]
            ego.update(assetDigest=fixture.source_sha, evaluationRefs=["overtake", "collision"])
            target = deepcopy(ego)
            target.update(id="target", role="traffic", pose={"x": 20., "y": 2., "z": 0., "yawDeg": 90.},
                route=[{"x": 20., "y": 2., "z": 0.}, {"x": 40., "y": 2., "z": 0.}],
                evaluationRefs=["overtake"])
            fixture.document["actors"].append(target)
            fixture.document["script"] = {"schemaVersion": "aw-hil.scene-script/1", "template": "overtaking",
                "stopLines": [], "events": [{"id": "target-speed", "name": "fixture target",
                    "actorId": "target", "trigger": {"type": "time", "value": 0., "comparison": "at-least"},
                    "action": {"type": "set-speed", "speedMps": 1., "accelerationMps2": 1.}, "durationS": 1.}],
                "evaluations": [{"id": "overtake", "metric": "overtaking-time", "actorId": "ego", "targetId": "target",
                    "comparison": "at-most", "threshold": 10., "required": True,
                    "overtaking": {"triggerDistanceM": 25., "earliestLaneChangeS": 0.,
                        "targetLane": {"roadId": "1", "laneId": -1}, "maxAccelerationMps2": 3., "completionGapM": 5.}},
                    count_script()["evaluations"][0]]}
            fixture.freeze_scene()
            wire = ScriptProtocol(fixture)
            adapter = GatewayExecutionAdapter(wire, wall_clock=lambda: 100.,
                authoring_inputs=lambda record: (deepcopy(wire.plan), ROAD))
            with patch.dict("os.environ", {"AW_HIL_ENABLE_GATEWAY_EXECUTION": "1"}):
                await adapter.perform(wire.record, "initialize")
                record = wire.record; binding = record["executionBinding"]
                frozen = simulation_snapshot.freeze_evaluation({}, {"id": "fixture-rule", "version": 1,
                    "metrics": ["speed"]}, {"speed": {"unit": "m/s"}})
                snapshot = simulation_snapshot.build_snapshot(binding, {"mode": "single-ai",
                    "executionTarget": "carla-gateway"}, None, [], frozen)
                binding["simulationSnapshotHash"] = snapshot["sha256"]
                record.update(simulationSnapshot=snapshot, taskId=None, runId=record["pendingRunId"])
                start = await adapter.perform(record, "start")
                store = JsonFileReplayStore(Path(private) / "replays")
                archive = CarlaRunArchive(store, record, start["receipt"]["result"])
                for _ in range(2):
                    step = await adapter.perform(record, "advance")
                    archive.append(step["receipt"])
                await adapter.perform(record, "stop")
                published = archive.finish("stage1 protocol fixture", "2026-12-25",
                    authoring_evidence=record_evidence(record, cleanup=True))
            restored = JsonFileReplayStore(store.directory).load(record["runId"])
            self.assertEqual(published, restored)
            simulation_snapshot.verify_replay(restored)
            projected = _script_run_evidence(record["runId"], restored)
            self.assertEqual(2, len(projected["events"]))
            self.assertTrue(all(row["nativeConfirmed"] is True for row in projected["events"]))
            result = evaluate_scene_script(wire.plan["document"]["script"], projected)
            self.assertEqual("inconclusive", result["verdict"])
            self.assertTrue(all(row["actual"] is None for row in result["metrics"]))
            changed = deepcopy(restored)
            changed["frames"][0]["authoringFrame"]["sceneScript"]["runId"] = "other"
            with self.assertRaises(ValueError):
                simulation_snapshot.verify_replay(changed)
