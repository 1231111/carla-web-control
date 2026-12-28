"""Read-only DOM-to-sealed-frame consistency review; does not operate a browser.

Actual screenshot viewing and the final acceptance decision are deliberately
reported separately from these numeric checks. Only this audit's JSON is written.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from itertools import product
import json
import math
from pathlib import Path

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[2]
BROWSER = BASE / "browser"
ARCHIVE = ROOT / "modules/data_storage/services/archive-service/data/exam"


def read(path):
    return json.loads(path.read_bytes())


def file_sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def object_sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                    ensure_ascii=False, allow_nan=False).encode("utf8")).hexdigest()


def near(a, b, tolerance=1e-9):
    assert math.isfinite(float(a)) and math.isfinite(float(b))
    assert abs(float(a) - float(b)) <= tolerance, (a, b)


def xy_corners(box):
    c, h, axes = box["center"], box["halfExtents"], box["axes"]
    return [(c["x"] + sum(s * h[k] * axis["x"] for s, k, axis in zip(signs, "xyz", axes)),
             c["y"] + sum(s * h[k] * axis["y"] for s, k, axis in zip(signs, "xyz", axes)))
            for signs in product((-1, 1), repeat=3)]


def convex_hull(points):
    # Andrew's monotone chain; source values are native corners, not UI polygons.
    ordered = sorted(set(points))
    def cross(a, b, c):
        return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
    lower, upper = [], []
    for target, seq in ((lower, ordered), (upper, list(reversed(ordered)))):
        for point in seq:
            while len(target) > 1 and cross(target[-2], target[-1], point) <= 0:
                target.pop()
            target.append(point)
    return lower[:-1] + upper[:-1]


def boxes_from_frame(frame):
    result = {}
    def add(box):
        actor = box["actorId"]
        if actor in result:
            assert result[actor] == box
        result[actor] = box
    for vehicle in frame["vehicles"]:
        geometry = vehicle["groundTruth"]["coverage"]["geometry"]
        add(geometry["egoBox"])
        for pair in geometry["overlaps"]:
            add(pair["egoBox"])
            add(pair["participantBox"])
    return result


def event_rows(frame):
    rows = []
    def add(items):
        for item in items:
            value = item.get("event", item)
            if value.get("contractVersion") == "aw-hil.safety-event/1":
                rows.append(value)
    for vehicle in frame["vehicles"]:
        truth = vehicle["groundTruth"]
        add(truth["collisions"])
        add(truth["coverage"]["collision"]["receipt"]["anomalies"])
        for source in truth["coverage"]["geometry"]["sources"]:
            if source["kind"] == "collision":
                add(source["observation"]["events"])
                add(source["observation"]["callbackReceipt"]["anomalies"])
    return rows


def main():
    observations_path = BROWSER / "visual-replay-observations.json"
    observations = read(observations_path)
    expected_runs = {item["runId"] for item in read(BROWSER / "three-run-ui-summary.json")}
    login = read(BASE / "operator-login-ui.json")["user"]
    assert login["role"] == "operator"
    protected, observed = {}, []
    output = {
        "contractVersion": "aw-hil.visual-playback-dom-independent-review/1",
        "reviewedAtUtc": datetime.now(timezone.utc).isoformat(),
        "mode": "Read-only captured actual browser DOM compared with immutable local archive bytes; no service, engine, account or browser operations.",
        "productionAccepted": False,
        "acceptanceBoundary": "Numeric DOM checks only. Screenshot viewing, actual interaction/stability records and the final visual acceptance are reported separately.",
        "observations": observed, "errors": [],
    }
    for captured in observations:
        run_id, index = captured["runId"], captured["index"]
        assert run_id in expected_runs
        directory = ARCHIVE / run_id
        frozen_path, seal_path = directory / "frozen.json", directory / "sealed.json"
        frozen, seal = read(frozen_path), read(seal_path)
        assert frozen["runId"] == seal["runId"] == run_id
        assert type(index) is int and 0 <= index < len(seal["frames"])
        ref = seal["frames"][index]
        frame_path = directory / "frames" / f'{ref["frameId"]:016d}.json'
        frame = read(frame_path)
        for path in (frozen_path, seal_path, frame_path):
            digest = file_sha(path)
            assert str(path) not in protected or protected[str(path)] == digest
            protected[str(path)] = digest
        assert file_sha(frame_path) == ref["sha256"]
        assert frame["runId"] == run_id and frame["frameId"] == ref["frameId"]
        expected_label = f'原始帧 {frame["frameId"]} · 仿真 {frame["simTimeSec"]:.6f} s · 世界 {frame["worldId"]}'
        assert captured["frameLabel"] == expected_label
        content = captured["text"]
        assert f"Run {run_id}" in content and object_sha(seal) in content
        assert seal["frozenSha256"] == object_sha(frozen) and seal["frozenSha256"] in content
        assert f'{index+1} / {len(seal["frames"])}' in content
        assert "非录像 / 非三维地图 · 不插值" in content and "仅冻结参与者OBB覆盖" in content
        if "本帧封存引用SHA" in content:
            assert ref["sha256"] in content
        boxes = boxes_from_frame(frame)
        assert len(captured["actors"]) == len(boxes)
        rendered_ids = set()
        max_polygon_error = 0.0
        for actor in captured["actors"]:
            actor_id, native_id = actor["label"].split(" · ")
            assert actor_id not in rendered_ids
            rendered_ids.add(actor_id)
            box = boxes[actor_id]
            assert int(native_id) == box["nativeActorId"]
            actual = [tuple(map(float, point.split(","))) for point in actor["polygon"].split()]
            expected = [(x, -y) for x, y in convex_hull(xy_corners(box))]
            assert len(actual) == len(expected)
            # Cyclic order is a rendering detail; every vertex must match exactly one native projected hull vertex.
            remaining = list(expected)
            for point in actual:
                nearest = min(range(len(remaining)), key=lambda i: math.dist(point, remaining[i]))
                error = math.dist(point, remaining.pop(nearest))
                assert error <= 1e-9, (actor_id, point, error)
                max_polygon_error = max(error, max_polygon_error)
            heading, c, axis, half = actor["heading"], box["center"], box["axes"][0], box["halfExtents"]
            for key, value in {"x1": c["x"], "y1": -c["y"], "x2": c["x"] + axis["x"]*half["x"],
                               "y2": -c["y"]-axis["y"]*half["x"]}.items():
                near(heading[key], value)
        assert rendered_ids == set(boxes)
        for vehicle in frame["vehicles"]:
            geometry = vehicle["groundTruth"]["coverage"]["geometry"]
            for pair in geometry["overlaps"]:
                assert f'{pair["sourceId"]} · 原生OBB{"重叠" if pair["overlap"] else "分离"} · signedGap {pair["signedGapM"]:.6f} m' in content
            if "本帧封存引用SHA" in content:
                # Open details: verify independently stored actor origin and native OBB dimensions.
                box = geometry["egoBox"]
                for part in (box["center"], box["halfExtents"]):
                    assert ", ".join(f'{part[key]:.6f}' for key in "xyz") in content
                ego = vehicle["groundTruth"]["ego"]
                assert ", ".join(f'{ego["position"][key]:.6f}' for key in "xyz") in content
                assert f'{ego["orientation"]["yaw"]:.6f} rad' in content
        checkpoint = frame.get("safetyVerdictCheckpoint")
        if checkpoint:
            assert checkpoint["final"] is False
            for vehicle in checkpoint["vehicles"]:
                assert f'{vehicle["vehicleId"]} · {vehicle["collisionVerdict"]} / {vehicle["evidenceStatus"]}' in content
                assert f'事件累计 {vehicle["observedEventCount"]} / 几何接触累计 {vehicle["geometryContactCount"]}' in content
                assert "final=false，非最终通过结论" in content
                assert bool(vehicle.get("transition")) == ("本帧判定转换" in content)
                assert all(reason in content for reason in vehicle["evidenceReasons"])
        displayed_events = []
        for event in event_rows(frame):
            delivery = event.get("channelDelivery", {})
            disposition = delivery.get("disposition")
            if disposition not in {"dropped", "late", "delivered"}:
                continue
            assert f'{disposition} · {event["sourceId"]} · 发生帧 {event["frameId"]}' in content
            if disposition == "dropped":
                assert "交付帧 未交付" in content and "诊断，非已交付正事件" in content
            else:
                assert f'交付帧 {delivery["receivedAtFrameId"]}' in content
            displayed_events.append({"sourceId": event["sourceId"], "eventFrameId": event["frameId"],
                                     "receivedAtFrameId": delivery.get("receivedAtFrameId"), "disposition": disposition})
        stability = captured.get("afterCapture")
        if stability:
            assert stability["index"] == index and stability["frameLabel"] == expected_label
            assert stability["playing"] is captured["playing"] is False
            elapsed = (datetime.fromisoformat(stability["at"]) - datetime.fromisoformat(captured["at"])).total_seconds()*1000
            near(elapsed, stability["elapsedMs"], 2)
            assert elapsed > 100
        screenshot = captured["screenshot"]
        assert screenshot["runId"] == run_id and screenshot["index"] == index
        assert screenshot["frameLabel"] == captured["frameLabel"]
        assert screenshot["platformRole"] == "operator" and screenshot["platformUserId"] == login["id"]
        screenshots = {key: {"path": screenshot[key], "sha256": file_sha(Path(screenshot[key]))}
                       for key in ("path", "panelPath")}
        dom_path = BROWSER / (screenshot["name"] + "-dom.json")
        assert read(dom_path) == captured
        observed.append({"name": screenshot["name"], "runId": run_id, "index": index,
                         "frameId": frame["frameId"], "frameSha256": ref["sha256"],
                         "sealSha256": object_sha(seal), "simTimeSec": frame["simTimeSec"],
                         "worldId": frame["worldId"], "actors": sorted(rendered_ids),
                         "nativePolygonAndHeadingMatched": True, "maxPolygonErrorM": max_polygon_error,
                         "checkpoint": checkpoint, "displayedEvents": displayed_events,
                         "pauseStability": stability, "screenshots": screenshots,
                         "domPath": str(dom_path.relative_to(ROOT)), "domSha256": file_sha(dom_path)})
    switch_path = BROWSER / "visual-run-switch.json"
    switch = read(switch_path)
    assert switch["fromRunId"] != switch["toRunId"] and {switch["fromRunId"], switch["toRunId"]} <= expected_runs
    assert switch["before"]["playing"] is True and switch["before"]["index"] >= 0
    assert switch["afterClear"] == {"playerCount": 0, "runId": switch["toRunId"]}
    restored = [row for row in observations if row["screenshot"]["name"] == "43-switch-zero-restored"]
    assert len(restored) == 1 and restored[0]["runId"] == switch["toRunId"] and restored[0]["index"] == 0
    assert restored[0]["afterCapture"]["elapsedMs"] > 100
    output["playingRunSwitch"] = {"record": switch, "path": str(switch_path.relative_to(ROOT)),
                                 "sha256": file_sha(switch_path), "oldPlaybackNotRestored": True}
    continuous_path = BROWSER / "continuous-playback-checks.json"
    network_path = BROWSER / "ui-network-evidence.json"
    network, continuous = read(network_path), read(continuous_path)
    assert len(continuous) == 3 and {row["start"]["runId"] for row in continuous} == expected_runs
    playback_review = []
    for check in continuous:
        start, end = check["start"], check["end"]
        run_id = start["runId"]
        directory = ARCHIVE / run_id
        seal = read(directory / "sealed.json")
        count = len(seal["frames"])
        expected_offsets = list(range(0, count, 8))
        assert check["expectedFrameCount"] == count and check["offsets"] == expected_offsets
        assert start["index"] == 0 and end["index"] == count-1 and end["playing"] is False
        # Page0 is loaded immediately before the explicit click-Play trace boundary.
        first_trace = start["traceStart"]-1
        pages = network[first_trace:first_trace+len(expected_offsets)]
        assert len(pages) == len(expected_offsets)
        frames_checked = 0
        for offset, exchange in zip(expected_offsets, pages):
            assert exchange["method"] == "GET" and exchange["status"] == 200
            assert exchange["path"] == f"/api/v1/exam/runs/{run_id}/archive/frames"
            page = exchange["response"]["data"]
            assert page["contractVersion"] == "aw-hil.exam-archive-page/1"
            assert page["runId"] == run_id and page["sealSha256"] == object_sha(seal)
            assert page["productionAccepted"] is False and page["offset"] == offset and page["frameCount"] == count
            next_offset = min(count, offset+8)
            assert page["nextOffset"] == next_offset and page["done"] is (next_offset == count)
            assert len(page["timeline"]) == next_offset-offset
            for ref, archived_frame in zip(seal["frames"][offset:next_offset], page["timeline"]):
                path = directory / "frames" / f'{ref["frameId"]:016d}.json'
                assert file_sha(path) == ref["sha256"] and read(path) == archived_frame
                protected[str(path)] = file_sha(path)
                frames_checked += 1
        assert frames_checked == count
        elapsed = (datetime.fromisoformat(end["at"]) - datetime.fromisoformat(start["at"])).total_seconds()*1000
        sim_duration = (count-1)*seal["result"]["determinismEvidence"]["clock"]["fixedDeltaSeconds"]*1000
        assert elapsed >= sim_duration
        playback_review.append({"runId": run_id, "offsets": expected_offsets, "pageCount": len(pages),
                                "framesMatchedByteShaAndContent": frames_checked, "startIndex": 0,
                                "endIndex": count-1, "automaticallyPaused": True,
                                "elapsedMs": round(elapsed), "nativeSimDurationMs": round(sim_duration)})
    output["continuousPlayback"] = playback_review
    output["continuousPlaybackEvidence"] = {"path": str(continuous_path.relative_to(ROOT)),
                                           "sha256": file_sha(continuous_path),
                                           "networkPath": str(network_path.relative_to(ROOT)),
                                           "networkSha256": file_sha(network_path)}
    stage_one = read(BASE / "operator-three-run-independent-review.json")
    stage_one_hashes = {path: digest for run in stage_one["runs"]
                        for path, digest in run["physicalFileSha256"].items()}
    assert all(file_sha(ROOT / path) == digest for path, digest in stage_one_hashes.items())
    output["stageOnePhysicalEvidenceUnchanged"] = {"fileCount": len(stage_one_hashes),
                                                 "allSha256Match": True}
    images = sorted(BROWSER.glob("*.png"))
    output["screenshotFiles"] = [{"path": str(path.relative_to(ROOT)), "sha256": file_sha(path)} for path in images]
    assert all(file_sha(Path(path)) == digest for path, digest in protected.items())
    output["immutableEvidenceUnchanged"] = True
    output["immutableEvidenceSha256"] = {str(Path(path).relative_to(ROOT)): digest for path, digest in protected.items()}
    output["observationCount"] = len(observed)
    output["runCount"] = len({row["runId"] for row in observed})
    output["result"] = "captured-dom-matches-sealed-native-frames"
    output["observationsFileSha256"] = file_sha(observations_path)
    (BASE / "visual-playback-dom-review.json").write_text(json.dumps(output, indent=2, ensure_ascii=False), encoding="utf8")
    print(json.dumps({key: output[key] for key in ("result", "observationCount", "runCount", "immutableEvidenceUnchanged")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
