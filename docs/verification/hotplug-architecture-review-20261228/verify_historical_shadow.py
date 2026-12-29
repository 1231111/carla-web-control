"""Read one historical shadow Run; exclusively create a new audit JSON.

Usage: python -I -B verify_historical_shadow.py REPO EVIDENCE_ROOT OUTPUT_JSON
No service, engine, candidate process, credential file or evaluator is used.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys


RUN_ID = "4399150c-f701-4aeb-9499-240916cf2a8f"


def read_json(path: Path):
    return json.loads(path.read_bytes())


def file_hash(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical_hash(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def require(value, message):
    if not value:
        raise ValueError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("evidence_root", type=Path)
    parser.add_argument("output_json", type=Path)
    args = parser.parse_args()
    repo = args.repo.resolve(strict=True)
    root = args.evidence_root.resolve(strict=True)
    output = args.output_json.resolve()
    require(not output.exists(), "output must be a new file")
    require(not output.is_relative_to(root), "output cannot be inside historical evidence")
    require(output.parent.is_dir(), "output parent must already exist")

    # The only imported repository module contains pure shared validators.
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(repo))
    from cluster_runtime.exam_transitions import (
        effective_objects, validate_switch_event, verify_switch_evidence,
    )

    archive_path = root / "archive.json"
    result_path = root / "result.json"
    archive = read_json(archive_path)
    result_file = read_json(result_path)
    require(archive["runId"] == result_file["runId"] == RUN_ID, "wrong historical Run")
    physical = root / "private" / "archive" / "exam" / RUN_ID
    frozen_path, seal_path = physical / "frozen.json", physical / "sealed.json"
    frozen, seal = read_json(frozen_path), read_json(seal_path)
    frame_paths = sorted((physical / "frames").glob("*.json"))
    event_paths = sorted((physical / "events").glob("*.json"))
    frames = [read_json(path) for path in frame_paths]
    events = [read_json(path) for path in event_paths]
    require(len(frames) == 100 and len(events) == 1, "expected 100 frames and one event")
    event = events[0]
    effect = next(frame for frame in frames if frame["frameId"] == event["frameId"])
    prior = [frame for frame in frames if frame["frameId"] < event["frameId"]]
    validate_switch_event(event, RUN_ID)
    verify_switch_evidence(event, frozen, prior, effect)

    counts = Counter()
    all_readbacks_match = True
    for frame in frames:
        require(frame["runId"] == RUN_ID, "frame belongs to another Run")
        for vehicle in frame["vehicles"]:
            identities = effective_objects(frozen, vehicle["vehicleId"], frame["frameId"], events)
            for exchange in vehicle["exchanges"]:
                require(exchange["algorithmId"] in identities, "unexpected active algorithm")
                active = identities[exchange["algorithmId"]]
                require(exchange["configurationHash"] == active["configurationHash"]
                        and exchange["implementationVersion"] == active["version"],
                        "active version/configuration differs")
                counts[exchange["implementationVersion"]] += 1
            readback = vehicle["controlReadback"]
            all_readbacks_match &= (
                readback["nativeFrameId"] == frame["frameId"] + 1
                and all(readback[key] == vehicle["control"][key]
                        for key in ("throttle", "brake", "steer")))

    index_path = repo / "docs/verification/ai-exam-20261225/native-run-index.json"
    indexed = next(row for row in read_json(index_path)["runs"]
                   if row.get("runId") == RUN_ID)
    require(Path(indexed["resultPath"]).resolve() == result_path,
            "index result path differs from selected evidence")
    require(Path(indexed["archivePath"]).resolve() == archive_path,
            "index archive path differs from selected evidence")
    runtime_result = result_file["result"]
    archived_result = archive["result"]
    result_extra_keys = sorted(runtime_result.keys() - archived_result.keys())
    common_result_matches = (
        set(archived_result) <= set(runtime_result)
        and all(runtime_result[key] == value for key, value in archived_result.items()))
    active_version = event["frozenShadow"]["active"]["implementationVersion"]
    candidate_version = event["frozenShadow"]["candidate"]["implementationVersion"]
    checks = {
        "resultFileShaMatchesRecordedIndex": file_hash(result_path) == indexed["resultSha256"],
        "physicalFramesEqualArchiveTimeline": frames == archive["timeline"],
        "physicalEventsEqualArchiveEvents": events == archive["events"],
        "sealEventsEqualArchiveEvents": seal["events"] == archive["events"],
        "sealResultEqualArchiveResult": seal["result"] == archived_result,
        "runtimeResultCommonFieldsEqualArchiveResult": common_result_matches,
        "runtimeResultExtraFieldsExpected": result_extra_keys == [
            "frozenSha256", "productionAccepted", "sensorPreflight", "taskId"],
        "physicalFrozenEqualArchiveFrozen": frozen == archive["frozen"],
        "topLevelFrozenEqualArchiveFrozen": read_json(root / "frozen.json") == frozen,
        "frozenCanonicalShaMatchesArchiveAndSeal": (
            canonical_hash(frozen) == archive["frozenSha256"] == seal["frozenSha256"]),
        "frameIdsContinuous": all(right["frameId"] == left["frameId"] + 1
                                  for left, right in zip(frames, frames[1:])),
        "sealFrameManifestMatchesCanonicalFrameHashes": seal["frames"] == [
            {"frameId": frame["frameId"], "sha256": canonical_hash(frame)} for frame in frames],
        "archiveFrameManifestEqualSeal": archive["frames"] == seal["frames"],
        "sealIncidentsEqualArchiveIncidents": seal["incidents"] == archive["incidents"],
        "allNativeControlReadbacksMatchFPlusOne": all_readbacks_match,
        "actualVersionCountsMatch16And84": dict(counts) == {
            active_version: 16, candidate_version: 84},
        "completed100FramesAndCleanupConfirmed": (
            archived_result["status"] == "completed" and archived_result["frames"] == 100
            and archived_result["cleanup"]["confirmed"] is True),
        "currentPureSwitchValidatorsPassed": True,
    }
    require(all(checks.values()), "failed checks: " + ", ".join(
        key for key, value in checks.items() if not value))
    files = [result_path, archive_path, physical / "frozen.json", seal_path, *event_paths]
    effect_vehicle = next(v for v in effect["vehicles"] if v["vehicleId"] == event["vehicleId"])
    summary = {
        "contractVersion": "aw-hil.historical-shadow-check/1",
        "checkedAtUtc": datetime.now(timezone.utc).isoformat(),
        "scope": "One historical control Run; read-only files and current pure validators; no evaluator, services, engine or candidate execution.",
        "repo": str(repo), "evidenceRoot": str(root), "physicalArchiveRoot": str(physical),
        "runId": RUN_ID, "frameCount": len(frames), "eventCount": len(events),
        "firstFrameId": frames[0]["frameId"], "lastFrameId": frames[-1]["frameId"],
        "actualVersionExchangeCounts": dict(counts),
        "effect": {"frameId": event["frameId"], "vehicleId": event["vehicleId"],
                   "stableFramesObserved": event["stableFramesObserved"],
                   "control": effect_vehicle["control"],
                   "nativeControlReadback": effect_vehicle["controlReadback"]},
        "frozenCanonicalSha256": canonical_hash(frozen),
        "canonicalHashEncoding": "SHA-256 of UTF-8 json.dumps(sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)",
        "files": [{"path": str(path), "bytes": path.stat().st_size,
                   "rawFileSha256": file_hash(path)} for path in files],
        "validatorSource": {"path": str(repo / "cluster_runtime/exam_transitions.py"),
                            "rawFileSha256": file_hash(repo / "cluster_runtime/exam_transitions.py")},
        "checks": checks,
        "runtimeResultExtraFields": result_extra_keys,
        "limitations": [
            "This verifies stored historical evidence, not the current product bytes or production acceptance.",
            "It does not prove six-object hotplug, HIL, cross-host operation, real-time budgets or long-duration reliability.",
            "The evaluator and browser evidence were not re-run or audited by this script.",
        ],
        "historicalEvidenceCheckPassed": True,
        "productionAccepted": False,
    }
    # Exclusive creation prevents an accidental overwrite, including on a repeated invocation.
    with output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(summary, stream, ensure_ascii=False, allow_nan=False, indent=2)
        stream.write("\n")
    print(json.dumps({"historicalEvidenceCheckPassed": True, "runId": RUN_ID,
                      "frames": len(frames), "checksPassed": len(checks),
                      "output": str(output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
