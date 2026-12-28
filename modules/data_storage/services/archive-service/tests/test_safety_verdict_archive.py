"""Checkpoint preservation and independent seal verification with software fixtures."""
from copy import deepcopy

import pytest

import cold_archive.exam_archive as archive_module
from cold_archive.exam_archive import ExamArchive, canonical, publish
from cluster_runtime.safety_observation import SafetyVerdictTrace, obb_overlap_3d
from test_exam_archive import frame, plan
from test_exam_archive_v2 import frame_v2, plan_v2, refresh_frame_receipt


def checkpoint_plan():
    frozen = plan_v2()
    frozen["safetyObservation"]["eventDelivery"] = {
        "contractVersion": "aw-hil.safety-event-delivery/1", "graceFrames": 2,
        "beyondGrace": "fail-and-insufficient", "identicalDuplicates": "deduplicate",
        "conflictingDuplicates": "insufficient", "droppedEvents": "insufficient"}
    return frozen


def timeline(frozen, count=3):
    """Advance fixture frame identities; no engine or production data is involved."""
    def at_frame(value, number, clock):
        if isinstance(value, dict):
            return {key: number if key == "frameId" else clock if key == "simTimeSec"
                    else at_frame(item, number, clock) for key, item in value.items()}
        if isinstance(value, list):
            return [at_frame(item, number, clock) for item in value]
        return value

    trace = SafetyVerdictTrace(frozen)
    result = []
    for number in range(1, count + 1):
        row = at_frame(frame_v2(frozen), number, (number - 1) * .05)
        geometry = row["vehicles"][0]["groundTruth"]["coverage"]["geometry"]
        if frozen["safetyObservation"]["geometry"]["expectedPairs"]:
            pair = frozen["safetyObservation"]["geometry"]["expectedPairs"][0]
            geometry["expectedPairs"] = [deepcopy(pair)]
            other = deepcopy(geometry["sources"][0])
            other.update(sourceId="collision:other", participantId="other")
            other["observation"].update(sensorId=48, nativeActorId=33)
            callback = other["observation"]["callbackReceipt"]
            callback.update(vehicleId="other", expectedSources=["collision:other"], missingSources=["collision:other"])
            callback["sources"][0].update(sourceId="collision:other", sensorId=48)
            geometry["sources"].append(other)
            box = deepcopy(geometry["egoBox"])
            box.update(actorId="other", nativeActorId=33)
            box["center"]["x"] = 3. if number == 1 else 1.
            overlap = obb_overlap_3d(geometry["egoBox"], box)
            geometry["overlaps"] = [{**deepcopy(pair),
                **{key: overlap[key] for key in ("overlap", "signedGapM", "penetrationDepthM", "separatingAxis")},
                "status": "overlap" if overlap["overlap"] else "separated",
                "frameId": number, "simTimeSec": row["simTimeSec"], "egoBox": deepcopy(geometry["egoBox"]),
                "participantBox": box, "source": geometry["source"]}]
        refresh_frame_receipt(geometry)
        receipt = geometry["frameReceipt"]
        synchronous = [source for source in geometry["sources"] if source["kind"] != "collision"]
        receipt["expectedSources"] = [source["sourceId"] for source in synchronous] + [pair["sourceId"] for pair in geometry["expectedPairs"]]
        receipt["receivedCount"] = sum(source["status"] == "observed" for source in synchronous) + len(geometry["overlaps"])
        receipt["missingSources"] = [source["sourceId"] for source in synchronous if source["status"] != "observed"] + geometry["missingSources"]
        row["safetyVerdictCheckpoint"] = trace.observe(deepcopy(row))
        result.append(row)
    return result


def test_checkpoint_is_preserved_in_same_run_archive_manifest_and_pages(tmp_path):
    frozen = checkpoint_plan()
    archive = ExamArchive(tmp_path)
    archive.freeze("run", frozen)
    rows = timeline(frozen)
    originals = deepcopy(rows)
    for row in rows:
        archive.append_frame("run", row)
    archive.seal("run", {"runId": "run", "status": "failed", "reason": "software-fixture"})
    reopened = ExamArchive(tmp_path)
    assert rows == originals
    assert reopened.archive("run")["timeline"] == originals
    manifest = reopened.archive_manifest("run")
    first = reopened.archive_page("run", manifest["sealSha256"], 0, 2)
    last = reopened.archive_page("run", manifest["sealSha256"], first["nextOffset"], 2)
    assert first["timeline"] + last["timeline"] == originals
    assert first["frameCount"] == last["frameCount"] == 3 and last["done"] is True
    assert reopened.archive("run")["productionAccepted"] is False


def contact_plan():
    frozen = checkpoint_plan()
    safety = frozen["safetyObservation"]
    safety["roster"].append({"participantId": "other", "kind": "vehicle", "role": "traffic",
        "collisionSourceId": "collision:other", "trafficLightSourceId": None, "scriptTriggerIds": []})
    safety["expectedSources"].append({"sourceId": "collision:other", "kind": "collision",
        "participantId": "other", "sourceClass": "carla-event-only"})
    safety["geometry"]["expectedPairs"] = [{"sourceId": "geometry:ego:other",
        "egoActorId": "ego", "participantActorId": "other"}]
    return frozen


def test_seal_recomputes_cumulative_contacts_and_first_failure_transition(tmp_path):
    frozen = contact_plan()
    rows = timeline(frozen)
    checkpoints = [row["safetyVerdictCheckpoint"]["vehicles"][0] for row in rows]
    assert [row["geometryContactCount"] for row in checkpoints] == [0, 1, 2]
    assert [row["collisionVerdict"] for row in checkpoints] == ["no-collision-observed", "failed", "failed"]
    assert checkpoints[0]["transition"] is None and checkpoints[1]["transition"] is not None
    assert checkpoints[2]["transition"] is None
    archive = ExamArchive(tmp_path)
    archive.freeze("run", frozen)
    for row in rows:
        archive.append_frame("run", row)
    archive.seal("run", {"runId": "run", "status": "failed"})
    assert ExamArchive(tmp_path).archive("run")["timeline"] == rows


def test_seal_rejects_reset_cumulative_count_even_if_each_frame_schema_is_valid(tmp_path):
    frozen = contact_plan()
    rows = timeline(frozen)
    rows[-1]["safetyVerdictCheckpoint"]["vehicles"][0]["geometryContactCount"] = 1
    archive = ExamArchive(tmp_path)
    archive.freeze("run", frozen)
    for row in rows:
        archive.append_frame("run", row)
    with pytest.raises(ValueError, match="checkpoint differs"):
        archive.seal("run", {"runId": "run", "status": "failed"})
    assert not (tmp_path / "run" / "sealed.json").exists()


@pytest.mark.parametrize("mutation", ["null", "contract", "run", "frame", "time", "final", "unknown-field", "vehicle"])
def test_append_rejects_checkpoint_structure_or_identity_before_publishing(tmp_path, mutation):
    frozen = checkpoint_plan()
    archive = ExamArchive(tmp_path)
    archive.freeze("run", frozen)
    row = timeline(frozen, 1)[0]
    checkpoint = row["safetyVerdictCheckpoint"]
    if mutation == "null":
        row["safetyVerdictCheckpoint"] = None
    elif mutation == "contract":
        checkpoint["contractVersion"] = "aw-hil.safety-verdict-checkpoint/0"
    elif mutation == "run":
        checkpoint["runId"] = "other"
    elif mutation == "frame":
        checkpoint["frameId"] += 1
    elif mutation == "time":
        checkpoint["simTimeSec"] += .05
    elif mutation == "final":
        checkpoint["final"] = True
    elif mutation == "unknown-field":
        checkpoint["passed"] = True
    else:
        checkpoint["vehicles"][0]["vehicleId"] = "other"
    with pytest.raises(ValueError):
        archive.append_frame("run", row)
    assert archive.frames("run") == []
    assert not (tmp_path / "run" / "sealed.json").exists()


@pytest.mark.parametrize("missing_index", [0, 1, 2])
def test_seal_rejects_partial_checkpoint_timeline_without_writing_seal(tmp_path, missing_index):
    frozen = checkpoint_plan()
    archive = ExamArchive(tmp_path)
    archive.freeze("run", frozen)
    rows = timeline(frozen)
    del rows[missing_index]["safetyVerdictCheckpoint"]
    for row in rows:
        archive.append_frame("run", row)
    with pytest.raises(ValueError, match="checkpoint missing"):
        archive.seal("run", {"runId": "run", "status": "failed"})
    assert not (tmp_path / "run" / "sealed.json").exists()
    assert archive.frames("run") == rows


@pytest.mark.parametrize("mutation", ["count", "verdict", "frame-identity", "type", "extra-field"])
def test_seal_recomputes_instead_of_trusting_stored_checkpoints(tmp_path, mutation):
    frozen = checkpoint_plan()
    archive = ExamArchive(tmp_path)
    archive.freeze("run", frozen)
    rows = timeline(frozen)
    checkpoint = rows[-1]["safetyVerdictCheckpoint"]
    if mutation == "count":
        checkpoint["vehicles"][0]["observedEventCount"] += 1
    elif mutation == "verdict":
        checkpoint["vehicles"][0]["collisionVerdict"] = "failed"
    elif mutation == "frame-identity":
        checkpoint["frameId"] = rows[0]["frameId"]
    elif mutation == "type":
        checkpoint["vehicles"][0]["observedEventCount"] = False
    else:
        checkpoint["unverifiedPass"] = True
    # Write explicit disk fixtures to exercise seal independently of append gates.
    for row in rows:
        publish(tmp_path / "run" / "frames" / f"{row['frameId']:016d}.json", canonical(row))
    before = {path.name: path.read_bytes() for path in (tmp_path / "run" / "frames").glob("*.json")}
    with pytest.raises(ValueError, match="checkpoint"):
        archive.seal("run", {"runId": "run", "status": "failed"})
    assert not (tmp_path / "run" / "sealed.json").exists()
    assert {path.name: path.read_bytes() for path in (tmp_path / "run" / "frames").glob("*.json")} == before


@pytest.mark.parametrize("version", [1, 2])
def test_legacy_timeline_without_checkpoints_keeps_original_bytes_and_path(tmp_path, monkeypatch, version):
    def reject_new_trace(_):
        raise AssertionError("legacy timeline must not instantiate checkpoint trace")

    monkeypatch.setattr(archive_module, "SafetyVerdictTrace", reject_new_trace)
    frozen = plan() if version == 1 else plan_v2()
    row = frame(frozen) if version == 1 else frame_v2(frozen)
    archive = ExamArchive(tmp_path)
    archive.freeze("run", frozen)
    archive.append_frame("run", row)
    path = tmp_path / "run" / "frames" / "0000000000000001.json"
    before = path.read_bytes()
    archive.seal("run", {"runId": "run", "status": "failed"})
    assert path.read_bytes() == before
    assert ExamArchive(tmp_path).archive("run")["timeline"] == [row]
    assert "safetyVerdictCheckpoint" not in row
