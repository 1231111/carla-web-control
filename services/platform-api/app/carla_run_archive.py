"""Durable partial replay built from authenticated, confirmed CARLA receipts."""
from __future__ import annotations

import copy
import json
import logging
import math
import uuid
from functools import partial
from itertools import chain
from pathlib import Path

from . import checkpoint_timing, replay_store
from .carla_adapter import carla_to_sim_xy, carla_yaw_to_sim_deg
from .carla_collision_evidence import project_collision_evidence, valid_collision_sensor_id, validate_collision_evidence
from .carla_raw_sensors import RAW_SENSOR_ERRORS, raw_sensor_coverage, raw_sensor_samples, validate_raw_sensor_summary
from .sensor_rest_contract import is_sensor_rest, sensor_rest_sensors, validate_sensor_rest_step

logger = logging.getLogger(__name__)
FRAME_SCHEMA = "aw-hil.carla-run-frame/1"
MAX_FRAMES = 3600
EGO_FIELDS = {"actorId", "x", "y", "z", "pitch", "yaw", "roll", "vx", "vy", "vz",
              "ax", "ay", "az", "wx", "wy", "wz"}
FRAME_FIELDS = {"schemaVersion", "frame", "simulationTime", "wallStepMs", "ego", "control"}
MAX_JSON_BYTES = 65536
# Apply the same size limit at commit and recovery. Public replay files stream.
write_replay_json = partial(replay_store.write_replay_json, max_bytes=MAX_JSON_BYTES)


def _number(value):
    return type(value) in (int, float) and -2**53 < value < 2**53 and math.isfinite(value)


def _uuid(value):
    if type(value) is not str or str(uuid.UUID(value)) != value:
        raise ValueError("CARLA archive requires a canonical execution ID")
    return value


def _read(path):
    with path.open("rb") as stream:
        encoded = stream.read(MAX_JSON_BYTES + 1)
    if len(encoded) > MAX_JSON_BYTES:
        raise ValueError("CARLA replay evidence exceeds the storage limit")
    value = json.loads(encoded)
    if not isinstance(value, dict):
        raise ValueError("CARLA replay evidence must be an object")
    return value


def _clock(value):
    frame, stamp = value["frame"], value["simulationTime"]
    if type(frame) is not int or not 0 <= frame < 2**53 or not _number(stamp) or stamp < 0:
        raise ValueError("CARLA replay frame has an invalid native clock")
    return {"frame": frame, "simulationTime": stamp}


def validate_recorded_frame(value, clock, actor_id):
    if (not isinstance(value, dict) or set(value) != FRAME_FIELDS
            or value["schemaVersion"] != FRAME_SCHEMA or _clock(value) != clock
            or not _number(value["wallStepMs"]) or value["wallStepMs"] < 0):
        raise ValueError("CARLA frame evidence differs from confirmed receipt")
    ego = value["ego"]
    if ego is not None and (not isinstance(ego, dict) or set(ego) != EGO_FIELDS
            or type(ego["actorId"]) is not int or ego["actorId"] != actor_id
            or not all(_number(ego[field]) for field in EGO_FIELDS - {"actorId"})):
        raise ValueError("CARLA frame evidence has invalid or mismatched ego telemetry")
    control = value["control"]
    if control is not None and (not isinstance(control, dict)
            or set(control) != {"source", "throttle", "steer", "brake"}
            or control["source"] not in ("algorithm", "external")
            or any(not _number(control[k]) or not low <= control[k] <= 1
                   for k, low in (("throttle", 0), ("brake", 0), ("steer", -1)))):
        raise ValueError("CARLA frame evidence has invalid issued control")


def _frame_view(row, start):
    measurement = row["recordedFrame"]
    ego = measurement["ego"]
    control = measurement["control"] or {}
    x, y = carla_to_sim_xy(ego["x"], ego["y"])
    yaw = math.radians(ego["yaw"])
    pitch = math.radians(ego["pitch"])
    fx, fy, fz = math.cos(pitch) * math.cos(yaw), math.cos(pitch) * math.sin(yaw), math.sin(pitch)
    frame = {
        "frameId": measurement["frame"],
        "simTime": round(measurement["simulationTime"] - start["simulationTime"], 9),
        "ego": {
            "x": x, "y": y, "yaw": carla_yaw_to_sim_deg(ego["yaw"]),
            "speed": ego["vx"] * math.cos(yaw) + ego["vy"] * math.sin(yaw),
            "accel": ego["ax"] * fx + ego["ay"] * fy + ego["az"] * fz,
            "steer": control.get("steer"), "throttle": control.get("throttle"),
            "brake": control.get("brake"), "gear": None,
        },
        "npcs": [], "participants": [],
        "trafficLight": {"phase": None, "timeInPhase": None},
        "collisions": None, "nearMisses": None, "environment": {},
        "recordedFrame": measurement, "commandId": row["commandId"],
    }
    if "algorithmStep" in row:
        frame["algorithmStep"] = row["algorithmStep"]
    return frame


def _gaps(frames, start, end):
    previous_id, previous_time = start["frame"], 0.
    duration = round(end["simulationTime"] - start["simulationTime"], 9)
    gaps = []
    clocks = ((frame["frameId"], frame["simTime"]) for frame in frames)
    for frame_id, sim_time in chain(clocks, [(end["frame"] + 1, duration)]):
        if frame_id > previous_id + 1:
            gaps.append({"fromFrameId": previous_id + 1, "toFrameId": frame_id - 1,
                         "fromSimTime": previous_time, "toSimTime": sim_time})
        previous_id, previous_time = frame_id, sim_time
    return gaps


class CarlaRunArchive:
    """Checkpoint separately from public replays until a confirmed stop."""

    def __init__(self, store, record, start_result):
        self.store = store
        self.run_id = _uuid(record["runId"])
        self.directory = store.directory / ".carla-pending" / self.run_id
        binding = record["executionBinding"]
        scenario = binding["scene"].get("snapshot") or {}
        self.header = {
            "runId": self.run_id, "recordId": _uuid(record["id"]),
            "scenarioId": record.get("scenarioId"), "scenarioName": record.get("scenarioName"),
            "version": record.get("version"), "snapshotHash": record.get("snapshotHash"),
            "scenarioVersionId": binding["scene"]["versionId"],
            "egoBlueprint": (scenario.get("ego") or {}).get("typeId"),
            "algorithmVersionId": binding["algorithm"]["reference"],
            "algorithmSnapshotHash": binding["algorithm"]["snapshotHash"],
            "gateway": copy.deepcopy(binding["gateway"]), "start": _clock(start_result),
        }
        if is_sensor_rest(binding["algorithm"].get("snapshot")):
            self.header["sensorAlgorithmKinds"] = list(binding["algorithm"]["snapshot"]["params"]["sensors"])
        if valid_collision_sensor_id(start_result.get("collisionSensorId")):
            self.header["collisionSensorId"] = start_result["collisionSensorId"]
        self.last_step = self.header["start"]
        self.frames_written = 0
        self.truncated = False

    def append(self, receipt, *, include_algorithm_step=True):
        checkpoint_timing.mark("workerQueue")
        if (receipt.get("status") != "succeeded" or receipt.get("runId") != self.run_id
                or receipt.get("runRecordId") != self.header["recordId"]):
            raise ValueError("CARLA archive receipt refers to a different Run")
        result = receipt["result"]
        last_step = _clock(result)
        if (last_step["frame"] < self.last_step["frame"]
                or last_step["simulationTime"] < self.last_step["simulationTime"]
                or (last_step["frame"] == self.last_step["frame"]) !=
                (last_step["simulationTime"] == self.last_step["simulationTime"])):
            raise ValueError("CARLA recording step rewound the native clock")
        previous = self.last_step
        self.last_step = last_step
        value = result.get("recordedFrame")
        if value is None:
            return
        frame_id = last_step["frame"]
        validate_recorded_frame(value, last_step, self.header["gateway"]["source"]["egoId"])
        if self.last_step["frame"] <= self.header["start"]["frame"]:
            raise ValueError("CARLA recording step did not advance beyond the start frame")
        row = {"commandId": _uuid(receipt["commandId"]), "recordedFrame": value}
        algorithm_step = result.get("algorithmStep") if include_algorithm_step else None
        configured_sensors = self.header.get("sensorAlgorithmKinds")
        if configured_sensors is not None and not _valid_sensor_step(algorithm_step, value, self.header, previous):
            algorithm_step = None
        # Preserve validated native algorithm receipts, without requiring them
        # for normal external controls.
        if isinstance(algorithm_step, dict):
            encoded = json.dumps(algorithm_step, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
            if len(encoded) <= MAX_JSON_BYTES // 2:
                row["algorithmStep"] = algorithm_step
        frame_path = self.directory / f"frame-{frame_id:016d}.json"
        if frame_path.exists():
            if _read(frame_path) != row:
                raise ValueError("conflicting CARLA evidence for an already recorded frame")
            return
        if self.frames_written >= MAX_FRAMES:
            self.truncated = True
            return
        manifest = self.directory / "manifest.json"
        checkpoint_timing.mark("archivePreparation")
        if not self.frames_written:
            if manifest.exists():
                if _read(manifest) != self.header:
                    raise ValueError("CARLA recording manifest does not match bound run")
            else:
                write_replay_json(manifest, self.header)
        write_replay_json(frame_path, row)
        self.frames_written += 1
        checkpoint_timing.mark("appendComplete")

    def finish(self, terminal_reason, created_at, *, raw_sensor_archive=None, raw_sensor_archive_error=None,
               collision_evidence=None):
        manifest = self.directory / "manifest.json"
        if not manifest.exists() and self.frames_written:
            archive = self.store.load(self.run_id)
            _verify_existing_archive(archive, self.header)
            return archive
        marker = self.directory / "stop.json"
        if not marker.exists():
            terminal = {"end": self.last_step, "truncated": self.truncated,
                        "terminalReason": terminal_reason, "createdAt": created_at}
            if raw_sensor_archive_error in RAW_SENSOR_ERRORS:
                terminal["rawSensorArchiveError"] = raw_sensor_archive_error
            if raw_sensor_archive is not None:
                try:
                    terminal["rawSensorArchive"] = _validated_raw_summary(raw_sensor_archive, self.header, self.last_step)
                except (ValueError, TypeError, KeyError):
                    logger.warning("Invalid CARLA raw-sensor summary for run %s", self.run_id, exc_info=True)
                    terminal["rawSensorArchiveError"] = "invalid_summary"
            if collision_evidence is not None:
                try:
                    terminal["collisionEvidence"] = validate_collision_evidence(collision_evidence, self.header, self.last_step)
                except (ValueError, TypeError, KeyError):
                    logger.warning("Invalid CARLA collision summary for run %s", self.run_id, exc_info=True)
                    terminal["collisionEvidenceError"] = "invalid_summary"
            elif "collisionSensorId" in self.header:
                terminal["collisionEvidenceError"] = "missing_summary"
            if not self.frames_written and not ({"rawSensorArchive", "rawSensorArchiveError", "collisionEvidence",
                                                 "collisionEvidenceError"} & terminal.keys()):
                return None
            if not manifest.exists():
                try:
                    archive = self.store.load(self.run_id)
                except FileNotFoundError:
                    write_replay_json(manifest, self.header)
                else:
                    _verify_existing_archive(archive, self.header)
                    return archive
            write_replay_json(marker, terminal)
        return _publish(self.store, self.directory)


def _validated_raw_summary(summary, header, end):
    return validate_raw_sensor_summary(summary, run_id=header["runId"], record_id=header["recordId"],
        gateway=header["gateway"], start_frame=header["start"]["frame"], end_frame=end["frame"])


def _valid_sensor_step(step, measurement, header, previous):
    try:
        kinds = header["sensorAlgorithmKinds"]
        sensors = sensor_rest_sensors(header["gateway"], kinds)
        if not kinds or set(sensors) != set(kinds):
            return None
        first_frame = measurement["frame"] == header["start"]["frame"] + 1
        input_clock = header["start"] if first_frame else previous if previous["frame"] + 1 == measurement["frame"] else None
        return validate_sensor_rest_step(step, measurement, sensors,
            first_frame=first_frame, input_clock=input_clock)
    except (ValueError, TypeError, KeyError):
        return None


def _verify_existing_archive(archive, header):
    recording = archive.get("recording") or {}
    collision = recording.get("collisionEvidence")
    if (recording.get("schemaVersion") != FRAME_SCHEMA or archive.get("recordId") != header["recordId"]
            or recording.get("gateway") != header["gateway"]
            or collision is not None and (not isinstance(collision, dict)
                or collision.get("sensorId") != header.get("collisionSensorId"))):
        raise ValueError("CARLA journal conflicts with existing archive")


def _publish(store, directory: Path):
    header = _read(directory / "manifest.json")
    run_id = _uuid(header["runId"])
    if run_id != directory.name:
        raise ValueError("CARLA journal directory does not match its execution ID")
    terminal = _read(directory / "stop.json")
    start, end = _clock(header["start"]), _clock(terminal["end"])
    expected = end["frame"] - start["frame"]
    duration = round(end["simulationTime"] - start["simulationTime"], 9)
    raw_summary = None
    raw_error = terminal.get("rawSensorArchiveError")
    if raw_error not in (*RAW_SENSOR_ERRORS, "invalid_summary"):
        raw_error = None
    if "rawSensorArchive" in terminal:
        try:
            raw_summary = _validated_raw_summary(terminal["rawSensorArchive"], header, end)
        except (ValueError, TypeError, KeyError):
            logger.warning("Invalid recovered CARLA raw-sensor summary for run %s", run_id, exc_info=True)
            raw_error = "invalid_summary"
    collision_summary = None
    collision_error = terminal.get("collisionEvidenceError")
    if collision_error not in ("invalid_summary", "missing_summary"):
        collision_error = None
    if "collisionEvidence" in terminal:
        try:
            collision_summary = validate_collision_evidence(terminal["collisionEvidence"], header, end)
        except (ValueError, TypeError, KeyError):
            logger.warning("Invalid recovered CARLA collision summary for run %s", run_id, exc_info=True)
            collision_error = "invalid_summary"
    has_summary = raw_summary is not None or raw_error or collision_summary is not None or collision_error
    if not (expected > 0 and duration > 0 or has_summary and start == end):
        raise ValueError("CARLA archive requires an advancing owned step clock")
    try:
        archive = store.load(run_id)
    except FileNotFoundError:
        archive = None
    if archive is not None:
        _verify_existing_archive(archive, header)
    else:
        frame_paths = sorted(directory.glob("frame-*.json"))
        if len(frame_paths) > MAX_FRAMES:
            raise ValueError("CARLA journal exceeded the number of allowed frames")
        frames, unrenderable, previous = [], [], start
        clocks = {}
        collision_frames = {event["frame"] for event in collision_summary["events"]} if collision_summary else set()
        control_frames = 0
        sensor_algorithm = ({"primingFrames": 0, "appliedFrames": 0, "safeStopFrames": 0, "missingFrames": expected}
                            if "sensorAlgorithmKinds" in header else None)
        for path in frame_paths:
            row = _read(path)
            measurement = row["recordedFrame"]
            clock = _clock(measurement)
            validate_recorded_frame(measurement, clock, header["gateway"]["source"]["egoId"])
            _uuid(row["commandId"])
            if (clock["frame"] <= previous["frame"] or clock["frame"] > end["frame"]
                    or clock["simulationTime"] <= previous["simulationTime"]
                    or clock["simulationTime"] > end["simulationTime"]):
                raise ValueError("CARLA journal frame order or stop boundary is invalid")
            control_frames += measurement["control"] is not None
            if clock["frame"] in collision_frames:
                clocks[clock["frame"]] = clock["simulationTime"]
            if sensor_algorithm is not None:
                state = _valid_sensor_step(row.get("algorithmStep"), measurement, header, previous)
                if state is not None:
                    key = {"priming": "primingFrames", "applied": "appliedFrames", "safe-stop": "safeStopFrames"}[state["state"]]
                    sensor_algorithm[key] += 1
                    sensor_algorithm["missingFrames"] -= 1
                else:
                    row.pop("algorithmStep", None)
            previous = clock
            if measurement["ego"] is None:
                unrenderable.append(row)
            else:
                frames.append(_frame_view(row, start))
        archive = {key: header.get(key) for key in (
            "runId", "recordId", "scenarioId", "scenarioName", "version", "snapshotHash")}
        archive.update(
            formatVersion=replay_store.REPLAY_FILE_FORMAT_VERSION, engine="carla", terminalState="STOPPED",
            terminalReason=terminal["terminalReason"], sampleRateHz=round(expected / duration, 3) if duration else 0,
            frameCount=len(frames), durationSec=duration, truncated=terminal["truncated"],
            gaps=_gaps(frames, start, end), events=[], frames=frames, createdAt=terminal["createdAt"],
            recording={
                "schemaVersion": FRAME_SCHEMA, "source": "carla-gateway",
                "scenarioVersionId": header["scenarioVersionId"],
                "egoBlueprint": header.get("egoBlueprint"),
                "algorithmVersionId": header["algorithmVersionId"],
                "algorithmSnapshotHash": header["algorithmSnapshotHash"],
                "gateway": header["gateway"], "start": start, "end": end,
                "observedFrames": len(frame_paths), "expectedFrames": expected,
                "issuedControlFrames": control_frames,
                "missingEgoFrames": len(unrenderable), "rawSensors": False,
                "collisionEvents": False, "participants": False,
            },
            unrenderableFrames=unrenderable,
        )
        recording = archive["recording"]
        if collision_summary is not None:
            collision, events = project_collision_evidence(collision_summary, clocks, start)
            recording["collisionEvidence"] = collision
            recording["collisionEvents"] = bool(events)
            archive["events"] = events
        if collision_error:
            recording["collisionEvidenceError"] = collision_error
        if sensor_algorithm is not None:
            recording["sensorAlgorithmCoverage"] = sensor_algorithm
        if raw_summary is not None:
            recording["rawSensorArchive"] = raw_summary
            recording["rawSensors"] = raw_sensor_samples(recording) > 0
        if raw_error:
            recording["rawSensorArchiveError"] = raw_error
        if raw_summary is not None or raw_error:
            recording["rawSensorCoverage"] = raw_sensor_coverage(recording)
        store.save(archive)
    # The published file is already committed. A cleanup error doesn't
    # reverse that fact; the marker permits retry on the next startup.
    try:
        for path in directory.glob("frame-*.json"):
            path.unlink()
        (directory / "stop.json").unlink()
        (directory / "manifest.json").unlink()
        directory.rmdir()
    except OSError:
        logger.warning("CARLA journal remains after replay publication for %s", run_id, exc_info=True)
    return archive


def recover_carla_archives(store):
    """Publish durable stop markers left by a previous platform process."""
    for marker in (store.directory / ".carla-pending").glob("*/stop.json"):
        try:
            _publish(store, marker.parent)
        except (OSError, ValueError, KeyError, TypeError):
            logger.warning("Could not recover CARLA journal %s", marker.parent.name, exc_info=True)
