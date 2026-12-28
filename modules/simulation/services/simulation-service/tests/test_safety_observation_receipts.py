"""Software collision callback/receipt tests; not native CARLA completeness evidence."""
from copy import deepcopy
from types import SimpleNamespace as NS
import pytest

from application.runtime.collision_evidence import CollisionFrameObservations
from cluster_runtime.safety_observation import validate_safety_receipt, collision_receipt_complete, validate_safety_continuity


def event(frame=7, other=12, impulse=1., stamp=None):
    return NS(frame=frame, timestamp=frame*.05 if stamp is None else stamp,
              other_actor=NS(id=other), normal_impulse=NS(x=impulse, y=2., z=0.))


def collector(**kwargs):
    return CollisionFrameObservations("run", "ego", 1, 47, **kwargs)


def test_exact_collision_event_has_receive_sequence_source_and_observed_marker():
    capture = collector(); capture.observe(event())
    events, receipt = capture.frame(7, .35)
    assert events == [{"contractVersion": "aw-hil.safety-event/1", "frameId": 7, "simTimeSec": .35, "nativeTimestampSec": .35000000000000003,
        "sourceId": "carla-collision:47", "sequence": 1, "sequenceKind": "callback-receive-order", "completeness": "observed",
        "actorId": "1", "otherActorId": "12", "impulse": {"x": 1., "y": -2., "z": 0.}}]
    assert receipt["receivedCount"] == receipt["sources"][0]["receivedCount"] == 1
    assert receipt["missingSources"] == ["carla-collision:47"] and not receipt["complete"]
    assert receipt["sources"][0]["drainedThroughFrameId"] is None
    assert not collision_receipt_complete(receipt, receipt, events)


def test_no_collision_after_multiple_ticks_never_fabricates_completion():
    capture = collector()
    for frame in range(7, 11):
        events, receipt = capture.frame(frame, frame*.05)
        assert events == [] and receipt["receivedCount"] == 0
        assert receipt["sources"][0]["completionProof"] is None
        assert not receipt["complete"] and not collision_receipt_complete(receipt, receipt, events)


def test_duplicate_callback_is_diagnostic_and_not_double_counted():
    capture = collector(); original = event()
    capture.observe(original); capture.observe(original)
    events, receipt = capture.frame(7, .35)
    assert len(events) == 1 and events[0]["sequence"] == 1
    duplicate, = receipt["anomalies"]
    assert duplicate["kind"] == "duplicate" and duplicate["sequence"] == 2
    assert duplicate["event"]["otherActorId"] == "12"


def test_late_callback_is_retained_in_next_frame_without_rewriting_prior_receipt():
    capture = collector(); _, first = capture.frame(7, .35)
    before = deepcopy(first)
    capture.observe(event(7))
    events, second = capture.frame(8, .4)
    late, = second["anomalies"]
    assert events == [] and late["kind"] == "late" and late["eventFrameId"] == 7 and late["receivedAtFrameId"] == 7
    assert late["event"]["sequence"] == 1 and first == before
    assert second["complete"] is False


def test_missing_sensor_invalid_callback_buffer_and_diagnostic_loss_remain_explicit():
    missing = CollisionFrameObservations("run", "ego", 1, None)
    events, receipt = missing.frame(7, .35)
    assert receipt["anomalies"][0]["kind"] == "missing" and receipt["sources"][0]["sensorId"] is None
    capture = collector(capacity=1)
    capture.observe(event()); capture.observe(event(other=13)); capture.observe(event(other=14)); capture.observe(event(impulse=float("nan")))
    events, receipt = capture.frame(7, .35)
    assert len(events) == 1 and receipt["droppedCount"] == 3 and receipt["diagnosticOverflowCount"] == 2
    assert receipt["anomalies"][0]["kind"] == "overflow" and not receipt["complete"]


def test_terminal_late_callback_survives_last_formal_frame():
    capture = collector(); capture.frame(7, .35); capture.observe(event(7))
    summary = capture.summary()
    assert summary["lastCollectedFrameId"] == 7 and summary["pendingAnomalies"][0]["kind"] == "late"
    assert summary["pendingAnomalies"][0]["event"]["otherActorId"] == "12" and summary["complete"] is False


def complete_fixture_receipt():
    _, receipt = collector().frame(7, .35)
    source = receipt["sources"][0]
    source.update(sourceClass="fixture", complete=True, reason=None, drainedThroughFrameId=7,
                  completionProof={"kind": "fixture-watermark", "frameId": 7, "receivedCount": 0})
    receipt.update(complete=True, missingSources=[])
    return receipt


def test_explicit_fixture_watermark_can_close_software_protocol_but_not_formal_evaluation():
    receipt = complete_fixture_receipt()
    assert validate_safety_receipt(receipt, receipt, []) == receipt
    assert collision_receipt_complete(receipt, receipt, [], allow_fixture=True)
    assert not collision_receipt_complete(receipt, receipt, [])


@pytest.mark.parametrize("mutate", [
    lambda r: r["sources"][0].update(sourceClass="carla-event-only"),
    lambda r: r["sources"][0]["completionProof"].update(kind="native-watermark"),
    lambda r: r.update(receivedCount=1),
    lambda r: r.update(missingSources=["carla-collision:47"]),
    lambda r: r.update(frameId=8),
])
def test_forged_proof_frame_and_event_counts_are_rejected(mutate):
    receipt = complete_fixture_receipt(); frame = deepcopy(receipt); mutate(receipt)
    with pytest.raises(ValueError): validate_safety_receipt(receipt, frame, [])


def test_expected_source_or_sequence_regression_cannot_be_hidden_across_frames():
    capture = collector(); capture.observe(event())
    events, first = capture.frame(7, .35)
    _, second = capture.frame(8, .4)
    before = {"coverage": {"collision": {"receipt": first}}}
    after = {"coverage": {"collision": {"receipt": second}}}
    validate_safety_continuity(before, after)
    for mutation in (lambda r: r["sources"][0].update(sensorId=48),
                     lambda r: r["sources"][0].update(sequenceThrough=0),
                     lambda r: r.update(expectedSources=["other"]),
                     lambda r: r["sources"][0].update(sourceClass="fixture")):
        changed = deepcopy(after); mutation(changed["coverage"]["collision"]["receipt"])
        with pytest.raises(ValueError): validate_safety_continuity(before, changed)
    with pytest.raises(ValueError): validate_safety_continuity(before, {"coverage": {}})
