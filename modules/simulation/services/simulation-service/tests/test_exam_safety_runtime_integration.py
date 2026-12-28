"""Software fixtures exercise actual capture/runtime wiring, never formal Run proof."""
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from application.runtime.collision_evidence import CollisionFrameObservations
from application.runtime.exam_frames import FrameUnavailable, NativeFrameCapture
from application.runtime.exam_runtime import ExamRuntime
from cluster_runtime.safety_observation import (
    dual_path_collision_status,
    safety_plan_sha256,
    validate_geometry_observation,
    validate_safety_plan,
    validate_safety_terminal,
    validate_safety_continuity,
)
from tests.test_exam_script_integration import freeze_safety_fixture
from tests.test_exam_frames import Sensor, transform, vector


def _no_live_pose():
    raise AssertionError("safety geometry must read the exact snapshot, never live actor pose")


def _actor(identity, *, signal=False):
    return NS(id=identity, type_id="traffic.traffic_light" if signal else "vehicle.fixture",
              attributes={}, parent=None, get_transform=_no_live_pose,
              get_state=lambda: "TrafficLightState.Red",
              bounding_box=NS(location=vector(), extent=vector(1, 1, 1),
                              rotation=NS(roll=0, pitch=0, yaw=0)))


def _native_state(identity, x):
    return NS(id=identity, get_transform=lambda: transform(x=x),
              get_velocity=lambda: vector())


def _fixture(*, lead_x=6., inflation=1., missing_snapshot=(), missing_ledger=()):
    plan = freeze_safety_fixture({"runId": "software-safety-wiring", "testedVehicleIds": ["ego"],
        "scenario": {"actors": [
            {"id": "ego", "role": "ego", "kind": "vehicle"},
            {"id": "lead", "role": "npc", "kind": "vehicle"},
            {"id": "signal", "role": "static", "kind": "traffic-light"}],
            "script": {"events": [{"id": "departure", "actorId": "ego",
                                    "trigger": {"type": "time", "timeSec": 2.}}]}}})
    plan["safetyObservation"]["geometry"]["inflationFactor"] = inflation
    validate_safety_plan(plan["safetyObservation"], scene_actors=plan["scenario"]["actors"],
                         tested_vehicle_ids=["ego"])
    participants = {"ego": _actor(1), "lead": _actor(2), "signal": _actor(3, signal=True)}
    states = {1: _native_state(1, 0.), 2: _native_state(2, lead_x), 3: _native_state(3, 20.)}
    for identity in missing_snapshot:
        states.pop(participants[identity].id)
    snapshot = NS(frame=7, timestamp=NS(elapsed_seconds=.35), find=states.get)
    # An empty dynamic discovery list must not shrink the frozen safety roster.
    world = NS(id=23, get_snapshot=lambda: snapshot, get_actors=lambda: [])
    sensors = {}
    for identity, native_id in (("ego", 41), ("lead", 97)):
        sensor = Sensor()
        sensor.id, sensor.type_id, sensor.parent = native_id, "sensor.other.collision", participants[identity]
        sensors[identity] = sensor
    capture = NativeFrameCapture(plan["runId"], "ego", participants["ego"],
        {"collision": sensors["ego"]}, lambda *args: pytest.fail("no binary input selected"),
        expected_collision_source_id="collision:ego")
    capture.bind_safety(plan["safetyObservation"], participants)
    capture.start()
    lead_ledger = CollisionFrameObservations(plan["runId"], "lead", 2, sensors["lead"].id,
                                            expected_source_id="collision:lead")
    sensors["lead"].listen(lead_ledger.observe)
    ledgers = {"ego": capture._collision_observations, "lead": lead_ledger}
    for identity in missing_ledger:
        ledgers.pop(identity)
    authoring = NS(_script_runtime=NS(_states={"departure": {"state": "waiting"}}))
    return NS(plan=plan, participants=participants, snapshot=snapshot, world=world, states=states,
              sensors=sensors, capture=capture, ledgers=ledgers, authoring=authoring)


def _collect(fixture):
    events, combined = ExamRuntime._collision_frame(fixture.plan, fixture.ledgers, fixture.snapshot)
    fixture.capture.shared_collision_frame = (fixture.snapshot.frame, events, combined)
    inputs, truth = fixture.capture.collect(fixture.world, fixture.snapshot, {"ego_state"})
    geometry = truth["coverage"]["geometry"]
    ExamRuntime._complete_safety_sources(NS(world=fixture.world), fixture.plan, geometry, combined,
        events, fixture.participants, fixture.snapshot, fixture.authoring)
    exact = {**truth, "worldId": str(fixture.world.id)}
    validate_geometry_observation(geometry, exact, plan=fixture.plan["safetyObservation"])
    return inputs, truth, geometry, exact


def _callback(fixture, participant="ego"):
    fixture.sensors[participant].callback(NS(frame=fixture.snapshot.frame,
        timestamp=fixture.snapshot.timestamp.elapsed_seconds,
        other_actor=fixture.participants["lead" if participant == "ego" else "ego"],
        normal_impulse=vector(2, 1, 0)))


def test_actual_capture_freezes_all_sources_including_zero_event_and_waiting_sources():
    fixture = _fixture()
    inputs, truth, geometry, exact = _collect(fixture)
    assert set(inputs) == {"ego_state"}
    assert geometry["safetyPlanSha256"] == safety_plan_sha256(fixture.plan["safetyObservation"])
    assert [row["sourceId"] for row in geometry["sources"]] == [
        "collision:ego", "collision:lead", "traffic-light:signal", "script-trigger:departure"]
    assert [row["receivedCount"] for row in geometry["sources"]] == [0, 0, 1, 1]
    assert geometry["complete"] is True
    assert geometry["frameReceipt"] == {
        "contractVersion": "aw-hil.safety-frame-receipt/2", "runId": fixture.plan["runId"],
        "vehicleId": "ego", "frameId": 7, "simTimeSec": .35,
        "expectedSources": ["collision:ego", "collision:lead", "traffic-light:signal",
                            "script-trigger:departure", "geometry:ego:lead"],
        "receivedCount": 5, "missingSources": [], "complete": True}
    assert geometry["overlaps"][0]["status"] == "separated"
    assert geometry["overlaps"][0]["signedGapM"] == pytest.approx(4.)
    assert geometry["trafficLights"]["observations"][0]["observation"]["state"] == "red"
    assert geometry["scriptTriggers"]["observations"][0]["observation"]["state"] == "waiting"
    receipt = truth["coverage"]["collision"]["receipt"]
    assert receipt["expectedSources"] == ["collision:ego", "collision:lead"]
    assert receipt["complete"] is False
    assert all(row["completionProof"] is None and row["drainedThroughFrameId"] is None
               for row in receipt["sources"])
    assert all(row["observation"]["callbackReceipt"]["complete"] is False
               for row in geometry["sources"] if row["kind"] == "collision")
    status = dual_path_collision_status(receipt, geometry, plan=fixture.plan["safetyObservation"],
                                       frame=exact, events=truth["collisions"])
    assert status["status"] == "clear" and status["geometryComplete"] is True
    assert status["eventComplete"] is False and status["eventDrainRequired"] is False
    fixture.capture.close()


def test_consecutive_actual_capture_frames_keep_exact_roster_and_zero_event_provenance():
    fixture = _fixture()
    previous = None
    for frame_id in (7, 8, 9):
        fixture.snapshot.frame = frame_id
        fixture.snapshot.timestamp.elapsed_seconds = frame_id * .05
        _, truth, geometry, exact = _collect(fixture)
        assert geometry["frameReceipt"]["frameId"] == frame_id
        assert geometry["frameReceipt"]["receivedCount"] == 5
        assert geometry["frameReceipt"]["missingSources"] == []
        assert geometry["frameReceipt"]["complete"] is True
        receipt = truth["coverage"]["collision"]["receipt"]
        assert receipt["receivedCount"] == 0 and receipt["complete"] is False
        assert all(row["frameId"] == frame_id and row["sequence"] == frame_id
                   for row in geometry["sources"])
        assert all(row["sequenceThrough"] == 0 for row in receipt["sources"])
        status = dual_path_collision_status(receipt, geometry, plan=fixture.plan["safetyObservation"],
                                           frame=exact, events=truth["collisions"])
        assert status["status"] == "clear" and status["complete"] is True
        if previous is not None:
            validate_safety_continuity(previous, truth)
        previous = deepcopy(truth)
    fixture.capture.close()


@pytest.mark.parametrize("lead_x,inflation,overlap,gap", [
    (1.5, 1., True, -.5), (3., 2., True, -1.), (6., 2., False, 2.)])
def test_actual_capture_archives_raw_boxes_and_shared_validator_recomputes_policy_once(
        lead_x, inflation, overlap, gap):
    fixture = _fixture(lead_x=lead_x, inflation=inflation)
    if overlap:
        _callback(fixture)
    _, truth, geometry, exact = _collect(fixture)
    pair = geometry["overlaps"][0]
    assert pair["overlap"] is overlap and pair["signedGapM"] == pytest.approx(gap)
    assert pair["egoBox"]["halfExtents"] == pair["participantBox"]["halfExtents"] == {"x": 1., "y": 1., "z": 1.}
    assert pair["egoBox"]["frameId"] == pair["participantBox"]["frameId"] == exact["frameId"]
    assert pair["egoBox"]["nativeActorId"] == 1 and pair["participantBox"]["nativeActorId"] == 2
    status = dual_path_collision_status(truth["coverage"]["collision"]["receipt"], geometry,
        plan=fixture.plan["safetyObservation"], frame=exact, events=truth["collisions"])
    assert status["status"] == ("collision-observed" if overlap else "clear")
    assert status["evidenceInsufficient"] is False
    fixture.capture.close()


@pytest.mark.parametrize("missing", ["lead", "signal"])
def test_snapshot_participant_loss_retains_frozen_sources_and_blocks_complete_proof(missing):
    fixture = _fixture(missing_snapshot=[missing])
    _, truth, geometry, exact = _collect(fixture)
    assert len(geometry["sources"]) == 4 and geometry["complete"] is False
    source_id = "collision:lead" if missing == "lead" else "traffic-light:signal"
    source = next(row for row in geometry["sources"] if row["sourceId"] == source_id)
    assert source["status"] == "unavailable" and source["receivedCount"] == 0
    assert source["reason"] == "frozen-participant-missing-from-snapshot"
    assert geometry["expectedPairs"] == fixture.plan["safetyObservation"]["geometry"]["expectedPairs"]
    assert geometry["missingSources"] == (["geometry:ego:lead"] if missing == "lead" else [])
    assert geometry["trafficLights"]["missingSources"] == ([source_id] if missing == "signal" else [])
    assert set(geometry["frameReceipt"]["missingSources"]) == (
        {"collision:lead", "geometry:ego:lead"} if missing == "lead" else {"traffic-light:signal"})
    assert geometry["frameReceipt"]["receivedCount"] == (3 if missing == "lead" else 4)
    assert geometry["frameReceipt"]["complete"] is False
    status = dual_path_collision_status(truth["coverage"]["collision"]["receipt"], geometry,
        plan=fixture.plan["safetyObservation"], frame=exact, events=truth["collisions"])
    assert status["status"] == "inconclusive" and status["evidenceInsufficient"] is True
    fixture.capture.close()


def test_missing_zero_event_ledger_cannot_be_inferred_from_other_sources_counts():
    fixture = _fixture(missing_ledger=["lead"])
    _, truth, geometry, exact = _collect(fixture)
    receipt = truth["coverage"]["collision"]["receipt"]
    assert receipt["expectedSources"] == ["collision:ego", "collision:lead"]
    source = next(row for row in geometry["sources"] if row["sourceId"] == "collision:lead")
    assert source["status"] == "unavailable" and source["reason"] == "frozen-collision-sensor-unavailable"
    assert geometry["complete"] is False
    status = dual_path_collision_status(receipt, geometry, plan=fixture.plan["safetyObservation"],
                                       frame=exact, events=truth["collisions"])
    assert status["status"] == "inconclusive" and status["eventPathClean"] is False
    fixture.capture.close()


@pytest.mark.parametrize("fault", ["late", "drop", "duplicate"])
def test_actual_capture_fault_receipts_keep_late_duplicate_and_loss_distinct(fault):
    fixture = _fixture(lead_x=1.5 if fault == "duplicate" else 6.)
    fixture.ledgers["ego"].configure_fault(fault)
    _callback(fixture)
    _, first_truth, _, _ = _collect(fixture)
    frozen_first = deepcopy(first_truth)
    if fault == "late":
        fixture.snapshot.frame = 8
        fixture.snapshot.timestamp.elapsed_seconds = .4
        _, truth, geometry, exact = _collect(fixture)
    else:
        truth = first_truth
        geometry = truth["coverage"]["geometry"]
        exact = {**truth, "worldId": str(fixture.world.id)}
    receipt = truth["coverage"]["collision"]["receipt"]
    anomaly = receipt["anomalies"][0]
    assert anomaly["kind"] == ("missing" if fault == "drop" else fault)
    assert anomaly["sourceId"] == "collision:ego" and anomaly["eventFrameId"] == 7
    assert anomaly["event"]["actorId"] == "1"
    assert receipt["droppedCount"] == (1 if fault == "drop" else 0)
    assert len(truth["collisions"]) == (1 if fault == "duplicate" else 0)
    assert geometry["frameReceipt"]["complete"] is True
    assert geometry["frameReceipt"]["receivedCount"] == 5
    status = dual_path_collision_status(receipt, geometry, plan=fixture.plan["safetyObservation"],
                                       frame=exact, events=truth["collisions"])
    assert status["status"] == ("collision-observed" if fault == "duplicate" else "inconclusive")
    assert status["eventPathClean"] is False and status["evidenceInsufficient"] is True
    assert first_truth == frozen_first
    fixture.capture.close()


@pytest.mark.parametrize("participant", ["ego", "lead"])
def test_terminal_late_callback_remains_auditable_without_rewriting_collected_frame(participant):
    fixture = _fixture()
    _, truth, geometry, exact = _collect(fixture)
    frozen_truth = deepcopy(truth)
    _callback(fixture, participant)
    terminal = (fixture.capture.collision_summary() if participant == "ego"
                else fixture.ledgers[participant].summary())
    validate_safety_terminal(terminal, fixture.plan["runId"], participant)
    assert terminal["lastCollectedFrameId"] == 7 and terminal["sequenceThrough"] == 1
    assert terminal["pendingAnomalies"][0]["kind"] == "late"
    assert terminal["pendingAnomalies"][0]["eventFrameId"] == 7
    assert terminal["pendingAnomalies"][0]["sourceId"] == "collision:" + participant
    assert terminal["pendingAnomalies"][0]["event"]["actorId"] == str(fixture.participants[participant].id)
    assert truth == frozen_truth
    validate_geometry_observation(geometry, exact, plan=fixture.plan["safetyObservation"])
    fixture.capture.close()


def test_actual_capture_missing_ego_or_post_collection_world_advance_rejects_observation():
    fixture = _fixture(missing_snapshot=["ego"])
    with pytest.raises(FrameUnavailable, match="ego absent"):
        _collect(fixture)
    fixture.capture.close()
    fixture = _fixture()
    _, combined = ExamRuntime._collision_frame(fixture.plan, fixture.ledgers, fixture.snapshot)
    geometry = fixture.capture.observe_geometry(fixture.world, fixture.snapshot)
    fixture.world.get_snapshot = lambda: NS(frame=8)
    with pytest.raises(FrameUnavailable, match="crossed native frame boundary"):
        ExamRuntime._complete_safety_sources(NS(world=fixture.world), fixture.plan, geometry, combined,
            [], fixture.participants, fixture.snapshot, fixture.authoring)
    fixture.capture.close()
