"""Durable partial replay built from authenticated, confirmed CARLA receipts."""
from __future__ import annotations

import copy
import json
import logging
import math
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from itertools import chain
from pathlib import Path

from modules.simulation.api.ports import checkpoint_timing
from modules.data_storage.modules.replay.infrastructure import replay_store
from modules.platform.modules.tasks.contracts import simulation_snapshot
from modules.simulation.api.ports import dynamics_evidence as _port_simulation_dynamics_evidence
validate_receipts = _port_simulation_dynamics_evidence.validate_receipts
from modules.simulation.api.ports import sensor_fault_evidence as _port_simulation_sensor_fault_evidence
bound_fault_plan = _port_simulation_sensor_fault_evidence.bound_fault_plan
fault_coverage = _port_simulation_sensor_fault_evidence.fault_coverage
from modules.simulation.api.ports import run_traffic as _port_simulation_run_traffic
bound_traffic_plan = _port_simulation_run_traffic.bound_traffic_plan
participant_view = _port_simulation_run_traffic.participant_view
traffic_coverage = _port_simulation_run_traffic.traffic_coverage
validate_cleanup = _port_simulation_run_traffic.validate_cleanup
validate_frame = _port_simulation_run_traffic.validate_frame
validate_preparation = _port_simulation_run_traffic.validate_preparation
from modules.data_storage.modules.data_center.api.ports import carla_wal as _port_data_center_carla_wal
FrameWal = _port_data_center_carla_wal.FrameWal
read_wal = _port_data_center_carla_wal.read_wal
from modules.simulation.modules.live_engine.api.ports import emergency_stop
from modules.simulation.modules.live_engine.api.ports import carla_adapter as _port_live_engine_carla_adapter
carla_to_sim_xy = _port_live_engine_carla_adapter.carla_to_sim_xy
carla_yaw_to_sim_deg = _port_live_engine_carla_adapter.carla_yaw_to_sim_deg
from modules.simulation.api.ports import carla_collision_evidence as _port_simulation_carla_collision_evidence
native_collision_count = _port_simulation_carla_collision_evidence.native_collision_count
project_collision_evidence = _port_simulation_carla_collision_evidence.project_collision_evidence
valid_collision_sensor_id = _port_simulation_carla_collision_evidence.valid_collision_sensor_id
validate_collision_evidence = _port_simulation_carla_collision_evidence.validate_collision_evidence
from modules.data_storage.modules.data_center.contracts.carla_raw_sensors import RAW_SENSOR_ERRORS, raw_sensor_coverage, raw_sensor_samples, validate_raw_sensor_summary
from modules.algorithm_center.api.ports import sensor_rest_contract as _port_algorithm_center_sensor_rest_contract
is_sensor_rest = _port_algorithm_center_sensor_rest_contract.is_sensor_rest
sensor_rest_sensors = _port_algorithm_center_sensor_rest_contract.sensor_rest_sensors
validate_sensor_rest_step = _port_algorithm_center_sensor_rest_contract.validate_sensor_rest_step

logger = logging.getLogger("app.carla_run_archive")
FRAME_SCHEMA = "aw-hil.carla-run-frame/1"
MAX_FRAMES = 3600
EGO_FIELDS = {"actorId", "x", "y", "z", "pitch", "yaw", "roll", "vx", "vy", "vz",
              "ax", "ay", "az", "wx", "wy", "wz"}
FRAME_FIELDS = {"schemaVersion", "frame", "simulationTime", "wallStepMs", "ego", "control"}
MAX_JSON_BYTES = 65536
SNAPSHOT_FILE = "simulation-snapshot.json"
WAL_MODE = "realtime-wal"
# Read only sealed frame files. Keep no more than this many reads outstanding
# even during recovery of a 3600-frame journal.
_READERS = 8
_READ_WINDOW = 32
_SENSOR_COUNTS = {"priming": "primingFrames", "applied": "appliedFrames", "safe-stop": "safeStopFrames"}


def write_replay_json(path: Path, payload: dict) -> None:
    # Only a manifest can start a journal. Opening the same-directory temp file
    # for a frame or stop marker must fail if the bound directory disappeared.
    replay_store.write_replay_json(path, payload, max_bytes=MAX_JSON_BYTES, create_parent=path.name == "manifest.json")


def _number(value):
    return type(value) in (int, float) and -2**53 < value < 2**53 and math.isfinite(value)


def _uuid(value):
    if type(value) is not str or str(uuid.UUID(value)) != value:
        raise ValueError("CARLA archive requires a canonical execution ID")
    return value


def _read(path, limit=MAX_JSON_BYTES):
    with path.open("rb") as stream:
        encoded = stream.read(limit + 1)
    if len(encoded) > limit:
        raise ValueError("CARLA replay evidence exceeds the storage limit")
    value = json.loads(encoded)
    if not isinstance(value, dict):
        raise ValueError("CARLA replay evidence must be an object")
    return value


def _read_simulation_snapshot(directory, header):
    path = directory / SNAPSHOT_FILE
    if "simulationSnapshotHash" not in header:
        if path.exists() or {"sensorFaultPlan", "trafficPlanHash", "trafficPreparation"}.intersection(header):
            raise ValueError("unbound CARLA simulation snapshot")
        return None
    snapshot = _read(path, simulation_snapshot.MAX_BYTES)
    simulation_snapshot.verify_link(snapshot, header["simulationSnapshotHash"], header["scenarioId"],
        header["scenarioVersionId"], header["snapshotHash"], header["algorithmVersionId"],
        header["algorithmSnapshotHash"], header["gateway"], authoring_evidence=header.get("authoringEvidence"))
    execution = snapshot["components"]["execution"]["value"]
    if execution.get("authoringPlan") is not None:
        from modules.platform.modules.tasks.api.ports import authoring_execution as _port_tasks_authoring_execution
        verify_identity_evidence = _port_tasks_authoring_execution.verify_identity_evidence
        verify_identity_evidence(execution["authoringPlan"], header["gateway"], header.get("authoringEvidence") or {},
                                 record_id=header["recordId"], run_id=header["runId"])
    if bound_fault_plan(snapshot) != header.get("sensorFaultPlan"):
        raise ValueError("sensor fault journal plan differs from the frozen snapshot")
    _validate_traffic_header(snapshot, header)
    return snapshot


def _validate_traffic_header(snapshot, header):
    plan = bound_traffic_plan(snapshot)
    if plan is not None:
        if header.get("trafficPlanHash") != snapshot["components"]["traffic"]["sha256"]:
            raise ValueError("traffic plan hash differs from the frozen snapshot")
        prep = header.get("trafficPreparation") or {}
        validate_preparation(plan, prep, header["start"]["frame"],
                             header["gateway"]["source"]["egoId"],
                             header["start"]["frame"] - prep.get("frame", header["start"]["frame"]))
    elif {"trafficPreparation", "trafficPlanHash"}.intersection(header):
        raise ValueError("unbound native traffic preparation")
    return plan


def _verify_authoring_terminal(snapshot, header, evidence):
    plan = (((snapshot or {}).get("components") or {}).get("execution", {}).get("value") or {}).get("authoringPlan")
    if plan is None:
        if evidence is not None or "authoringEvidence" in header:
            raise ValueError("unbound authoring execution evidence")
        return None
    from modules.platform.modules.tasks.api.ports import authoring_execution as _port_tasks_authoring_execution
    verify_cleanup_evidence = _port_tasks_authoring_execution.verify_cleanup_evidence
    if not isinstance(evidence, dict) or any(evidence.get(key) != item for key, item in header["authoringEvidence"].items()):
        raise ValueError("authoring cleanup changed the original preparation proof")
    verify_cleanup_evidence(plan, evidence)
    return plan


def _verify_authoring_frame(snapshot, header, row, clock, previous_grip=None):
    plan = (((snapshot or {}).get("components") or {}).get("execution", {}).get("value") or {}).get("authoringPlan")
    if plan is not None:
        from modules.platform.modules.tasks.api.ports import authoring_execution as _port_tasks_authoring_execution
        validate_authoring_frame = _port_tasks_authoring_execution.validate_frame
        validate_authoring_frame(plan, header["authoringEvidence"]["authoringPreparation"], row.get("authoringFrame"),
            frame=clock["frame"], seconds=clock["simulationTime"], step=clock["frame"] - header["start"]["frame"],
            previous_grip=previous_grip, run_id=header["runId"])
    elif "authoringFrame" in row:
        raise ValueError("unbound authoring frame in replay")


def _read_frames(paths):
    """Overlap file opens, retaining the native frame order for all checks."""
    if len(paths) < _READERS:
        yield from map(_read, paths)
        return
    with ThreadPoolExecutor(max_workers=_READERS, thread_name_prefix="carla-replay-read") as pool:
        for offset in range(0, len(paths), _READ_WINDOW):
            try:
                rows = pool.map(_read, paths[offset:offset + _READ_WINDOW])
            except RuntimeError as exc:
                # A failed reader start must preserve the journal and stop marker.
                raise OSError("CARLA replay read worker unavailable") from exc
            yield from rows


def _journal_rows(paths, wal_rows):
    if wal_rows is not None:
        yield from wal_rows
        return
    with closing(_read_frames(paths)) as rows:
        for path, row in zip(paths, rows, strict=True):
            if path.name != f"frame-{_clock(row['recordedFrame'])['frame']:016d}.json":
                raise ValueError("CARLA journal filename differs from native frame")
            yield row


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


# Same low-speed exclusion as the isolated dynamics bench. This is a numeric
# conditioning threshold, never a customer acceptance limit.
ANGLE_REFERENCE = {
    "referencePoint": "carla-actor-origin-estimate",
    "minimumAbsLongitudinalMps": 1.0,
    "centerOfMassSideslipDeg": None,
    "centerOfMassMissingReason": "actor-velocity-reference-unverified",
}


def body_velocity_angle(measurement, clock, actor_id):
    """Project the ActorSnapshot velocity into the CARLA body plane, right positive.

    The velocity reference point has not been verified against the vehicle's
    physical centre of mass. No COM offset or angular correction is inferred.
    """
    result = {**ANGLE_REFERENCE, "frame": None, "simulationTime": None, "status": "missing",
              "angleDeg": None, "longitudinalMps": None, "lateralMps": None}
    try:
        expected = _clock(clock)
        result.update(expected)
        if measurement is None:
            return result
        if type(actor_id) is not int or actor_id < 0:
            raise ValueError("missing native ego identity")
        validate_recorded_frame(measurement, expected, actor_id)
    except (KeyError, TypeError, ValueError):
        result["status"] = "invalid"
        return result
    ego = measurement["ego"]
    if ego is None:
        return result
    # Columns X and Y of CARLA Rotation::GetMatrix. Include pitch and roll,
    # including the negative z component of the positive-right unit vector.
    pitch, yaw, roll = (math.radians(ego[key]) for key in ("pitch", "yaw", "roll"))
    cp, sp, cy, sy, cr, sr = (math.cos(pitch), math.sin(pitch), math.cos(yaw),
                              math.sin(yaw), math.cos(roll), math.sin(roll))
    vx, vy, vz = ego["vx"], ego["vy"], ego["vz"]
    longitudinal = vx * cp * cy + vy * cp * sy + vz * sp
    lateral = vx * (cy * sp * sr - sy * cr) + vy * (sy * sp * sr + cy * cr) - vz * cp * sr
    # Suppress floating-point sign noise on axial travel, especially atan2(±0,-x).
    if abs(lateral) < 1e-12:
        lateral = 0.0
    result.update(longitudinalMps=longitudinal, lateralMps=lateral)
    if math.hypot(vx, vy, vz) <= 1e-6:
        result["status"] = "stationary"
    elif abs(longitudinal) < result["minimumAbsLongitudinalMps"]:
        result["status"] = "low-longitudinal"
    else:
        result["status"] = "forward" if longitudinal > 0 else "reverse"
        result["angleDeg"] = math.degrees(math.atan2(lateral, longitudinal))
    return result


def replay_velocity_angles(replay, rows):
    """Side-by-side page values, leaving archived frame bytes and their digests unchanged."""
    recording = replay.get("recording") or {}
    try:
        if recording.get("source") != "carla-gateway" or recording.get("schemaVersion") != FRAME_SCHEMA:
            raise ValueError("not a native replay")
        start, end = _clock(recording["start"]), _clock(recording["end"])
        actor_id = recording["gateway"]["source"]["egoId"]
    except (KeyError, TypeError, ValueError, AttributeError):
        return [body_velocity_angle(None, None, None) for _ in rows]
    angles = []
    for row in rows:
        try:
            measurement = row.get("recordedFrame")
            frame = row["frameId"]
            if (type(frame) is not int or not start["frame"] < frame <= end["frame"]
                    or not _number(row["simTime"])):
                raise ValueError("unbound frame")
            if measurement is None:
                # No native timestamp can be reconstructed from the rounded display time.
                angles.append({**body_velocity_angle(None, None, None), "status": "missing", "frame": frame})
                continue
            stamp = measurement["simulationTime"]
            if (not _number(stamp) or not start["simulationTime"] < stamp <= end["simulationTime"]
                    or round(stamp - start["simulationTime"], 9) != row["simTime"]):
                raise ValueError("replay clock differs from native clock")
            angles.append(body_velocity_angle(measurement, {"frame": frame, "simulationTime": stamp}, actor_id))
        except (KeyError, TypeError, ValueError, AttributeError):
            angles.append(body_velocity_angle(None, None, None))
    return angles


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
    if "trafficFrame" in row:
        frame["trafficFrame"] = row["trafficFrame"]
        frame["participants"] = participant_view(row["trafficFrame"])
    if "authoringFrame" in row:
        frame["authoringFrame"] = row["authoringFrame"]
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
        from modules.platform.modules.tasks.api.ports import authoring_execution as _port_tasks_authoring_execution
        active_identity = _port_tasks_authoring_execution.active_identity
        record_evidence = _port_tasks_authoring_execution.record_evidence
        self.header = {
            "runId": self.run_id, "recordId": _uuid(record["id"]),
            "scenarioId": record.get("scenarioId"), "scenarioName": record.get("scenarioName"),
            "version": record.get("version"), "snapshotHash": record.get("snapshotHash"),
            "scenarioVersionId": binding["scene"]["versionId"],
            "egoBlueprint": (scenario.get("ego") or {}).get("typeId"),
            "algorithmVersionId": binding["algorithm"]["reference"],
            "algorithmSnapshotHash": binding["algorithm"]["snapshotHash"],
            "gateway": active_identity(record), "start": _clock(start_result),
        }
        if binding.get("authoringPlan") is not None:
            self.header["authoringEvidence"] = record_evidence(record)
            self.header["egoBlueprint"] = next(actor["blueprintId"] for actor in binding["authoringPlan"]["document"]["actors"]
                                                if actor["role"] == "ego")
        self.snapshot = None
        self._snapshot_saved = False
        if "simulationSnapshot" in record or "simulationSnapshotHash" in binding:
            simulation_snapshot.verify_run(record)
            self.snapshot = copy.deepcopy(record["simulationSnapshot"])
            self.header["simulationSnapshotHash"] = binding["simulationSnapshotHash"]
            plan = bound_fault_plan(self.snapshot)
            if plan:
                self.header["sensorFaultPlan"] = copy.deepcopy(plan)
            if bound_traffic_plan(self.snapshot):
                self.header["trafficPlanHash"] = self.snapshot["components"]["traffic"]["sha256"]
        if "trafficPreparation" in start_result:
            self.header["trafficPreparation"] = copy.deepcopy(start_result["trafficPreparation"])
        self.traffic_plan = _validate_traffic_header(self.snapshot, self.header)
        self.authoring_plan = ((self.snapshot or {}).get("components", {}).get("execution", {}).get("value") or {}).get("authoringPlan")
        self.last_authoring_grip = ((self.header.get("authoringEvidence") or {}).get("authoringPreparation") or {}).get("roadGripFrame")
        if is_sensor_rest(binding["algorithm"].get("snapshot")):
            self.header["sensorAlgorithmKinds"] = list(binding["algorithm"]["snapshot"]["params"]["sensors"])
        if valid_collision_sensor_id(start_result.get("collisionSensorId")):
            self.header["collisionSensorId"] = start_result["collisionSensorId"]
        self.last_step = self.header["start"]
        self.frames_written = 0
        self._manifest_bound = False
        self.truncated = False
        self._raw_expected = start_result.get("rawSensorArchiveArmed") is True
        self.wal = None
        self.mode = None
        self.setup_failed = False

    def prepare_snapshot(self):
        """Commit the immutable sidecar once before stepping, outside frame/WAL size limits."""
        if self.snapshot is None or self._snapshot_saved:
            return
        self.setup_failed = True
        self.directory.mkdir(parents=True, exist_ok=False)
        replay_store.write_replay_json(self.directory / SNAPSHOT_FILE, self.snapshot,
                                      max_bytes=simulation_snapshot.MAX_BYTES, create_parent=False)
        _read_simulation_snapshot(self.directory, self.header)
        self._snapshot_saved = True
        self.setup_failed = False

    def bind_mode(self, mode):
        """Select once, during admission, before the first external advance."""
        if self.setup_failed or mode not in ("strict", WAL_MODE) or self.mode not in (None, mode):
            raise ValueError("CARLA recording mode is locked for this Run")
        if mode == WAL_MODE and self.wal is None:
            if (self.frames_written or self._manifest_bound or self.last_step != self.header["start"]
                    or "sensorAlgorithmKinds" not in self.header):
                raise ValueError("WAL requires a fresh sensor Run")
            header = {**self.header, "archiveMode": WAL_MODE}
            self.prepare_snapshot()
            self.setup_failed = True
            if not self._snapshot_saved:
                self.directory.mkdir(parents=True, exist_ok=False)
            write_replay_json(self.directory / "manifest.json", header)
            self.wal = FrameWal(self.directory, header)
            self.setup_failed = False
            self.header = header
            self._manifest_bound = True
        self.mode = mode

    def check_advance(self):
        if self.wal is not None:
            if self.frames_written >= MAX_FRAMES:
                raise ValueError("CARLA WAL recording capacity reached")
            self.wal.check_ready()

    def verify_sensor_loop_replay(self, replay):
        """A resumed batch publishes the entire Run, including pre-pause steps."""
        if not isinstance(replay, dict) or replay.get("runId") != self.run_id:
            raise ValueError("CARLA replay missing for confirmed Run")
        _verify_existing_archive(replay, self.header, self.last_step)
        recording = replay["recording"]
        if self.wal is not None and recording.get("walSeal") != self.wal.seal():
            raise ValueError("CARLA replay lacks the confirmed WAL seal")
        expected = self.last_step["frame"] - self.header["start"]["frame"]
        if (expected <= 0 or replay.get("truncated") is not False or replay.get("gaps") != []
                or replay.get("frameCount") != expected or len(replay["frames"]) != expected
                or any(recording.get(k) != expected for k in ("observedFrames", "expectedFrames", "issuedControlFrames"))
                or recording.get("missingEgoFrames") != 0
                or recording.get("sensorAlgorithmCoverage") != {
                    "primingFrames": 1, "appliedFrames": expected - 1, "safeStopFrames": 0, "missingFrames": 0}):
            raise ValueError("CARLA replay does not cover the confirmed sensor Run")
        raw = recording.get("rawSensorArchive")
        if recording.get("rawSensorArchiveError") or self._raw_expected and raw is None:
            raise ValueError("CARLA raw sensor archive unavailable")
        if raw is not None:
            summary = _validated_raw_summary(raw, self.header, self.last_step)
            complete = {row["kind"] for row in summary["sensors"] if row["sampleCount"] == expected
                        and row["missingCount"] == 0 and row["droppedCount"] == 0}
            # An unrelated slow camera may legitimately make overall coverage partial.
            if summary["status"] == "failed" or not complete.issuperset(self.header["sensorAlgorithmKinds"]):
                raise ValueError("CARLA replay lacks selected raw sensor samples")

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
        if self.traffic_plan is not None:
            if value is None:
                raise ValueError("missing native ego frame for configured traffic")
            validate_frame(self.traffic_plan, self.header["trafficPreparation"], result.get("trafficFrame"),
                           last_step["frame"] - self.header["start"]["frame"], last_step["frame"],
                           self.header["start"]["frame"] - self.header["trafficPreparation"]["frame"])
        elif "trafficFrame" in result:
            raise ValueError("unbound native traffic frame")
        if self.authoring_plan is not None:
            from modules.platform.modules.tasks.api.ports import authoring_execution as _port_tasks_authoring_execution
            validate_authoring_frame = _port_tasks_authoring_execution.validate_frame
            validate_authoring_frame(self.authoring_plan, self.header["authoringEvidence"]["authoringPreparation"],
                result.get("authoringFrame"), frame=last_step["frame"], seconds=last_step["simulationTime"],
                step=last_step["frame"] - self.header["start"]["frame"], previous_grip=self.last_authoring_grip,
                run_id=self.header["runId"])
            self.last_authoring_grip = result["authoringFrame"].get("roadGripFrame")
        elif "authoringFrame" in result:
            raise ValueError("unbound native authoring frame")
        if value is None:
            return
        frame_id = last_step["frame"]
        validate_recorded_frame(value, last_step, self.header["gateway"]["source"]["egoId"])
        if self.last_step["frame"] <= self.header["start"]["frame"]:
            raise ValueError("CARLA recording step did not advance beyond the start frame")
        row = {"commandId": _uuid(receipt["commandId"]), "recordedFrame": value}
        if self.traffic_plan is not None:
            row["trafficFrame"] = result["trafficFrame"]
        if self.authoring_plan is not None:
            row["authoringFrame"] = result["authoringFrame"]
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
        if self.wal is not None:
            self.wal.append(row)
            self.frames_written += 1
            return
        self.mode = "strict"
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
            self.prepare_snapshot()
            if self._manifest_bound or manifest.exists():
                if _read(manifest) != self.header:
                    raise ValueError("CARLA recording manifest does not match bound run")
            else:
                write_replay_json(manifest, self.header)
            # Keep the binding even if the very first frame write fails.
            self._manifest_bound = True
        write_replay_json(frame_path, row)
        self.frames_written += 1
        checkpoint_timing.mark("appendComplete")

    def finish(self, terminal_reason, created_at, *, raw_sensor_archive=None, raw_sensor_archive_error=None,
               collision_evidence=None, dynamics_receipts=None, traffic_cleanup=None, brake_termination=None, authoring_evidence=None):
        checkpoint_timing.mark_stop("archiveDispatch")
        if self.setup_failed:
            raise OSError("CARLA WAL was never bound to this Run")
        try:
            result = self._record_stop(terminal_reason, created_at, raw_sensor_archive,
                                       raw_sensor_archive_error, collision_evidence, dynamics_receipts, traffic_cleanup,
                                       brake_termination, authoring_evidence)
        finally:
            # Record the confirmed stop independently, even if the last
            # background sync fails. Never publish ahead of the final sync.
            if self.wal is not None:
                self.wal.close()
        if result is True:
            return _publish(self.store, self.directory)
        return result

    def _record_stop(self, terminal_reason, created_at, raw_sensor_archive, raw_sensor_archive_error,
                     collision_evidence, dynamics_receipts, traffic_cleanup, brake_termination=None, authoring_evidence=None):
        manifest = self.directory / "manifest.json"
        manifest_exists = manifest.exists()
        if not manifest_exists and self._manifest_bound:
            archive = self.store.load(self.run_id)
            _verify_existing_archive(archive, self.header, self.last_step)
            return archive
        marker = self.directory / "stop.json"
        if self.wal is not None and _read(manifest) != self.header:
            raise ValueError("CARLA WAL manifest changed during recording")
        if not marker.exists():
            terminal = {"end": self.last_step, "truncated": self.truncated,
                        "terminalReason": terminal_reason, "createdAt": created_at}
            if self.authoring_plan is not None:
                _verify_authoring_terminal(self.snapshot, self.header, authoring_evidence)
                terminal["authoringEvidence"] = copy.deepcopy(authoring_evidence)
            elif authoring_evidence is not None:
                raise ValueError("unbound native authoring cleanup")
            if brake_termination is not None:
                terminal["brakeTermination"] = brake_termination
            if validate_receipts(self.snapshot, dynamics_receipts, start=self.header["start"],
                                 end=self.last_step, traffic_cleanup=traffic_cleanup):
                terminal["dynamicsReceipts"] = copy.deepcopy(dynamics_receipts)
            if self.traffic_plan is not None:
                validate_cleanup(self.traffic_plan, self.header["trafficPreparation"], traffic_cleanup,
                                 self.last_step["frame"])
                terminal["trafficCleanup"] = copy.deepcopy(traffic_cleanup)
            elif traffic_cleanup is not None:
                raise ValueError("unbound native traffic cleanup")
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
            if self.wal is not None:
                # Expected contents only. This marker proves a stop, not a
                # successful sync. Both finish and recovery require sync and
                # an independent readback before publication.
                terminal["walSeal"] = self.wal.seal()
            elif not self.frames_written and "sensorFaultPlan" not in self.header and not ({"authoringEvidence", "trafficCleanup", "dynamicsReceipts", "rawSensorArchive", "rawSensorArchiveError", "collisionEvidence",
                                                 "collisionEvidenceError"} & terminal.keys()):
                if self._snapshot_saved and not manifest_exists:
                    (self.directory / SNAPSHOT_FILE).unlink()
                    self.directory.rmdir()
                    self._snapshot_saved = False
                return None
            if not manifest_exists:
                try:
                    archive = self.store.load(self.run_id)
                except FileNotFoundError:
                    self.prepare_snapshot()
                    write_replay_json(manifest, self.header)
                    self._manifest_bound = True
                else:
                    _verify_existing_archive(archive, self.header, self.last_step)
                    return archive
            write_replay_json(marker, terminal)
        elif self.wal is not None:
            saved = _read(marker)
            if saved.get("walSeal") != self.wal.seal() or saved.get("end") != self.last_step:
                raise ValueError("CARLA WAL stop marker conflicts with the confirmed Run")
        checkpoint_timing.mark_stop("stopMarker")
        return True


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
            first_frame=first_frame, input_clock=input_clock, fault_plan=header.get("sensorFaultPlan"),
            input_step=measurement["frame"] - header["start"]["frame"] - 1)
    except (ValueError, TypeError, KeyError):
        return None


def _verify_existing_archive(archive, header, end):
    simulation_snapshot.verify_replay(archive)
    if bound_fault_plan(archive.get("simulationSnapshot")) != header.get("sensorFaultPlan"):
        raise ValueError("sensor fault plan mismatch")
    fault_coverage(archive)
    _validate_traffic_header(archive.get("simulationSnapshot"), header)
    traffic_coverage(archive)
    recording = archive.get("recording")
    if not isinstance(recording, dict):
        raise ValueError("CARLA replay recording is invalid")
    collision = recording.get("collisionEvidence")
    terminal_states = ("STOPPED",)
    if "brakeTermination" in recording:
        if not emergency_stop.plan(archive.get("simulationSnapshot")) or not isinstance(recording["brakeTermination"], dict):
            raise ValueError("unbound brake termination")
        terminal_states = ("COMPLETED", "FAILED", "STOPPED")
    if (archive.get("engine") != "carla" or archive.get("terminalState") not in terminal_states
            or recording.get("schemaVersion") != FRAME_SCHEMA or recording.get("source") != "carla-gateway"
            or any(archive.get(k) != header[k] for k in ("runId", "recordId", "snapshotHash"))
            or any(recording.get(k) != header[k] for k in (
                "gateway", "start", "scenarioVersionId", "algorithmVersionId", "algorithmSnapshotHash"))
            or recording.get("simulationSnapshotHash") != header.get("simulationSnapshotHash")
            or recording.get("trafficPreparation") != header.get("trafficPreparation")
            or recording.get("trafficPlanHash") != header.get("trafficPlanHash")
            or (recording.get("authoringEvidence") is not None and any(recording["authoringEvidence"].get(key) != item
                for key, item in header.get("authoringEvidence", {}).items()))
            or recording.get("end") != end or recording.get("archiveMode") != header.get("archiveMode")
            or collision is not None and (not isinstance(collision, dict)
                or collision.get("sensorId") != header.get("collisionSensorId"))):
        raise ValueError("CARLA journal conflicts with existing archive")
    frames, missing = archive.get("frames"), archive.get("unrenderableFrames")
    if (not isinstance(frames, list) or not isinstance(missing, list) or len(frames) + len(missing) > MAX_FRAMES
            or archive.get("frameCount") != len(frames) or recording.get("missingEgoFrames") != len(missing)
            or recording.get("observedFrames") != len(frames) + len(missing)):
        raise ValueError("CARLA replay frame counts are inconsistent")
    start = header["start"]
    expected = end["frame"] - start["frame"]
    previous = start
    previous_grip = ((header.get("authoringEvidence") or {}).get("authoringPreparation") or {}).get("roadGripFrame")
    evidence = {}
    coverage = {"primingFrames": 0, "appliedFrames": 0, "safeStopFrames": 0, "missingFrames": expected}
    # A partial replay can be valid, but neither gaps nor omitted decisions may be hidden.
    for row in sorted(chain(frames, missing), key=lambda r: r["recordedFrame"]["frame"]):
        measurement = row["recordedFrame"]
        clock = _clock(measurement)
        validate_recorded_frame(measurement, clock, header["gateway"]["source"]["egoId"])
        if (not previous["frame"] < clock["frame"] <= end["frame"]
                or not previous["simulationTime"] < clock["simulationTime"] <= end["simulationTime"]
                or clock["frame"] == end["frame"] and clock != end):
            raise ValueError("CARLA replay has inconsistent native clocks")
        entry = {"recordedFrame": measurement, "commandId": _uuid(row["commandId"])}
        if "trafficFrame" in row:
            entry["trafficFrame"] = row["trafficFrame"]
        _verify_authoring_frame(archive.get("simulationSnapshot"), header, row, clock,
            previous_grip if clock["frame"] == previous["frame"] + 1 else None)
        previous_grip = (row.get("authoringFrame") or {}).get("roadGripFrame")
        if "authoringFrame" in row:
            entry["authoringFrame"] = row["authoringFrame"]
        if "algorithmStep" in row:
            entry["algorithmStep"] = row["algorithmStep"]
            if "sensorAlgorithmKinds" in header:
                state = _valid_sensor_step(row["algorithmStep"], measurement, header, previous)
                if state is None:
                    raise ValueError("CARLA replay has invalid sensor control evidence")
                coverage[_SENSOR_COUNTS[state["state"]]] += 1
                coverage["missingFrames"] -= 1
        if measurement["ego"] is not None and row != _frame_view(entry, start):
            raise ValueError("CARLA replay differs from the recorded frame")
        evidence[clock["frame"]] = entry
        previous = clock
    if (any(r["recordedFrame"]["ego"] is None for r in frames)
            or any(r["recordedFrame"]["ego"] is not None for r in missing)
            or any(a["frameId"] >= b["frameId"] for a, b in zip(frames, frames[1:]))
            or archive.get("gaps") != _gaps(frames, start, end)
            or recording.get("expectedFrames") != expected
            or recording.get("issuedControlFrames") != sum(
                row["recordedFrame"]["control"] is not None for row in evidence.values())
            or "sensorAlgorithmKinds" in header and recording.get("sensorAlgorithmCoverage") != coverage):
        raise ValueError("CARLA replay coverage differs from native evidence")
    return evidence


def _evidence_summary(archive):
    """Recover a confirmed stop. A valid partial replay is never full task evidence."""
    snapshot = archive["simulationSnapshot"]
    components = snapshot["components"]
    task = components["task"]
    recording = archive["recording"]
    start, end = _clock(recording["start"]), _clock(recording["end"])
    header = {key: recording[key] for key in ("gateway", "scenarioVersionId", "algorithmVersionId",
                                               "algorithmSnapshotHash", "simulationSnapshotHash")}
    header.update(runId=_uuid(archive["runId"]), recordId=_uuid(archive["recordId"]),
                  snapshotHash=archive["snapshotHash"], start=start, archiveMode=recording.get("archiveMode"))
    kinds = components["execution"]["value"].get("sensorAlgorithmKinds")
    if kinds:
        header["sensorAlgorithmKinds"] = kinds
    if components["faults"]["value"] is not None:
        header["sensorFaultPlan"] = components["faults"]["value"]
    if bound_traffic_plan(snapshot):
        header.update(trafficPlanHash=recording["trafficPlanHash"], trafficPreparation=recording["trafficPreparation"])
    if "authoringEvidence" in recording:
        header["authoringEvidence"] = {key: item for key, item in recording["authoringEvidence"].items()
            if key not in {"authoringStopCommand", "authoringCleanup", "cleanupHandoff"}}
    collision = recording.get("collisionEvidence") or {}
    collisions = native_collision_count(recording, archive.get("events"))
    if collision:
        header["collisionSensorId"] = collision["sensorId"]
    _verify_existing_archive(archive, header, end)
    duration = round(end["simulationTime"] - start["simulationTime"], 9)
    expected = recording["expectedFrames"]
    raw = recording.get("rawSensorArchive")
    if raw is not None:
        _validated_raw_summary(raw, header, end)
    coverage = recording.get("sensorAlgorithmCoverage")
    complete = (expected > 0 and duration > 0 and duration == archive["durationSec"]
                and ("sensorFaultCoverage" not in recording or recording["sensorFaultCoverage"]["status"] == "verified")
                and ("trafficCoverage" not in recording or recording["trafficCoverage"]["status"] == "verified")
                and not (recording.get("dynamicsReceipts") or {}).get("stop", {}).get("driftDetected")
                and archive.get("truncated") is False and not archive["gaps"]
                and archive["frameCount"] == recording["issuedControlFrames"] == expected
                and not recording.get("rawSensorArchiveError") and not recording.get("collisionEvidenceError")
                and not collision.get("droppedCount") and not collision.get("unverifiedCount")
                and (not collision or collisions is not None)
                and (raw is None or raw_sensor_coverage(recording) == "complete")
                and (coverage is None or coverage == {"primingFrames": 1, "appliedFrames": expected - 1,
                                                       "safeStopFrames": 0, "missingFrames": 0}))
    return {"taskId": task["id"], "taskHash": task["sha256"], "simulationSnapshotHash": snapshot["sha256"],
            "runId": archive["runId"], "state": archive["terminalState"], "scenarioId": archive["scenarioId"],
            "dataStatus": "complete" if complete else "incomplete", "frames": archive["frameCount"],
            "simulationTime": duration, "collisions": collisions, "nearMisses": None}


def task_replay_summary(archive):
    summary = _evidence_summary(archive)
    if ("brakeTermination" in archive["recording"]
            and emergency_stop.terminal_state(archive, summary) != summary["state"]):
        raise ValueError("brake terminal state differs from recorded evidence")
    return summary


def _wal_records(directory, header, seal):
    if (_uuid(header["runId"]) != directory.name or header.get("archiveMode") != WAL_MODE
            or "sensorAlgorithmKinds" not in header or any(directory.glob("frame-*.json"))):
        raise ValueError("CARLA WAL binding or journal format mismatch")
    rows = read_wal(directory, header, seal)
    previous = _clock(header["start"])
    commands = set()
    for row in rows:
        command = _uuid(row["commandId"])
        measurement = row["recordedFrame"]
        clock = _clock(measurement)
        validate_recorded_frame(measurement, clock, header["gateway"]["source"]["egoId"])
        if (command in commands or clock["frame"] != previous["frame"] + 1
                or clock["simulationTime"] <= previous["simulationTime"]
                or "algorithmStep" in row and _valid_sensor_step(
                    row["algorithmStep"], measurement, header, previous) is None):
            raise ValueError("CARLA WAL command, clock or decision mismatch")
        previous = clock
        commands.add(command)
    return rows, previous


def _publish(store, directory: Path):
    header = _read(directory / "manifest.json")
    snapshot = _read_simulation_snapshot(directory, header)
    run_id = _uuid(header["runId"])
    if run_id != directory.name:
        raise ValueError("CARLA journal directory does not match its execution ID")
    terminal = _read(directory / "stop.json")
    authoring = _verify_authoring_terminal(snapshot, header, terminal.get("authoringEvidence"))
    start, end = _clock(header["start"]), _clock(terminal["end"])
    traffic = _validate_traffic_header(snapshot, header)
    if traffic:
        validate_cleanup(traffic, header["trafficPreparation"], terminal.get("trafficCleanup"), end["frame"])
    elif "trafficCleanup" in terminal:
        raise ValueError("unbound native traffic cleanup")
    dynamics = validate_receipts(snapshot, terminal.get("dynamicsReceipts"), start=start, end=end,
                                 traffic_cleanup=terminal.get("trafficCleanup") if traffic else None)
    wal_rows = None
    if header.get("archiveMode") == WAL_MODE:
        seal = terminal.get("walSeal")
        if not isinstance(seal, dict):
            raise ValueError("CARLA WAL stop marker is missing its seal")
        wal_rows, last = _wal_records(directory, header, seal)
        if last != end:
            raise ValueError("CARLA WAL does not reach the confirmed stop boundary")
    elif "archiveMode" in header or "walSeal" in terminal or (directory / "frames.wal").exists():
        raise ValueError("CARLA journal mixes incompatible recording modes")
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
    has_summary = (raw_summary is not None or raw_error or collision_summary is not None or collision_error
                   or dynamics is not None or "sensorFaultPlan" in header or traffic is not None or authoring is not None)
    if not (expected > 0 and duration > 0 or (has_summary or wal_rows is not None) and start == end):
        raise ValueError("CARLA archive requires an advancing owned step clock")
    try:
        archive = store.load(run_id)
    except FileNotFoundError:
        archive = None
    if archive is not None:
        evidence = _verify_existing_archive(archive, header, end)
        recording = archive["recording"]
        collision, events = None, []
        if collision_summary is not None:
            clocks = {frame: row["recordedFrame"]["simulationTime"] for frame, row in evidence.items()}
            collision, events = project_collision_evidence(collision_summary, clocks, start)
        if (any(archive.get(k) != terminal[k] for k in ("createdAt", "terminalReason", "truncated"))
                or recording.get("brakeTermination") != terminal.get("brakeTermination")
                or recording.get("walSeal") != terminal.get("walSeal")
                or recording.get("dynamicsReceipts") != dynamics
                or recording.get("trafficCleanup") != terminal.get("trafficCleanup")
                or recording.get("authoringEvidence") != terminal.get("authoringEvidence")
                or recording.get("rawSensorArchive") != raw_summary
                or recording.get("rawSensorArchiveError") != raw_error
                or recording.get("collisionEvidence") != collision or archive.get("events") != events
                or recording.get("collisionEvidenceError") != collision_error):
            raise ValueError("CARLA replay differs from durable stop evidence")
        if "brakeTermination" in recording:
            task_replay_summary(archive)
        # A crash during cleanup may leave only part of the journal. Never
        # discard a surviving receipt in favour of a conflicting public file.
        paths = sorted(directory.glob("frame-*.json"))
        if len(paths) > len(evidence) or wal_rows is not None and len(wal_rows) != len(evidence):
            raise ValueError("CARLA replay is missing pending frames")
        with closing(_journal_rows(paths, wal_rows)) as rows:
            for row in rows:
                frame = _clock(row["recordedFrame"])["frame"]
                if evidence.get(frame) != row:
                    raise ValueError("CARLA replay differs from pending journal")
    else:
        frame_paths = sorted(directory.glob("frame-*.json"))
        if len(frame_paths) > MAX_FRAMES:
            raise ValueError("CARLA journal exceeded the number of allowed frames")
        frames, unrenderable, previous = [], [], start
        previous_grip = ((header.get("authoringEvidence") or {}).get("authoringPreparation") or {}).get("roadGripFrame")
        clocks = {}
        collision_frames = {event["frame"] for event in collision_summary["events"]} if collision_summary else set()
        control_frames = 0
        sensor_algorithm = ({"primingFrames": 0, "appliedFrames": 0, "safeStopFrames": 0, "missingFrames": expected}
                            if "sensorAlgorithmKinds" in header else None)
        with closing(_journal_rows(frame_paths, wal_rows)) as rows:
            for row in rows:
                measurement = row["recordedFrame"]
                clock = _clock(measurement)
                validate_recorded_frame(measurement, clock, header["gateway"]["source"]["egoId"])
                if traffic:
                    validate_frame(traffic, header["trafficPreparation"], row.get("trafficFrame"),
                                   clock["frame"] - start["frame"], clock["frame"],
                                   start["frame"] - header["trafficPreparation"]["frame"])
                elif "trafficFrame" in row:
                    raise ValueError("traffic frame outside the frozen plan")
                _verify_authoring_frame(snapshot, header, row, clock,
                    previous_grip if clock["frame"] == previous["frame"] + 1 else None)
                previous_grip = (row.get("authoringFrame") or {}).get("roadGripFrame")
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
                        sensor_algorithm[_SENSOR_COUNTS[state["state"]]] += 1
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
                "observedFrames": len(frames) + len(unrenderable), "expectedFrames": expected,
                "issuedControlFrames": control_frames,
                "missingEgoFrames": len(unrenderable), "rawSensors": False,
                "collisionEvents": False, "participants": False,
            },
            unrenderableFrames=unrenderable,
        )
        recording = archive["recording"]
        if authoring is not None:
            recording["authoringEvidence"] = terminal["authoringEvidence"]
        if wal_rows is not None:
            recording.update(archiveMode=WAL_MODE, walSeal=terminal["walSeal"])
        if snapshot is not None:
            archive["simulationSnapshot"] = snapshot
            recording["simulationSnapshotHash"] = header["simulationSnapshotHash"]
            if dynamics:
                recording["dynamicsReceipts"] = dynamics
        if collision_summary is not None:
            collision, events = project_collision_evidence(collision_summary, clocks, start)
            recording["collisionEvidence"] = collision
            recording["collisionEvents"] = bool(events)
            archive["events"] = events
        if collision_error:
            recording["collisionEvidenceError"] = collision_error
        if sensor_algorithm is not None:
            recording["sensorAlgorithmCoverage"] = sensor_algorithm
        if "sensorFaultPlan" in header:
            recording["sensorFaultCoverage"] = fault_coverage(archive, verify=False)
        if traffic:
            recording.update(trafficPlanHash=header["trafficPlanHash"], trafficPreparation=header["trafficPreparation"],
                             trafficCleanup=terminal["trafficCleanup"], participants=bool(recording["observedFrames"]))
            recording["trafficCoverage"] = traffic_coverage(archive, verify=False)
        if raw_summary is not None:
            recording["rawSensorArchive"] = raw_summary
            recording["rawSensors"] = raw_sensor_samples(recording) > 0
        if raw_error:
            recording["rawSensorArchiveError"] = raw_error
        if raw_summary is not None or raw_error:
            recording["rawSensorCoverage"] = raw_sensor_coverage(recording)
        if "brakeTermination" in terminal:
            recording["brakeTermination"] = terminal["brakeTermination"]
            archive["terminalState"] = emergency_stop.terminal_state(archive, _evidence_summary(archive))
        checkpoint_timing.mark_stop("assembleReplay")
        store.save(archive)
        published = store.load(run_id)
        if published != archive:
            raise ValueError("CARLA replay readback differs from published evidence")
        archive = published
        checkpoint_timing.mark_stop("saveReplay")
    # A public file has been committed and verified. If interrupted between
    # deleting the marker and the WAL, recovery rechecks the public seal.
    try:
        if wal_rows is not None:
            _cleanup_published_wal(directory)
        else:
            for path in directory.glob("frame-*.json"):
                path.unlink()
            (directory / "stop.json").unlink()
            (directory / "manifest.json").unlink()
            (directory / SNAPSHOT_FILE).unlink(missing_ok=True)
            directory.rmdir()
    except OSError:
        logger.warning("CARLA journal remains after replay publication for %s", run_id, exc_info=True)
    checkpoint_timing.mark_stop("journalCleanup")
    return archive


def _cleanup_published_wal(directory):
    (directory / "recovered.json").unlink(missing_ok=True)
    (directory / "stop.json").unlink(missing_ok=True)
    (directory / "frames.wal").unlink()
    (directory / "manifest.json").unlink()
    (directory / SNAPSHOT_FILE).unlink(missing_ok=True)
    directory.rmdir()


def pending_journals(store):
    root = store.directory / ".carla-pending"
    return {path.parent for name in ("stop.json", "frames.wal") for path in root.glob(f"*/{name}")}


def recover_carla_archives(store, directories=None):
    """Recover receipts only. Never infer a stop, replay commands or resume a lease."""
    for directory in pending_journals(store) if directories is None else directories:
        try:
            wal = directory / "frames.wal"
            if wal.exists():
                # A prior process can have died before its last group sync.
                with wal.open("r+b") as stream:
                    os.fsync(stream.fileno())
            if (directory / "stop.json").exists():
                _publish(store, directory)
            elif wal.exists():
                header = _read(directory / "manifest.json")
                _read_simulation_snapshot(directory, header)
                try:
                    published = store.load(_uuid(directory.name))
                except FileNotFoundError:
                    published = None
                if published is not None:
                    # A missing stop marker never authorizes a new replay.
                    # Only clean an exact duplicate of an existing public Run.
                    seal = published["recording"]["walSeal"]
                    if not isinstance(seal, dict):
                        raise ValueError("Published CARLA replay lacks its WAL seal")
                    rows, last = _wal_records(directory, header, seal)
                    evidence = _verify_existing_archive(published, header, last)
                    if len(evidence) != len(rows) or any(
                            evidence.get(row["recordedFrame"]["frame"]) != row for row in rows):
                        raise ValueError("Published CARLA replay differs from remaining WAL")
                    _cleanup_published_wal(directory)
                    continue
                rows, last = _wal_records(directory, header, None)
                # Quarantine the recoverable prefix outside the replay catalogue.
                # Keep the original WAL, including a possible torn final write.
                replay_store.write_replay_json(directory / "recovered.json", {
                    "status": "stop-unconfirmed", "manifest": header, "last": last,
                    "count": len(rows), "rows": rows}, create_parent=False)
                logger.warning("Recovered %d WAL records for %s; stop unconfirmed, reconciliation required",
                               len(rows), directory.name)
        except (OSError, ValueError, KeyError, TypeError):
            logger.warning("Could not recover CARLA journal %s", directory.name, exc_info=True)
