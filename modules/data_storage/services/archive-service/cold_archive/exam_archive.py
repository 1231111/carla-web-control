"""Single-writer, append-only same-Run exam evidence and exact binary payloads."""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import re
from threading import RLock
import uuid

from cluster_runtime.exam_contracts import canonical_hash, no_ground_truth, validate_input_frame, validate_output
from cluster_runtime.transport import strict_json
from cluster_runtime.exam_transitions import effective_objects, validate_switch_event, verify_switch_evidence
from cluster_runtime.hil_evidence import validate_hil_evidence
from cluster_runtime.safety_observation import (validate_safety_receipt, validate_safety_terminal,
    validate_safety_continuity, validate_geometry_observation, validate_safety_plan,
    SafetyVerdictTrace, validate_safety_verdict_checkpoint)


_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
_SHA = re.compile(r"[0-9a-f]{64}\Z")
MAX_BLOB_BYTES = 64 * 1024 * 1024
MAX_DOCUMENT_BYTES = 4 * 1024 * 1024
MAX_ARCHIVE_INDEX_BYTES = 16 * 1024 * 1024
MAX_ARCHIVE_PAGE_BYTES = 8 * 1024 * 1024
MAX_ARCHIVE_FRAMES = 100_000
EXECUTION_STATUS_VERSION = "aw-hil.exam-execution-status/1"
EXECUTION_CLAIM_VERSION = "aw-hil.exam-execution-claim/1"
EXECUTION_ADMISSION_VERSION = "aw-hil.exam-execution-admission/1"
EXECUTION_RELEASE_VERSION = "aw-hil.exam-execution-release/1"
TERMINAL_EXAM_STATUSES = {"completed", "failed", "stopped", "blocked"}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")).encode("utf8")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def identifier(value):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError("invalid evidence identity")
    return value


def publish(path, payload):
    """No replace: conflicting frozen bytes can never overwrite history."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != payload:
            raise FileExistsError("conflicting immutable evidence")
        return
    pending = path.parent / (".pending-" + uuid.uuid4().hex)
    try:
        with pending.open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(pending, path)
        except FileExistsError:
            if path.read_bytes() != payload:
                raise FileExistsError("conflicting immutable evidence")
    finally:
        pending.unlink(missing_ok=True)


def verify_determinism_application(frozen, evidence):
    """Validate a completed v2 runtime receipt against its exact frozen request.

    This verifies recorded claims independently; it does not create evidence or
    turn software fixtures into native execution proof.
    """
    requested = frozen["determinism"]
    fields = {"contractVersion", "seed", "requestedSha256", "pythonVersion", "numpyVersion",
              "carlaVersion", "python", "numpy", "trafficManager", "clock"}
    seed = requested["seed"]
    if (type(evidence) is not dict or set(evidence) != fields
            or evidence["contractVersion"] != "aw-hil.determinism-evidence/2"
            or type(evidence["seed"]) is not int or evidence["seed"] != seed
            or evidence["requestedSha256"] != canonical_hash(requested)):
        raise ValueError("completed exam-run/2 determinism evidence differs from frozen request")
    for field, method in (("python", "random.seed"), ("numpy", "numpy.random.seed")):
        expected = {"method": method, "seed": seed}
        observed = evidence[field]
        if (requested.get(field) != expected or type(observed) is not dict
                or set(observed) != {"method", "seed", "applied"}
                or observed["method"] != method or type(observed["seed"]) is not int
                or observed["seed"] != seed or observed["applied"] is not True):
            raise ValueError("completed exam-run/2 determinism seed application unconfirmed")
    for field in ("pythonVersion", "numpyVersion", "carlaVersion"):
        version = evidence[field]
        if type(version) is not str or not version.strip() or len(version) > 128:
            raise ValueError("completed exam-run/2 determinism runtime version missing")
    traffic_manager = {"status": "not-applicable", "reason": "formal-exam-does-not-use-traffic-manager"}
    clock = evidence["clock"]
    if (requested.get("trafficManager") != traffic_manager or evidence["trafficManager"] != traffic_manager
            or type(clock) is not dict or set(clock) != {"synchronousMode", "fixedDeltaSeconds"}
            or clock["synchronousMode"] is not True
            or type(clock["fixedDeltaSeconds"]) not in (int, float) or clock["fixedDeltaSeconds"] != .05):
        raise ValueError("completed exam-run/2 determinism traffic manager/clock differs")


def verify_cloud_exchange(frame, frozen, expected_vehicles):
    """Archive-level contract checks; no platform imports or CARLA claims."""
    cloud = frame.get("cloudExchange", {})
    obj = next((o for o in frozen["objects"] if o["type"] == "cloud_control"), None)
    if (type(cloud) is not dict or obj is None or cloud.get("algorithmId") != obj["id"]
            or cloud.get("configurationHash") != obj["configurationHash"] or cloud.get("implementationVersion") != obj["version"]):
        raise ValueError("aggregate cloud version differs")
    request, response = cloud["input"], cloud["output"]
    validate_input_frame(request, "cloud_control", obj["selectedInputs"])
    validate_output(response, request, "cloud_control")
    if (any(request[k] != frame[k] for k in ("runId", "frameId", "simTimeSec"))
            or request["vehicleId"] != frozen["testedVehicleIds"][0] or request["deadlineMs"] != obj["deadlineMs"]
            or response["status"] != "ok" or cloud.get("status") != "ok"
            or type(cloud.get("latencyMs")) not in (int, float) or not math.isfinite(cloud["latencyMs"])
            or not 0 <= cloud["latencyMs"] <= obj["deadlineMs"]):
        raise ValueError("aggregate cloud frame/deadline/status differs")
    commands = {c["vehicleId"]: c for c in response["commands"]}
    binding = frozen["cloudBinding"]
    if binding.get("policyVersion") != obj.get("policyVersion") or cloud.get("policyVersion") != obj.get("policyVersion"):
        raise ValueError("explicit frozen cloud policy differs")
    bsm = request["inputs"].get("cloud_bsm", {})
    if (set(commands) != expected_vehicles or bsm.get("health") != "healthy"
            or {v["vehicleId"] for v in bsm["data"]["vehicles"]} != expected_vehicles
            or bsm["data"]["constraints"] != binding["constraints"] or bsm["data"]["conflictZones"] != binding["constraints"]["conflictZones"]):
        raise ValueError("frozen four vehicle cloud constraints differ")
    for command in commands.values():
        if (command["targetSpeedMps"] > binding["constraints"]["maxSpeedMps"]
                or command["targetLane"] is not None and command["targetLane"] not in binding["constraints"]["allowedLanes"]
                or command["action"] == "stop" and command["targetSpeedMps"] != 0):
            raise ValueError("cloud command exceeds frozen constraints")
    def receipt(value, states):
        if (type(value) is not dict or value.get("contractVersion") != "aw-hil.cloud-exam-run/1"
                or any(value.get(k) != frame[k] for k in ("runId", "frameId", "simTimeSec"))
                or value.get("binding") != binding or value.get("commands") != response["commands"]
                or value.get("state") not in states or value.get("productionAccepted") is not False
                or type(value.get("auditHash")) is not str or not _SHA.fullmatch(value["auditHash"])):
            raise ValueError("cloud service receipt differs")
        return value
    receipt(cloud.get("serviceReceipt"), {"awaiting-constraint-ack"})
    for field, stage, source, states in (("constraintAck", "constraint-applied", "vehicle-constraint-router", {"awaiting-native-ack", "degraded"}),
            ("nativeAck", "native-readback", "carla-control-readback", {"ready", "degraded"})):
        envelope = cloud.get(field, {})
        if type(envelope) is not dict or set(envelope) != {"request", "receipt"}:
            raise ValueError("cloud ACK request/receipt missing")
        ack, received = envelope["request"], receipt(envelope["receipt"], states)
        if (type(ack) is not dict or set(ack) != {"contractVersion", "runId", "frameId", "simTimeSec", "stage", "acks"}
                or ack["contractVersion"] != "aw-hil.cloud-command-acks/1" or ack["stage"] != stage
                or any(ack.get(k) != frame[k] for k in ("runId", "frameId", "simTimeSec"))
                or type(ack["acks"]) is not list or len(ack["acks"]) != 4
                or any(type(a) is not dict for a in ack["acks"]) or {a.get("vehicleId") for a in ack["acks"]} != expected_vehicles
                or type(received.get("acks")) is not dict or received["acks"].get(stage) != ack):
            raise ValueError("four vehicle ACK stage/clock/receipt differs")
        for item in ack["acks"]:
            if (set(item) != {"vehicleId", "commandHash", "accepted", "reason", "nativeFrameId", "source"}
                    or item["commandHash"] != canonical_hash(commands[item["vehicleId"]]) or type(item["accepted"]) is not bool
                    or type(item["reason"]) is not str or len(item["reason"]) > 1024 or not item["accepted"] and not item["reason"]
                    or item["source"] != source or (item["nativeFrameId"] is not None if stage == "constraint-applied"
                        else type(item["nativeFrameId"]) is not int or item["nativeFrameId"] != frame["frameId"]+1)):
                raise ValueError("vehicle ACK command/hash/source/native frame differs")
        all_accepted = all(a["accepted"] for a in ack["acks"])
        expected_state = ("awaiting-native-ack" if stage == "constraint-applied" else "ready") if all_accepted else "degraded"
        if received["state"] != expected_state:
            raise ValueError("cloud ACK receipt state differs from per-car decisions")
    if cloud["nativeAck"]["receipt"]["acks"].get("constraint-applied") != cloud["constraintAck"]["request"]:
        raise ValueError("native ACK does not preserve prior constraint stage")


class ExamArchive:
    def __init__(self, directory):
        self.root = Path(directory).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()

    def _directory(self, run_id):
        path = self.root / identifier(run_id)
        if path.is_symlink() or not path.resolve().is_relative_to(self.root):
            raise ValueError("redirected Run archive")
        return path

    @staticmethod
    def _execution_id(value):
        if type(value) is not str:
            raise ValueError("execution identity must be a canonical UUID")
        try:
            parsed = uuid.UUID(value)
        except (ValueError, AttributeError):
            raise ValueError("execution identity must be a canonical UUID") from None
        if str(parsed) != value or parsed.int == 0:
            raise ValueError("execution identity must be a canonical UUID")
        return value

    @staticmethod
    def _world_id(value):
        if (type(value) is not str or not re.fullmatch(r"0|[1-9][0-9]{0,19}", value)
                or int(value) > 2**64-1):
            raise ValueError("world identity must be a canonical unsigned decimal string")
        return value

    def _execution_path(self, *parts):
        path = self.root / ".execution"
        for part in (None, *parts):
            if part is not None: path = path / part
            if path.is_symlink() or not path.resolve().is_relative_to(self.root):
                raise ValueError("redirected execution metadata")
        return path

    @staticmethod
    def _read_document(path, limit=MAX_DOCUMENT_BYTES):
        if path.is_symlink() or not path.is_file():
            if not path.exists() and not path.is_symlink(): raise FileNotFoundError(path)
            raise ValueError("execution evidence must be a regular local file")
        if path.stat().st_size > limit: raise ValueError("execution evidence exceeds read budget")
        raw = path.read_bytes()
        if len(raw) > limit: raise ValueError("execution evidence exceeds read budget")
        value = strict_json(raw)
        if type(value) is not dict: raise ValueError("execution evidence must be an object")
        return value

    @staticmethod
    def _sync_directory(path):
        # Windows fsyncs the immutable record before atomic hard-link publish.
        # POSIX additionally persists its directory entry. This is not a claim
        # that an arbitrary storage controller survives power loss.
        if os.name != "nt":
            descriptor = os.open(path, os.O_RDONLY)
            try: os.fsync(descriptor)
            finally: os.close(descriptor)

    @contextmanager
    def _execution_guard(self):
        """Cross-process storage admission lock; never a native world lease."""
        with self._lock:
            metadata = self._execution_path()
            metadata.mkdir(exist_ok=True)
            for name in ("claims", "releases"):
                self._execution_path(name).mkdir(exist_ok=True)
            lock_path = self._execution_path("admission.lock")
            if lock_path.exists() and not lock_path.is_file(): raise ValueError("invalid execution lock")
            with lock_path.open("a+b") as stream:
                if stream.seek(0, os.SEEK_END) == 0:
                    stream.write(b"\0");stream.flush();os.fsync(stream.fileno())
                stream.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    stream.seek(0)
                    if os.name == "nt": msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                    else: fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

    def _publish_execution(self, path, value):
        publish(path, canonical(value))
        self._sync_directory(path.parent)

    @staticmethod
    def _world_restoration_confirmed(result, world_id):
        restored = result.get("worldRestoration")
        fields = {"synchronous_mode", "fixed_delta_seconds", "no_rendering_mode", "substepping",
                  "max_substep_delta_time", "max_substeps"}
        if (type(restored) is not dict or restored.get("confirmed") is not True
                or restored.get("worldId") != world_id or restored.get("remainingParticipantIds") != []
                or type(restored.get("settings")) is not dict or set(restored["settings"]) != fields):
            return False
        for field, row in restored["settings"].items():
            if type(row) is not dict or set(row) != {"requested","observed","matched"} or row["matched"] is not True:
                return False
            expected, actual = row["requested"], row["observed"]
            if type(actual) is not type(expected): return False
            if field in {"synchronous_mode","no_rendering_mode","substepping"}:
                if type(expected) is not bool or expected is not actual: return False
                if field == "synchronous_mode" and expected is not False: return False
            elif field == "fixed_delta_seconds" and expected is None:
                continue
            elif field == "max_substeps":
                if type(expected) is not int or expected <= 0 or actual != expected: return False
            elif (type(expected) is not float or not math.isfinite(expected) or not math.isfinite(actual)
                  or expected < 0 or not math.isclose(actual,expected,rel_tol=0,abs_tol=1e-7)):
                return False
        return True

    def _execution_ledgers(self):
        """Malformed/orphan records fail closed, including unrelated worlds."""
        claims, releases = {}, {}
        for category, target in (("claims", claims), ("releases", releases)):
            directory = self._execution_path(category)
            if not directory.exists(): continue
            if not directory.is_dir(): raise ValueError("invalid execution metadata directory")
            for path in sorted(directory.iterdir()):
                if path.name.startswith(".pending-"):
                    # A failed atomic publication never granted a permit.
                    continue
                if path.suffix != ".json" or path.stem != identifier(path.stem):
                    raise ValueError("unexpected execution metadata entry")
                target[path.stem] = self._read_document(path)
        for run_id, claim in claims.items():
            if (set(claim) != {"contractVersion", "runId", "executionId", "worldId", "frozenSha256"}
                    or claim["contractVersion"] != EXECUTION_ADMISSION_VERSION or claim["runId"] != run_id
                    or type(claim["frozenSha256"]) is not str or not _SHA.fullmatch(claim["frozenSha256"])):
                raise ValueError("invalid durable execution admission")
            self._execution_id(claim["executionId"]);self._world_id(claim["worldId"])
            frozen = self._read_document(self._directory(run_id)/"frozen.json")
            if frozen.get("runId") != run_id or digest(frozen) != claim["frozenSha256"]:
                raise ValueError("execution admission differs from frozen evidence")
        for run_id, release in releases.items():
            claim = claims.get(run_id)
            if (claim is None or set(release) != {"contractVersion", "runId", "executionId", "worldId", "frozenSha256",
                    "claimSha256", "sealSha256", "cleanupConfirmed", "reason"}
                    or release["contractVersion"] != EXECUTION_RELEASE_VERSION
                    or any(release[key] != claim[key] for key in ("runId", "executionId", "worldId", "frozenSha256"))
                    or release["claimSha256"] != digest(claim) or release["cleanupConfirmed"] is not True
                    or type(release["reason"]) is not str or not 0 < len(release["reason"]) <= 1024):
                raise ValueError("invalid durable execution release")
            seal = self._read_document(self._directory(run_id)/"sealed.json", MAX_ARCHIVE_INDEX_BYTES)
            result = seal.get("result", {})
            if (release["sealSha256"] != digest(seal) or seal.get("runId") != run_id
                    or seal.get("frozenSha256") != claim["frozenSha256"]
                    or result.get("executionId") != claim["executionId"]
                    or result.get("cleanup", {}).get("confirmed") is not True
                    or result.get("cleanup", {}).get("errors") != []
                    or not self._world_restoration_confirmed(result,claim["worldId"])):
                raise ValueError("execution release differs from confirmed terminal evidence")
        return claims, releases

    def _execution_evidence(self, run_id, frozen, claim):
        """Stream committed frames, never infer progress from result.frames."""
        directory = self._directory(run_id)
        seal_path = directory/"sealed.json"
        seal = self._read_document(seal_path, MAX_ARCHIVE_INDEX_BYTES) if seal_path.exists() else None
        if seal is not None:
            if (seal.get("runId") != run_id or seal.get("contractVersion") != "aw-hil.exam-archive/1"
                    or seal.get("frozenSha256") != digest(frozen) or seal.get("productionAccepted") is not False
                    or type(seal.get("result")) is not dict or len(canonical(seal["result"])) > MAX_DOCUMENT_BYTES
                    or seal["result"].get("status") not in TERMINAL_EXAM_STATUSES
                    or seal["result"].get("reason") is not None and
                        (type(seal["result"]["reason"]) is not str or len(seal["result"]["reason"]) > 1024)):
                raise ValueError("invalid terminal execution seal")
            if claim is not None and seal["result"].get("executionId") != claim["executionId"]:
                raise ValueError("terminal seal differs from admitted execution")
            if seal.get("events", []) != self.events(run_id) or seal.get("incidents", []) != self.incidents(run_id):
                raise ValueError("terminal execution incident/event records differ")
        frame_dir = directory/"frames"
        if frame_dir.is_symlink() or frame_dir.exists() and not frame_dir.is_dir():
            raise ValueError("redirected execution frames")
        paths = sorted(frame_dir.glob("*.json"))
        if len(paths) > MAX_ARCHIVE_FRAMES: raise ValueError("execution frame count exceeds bound")
        declared_world = self._frozen_world_id(frozen)
        previous, rows, world_id = None, [], claim["worldId"] if claim else declared_world
        for path in paths:
            frame = self._read_document(path)
            number, stamp = frame.get("frameId"), frame.get("simTimeSec")
            if (type(number) is not int or not 0 <= number <= 2**53-1 or path.name != f"{number:016d}.json"
                    or frame.get("runId") != run_id or type(stamp) not in (int,float) or not math.isfinite(stamp)):
                raise ValueError("invalid committed execution frame identity")
            current_world = self._world_id(frame.get("worldId"))
            if world_id is None: world_id = current_world
            if current_world != world_id: raise ValueError("execution frame world differs from admission")
            if previous and (number != previous[0]+1 or not math.isclose(stamp-previous[1],.05,abs_tol=1e-6,rel_tol=0)):
                raise ValueError("committed execution frame continuity differs")
            previous = (number,stamp)
            rows.append({"frameId":number,"sha256":digest(frame)})
        if seal is not None and seal.get("frames") != rows:
            raise ValueError("terminal execution seal frame hashes differ")
        if seal is not None and "frames" in seal["result"] and (type(seal["result"]["frames"]) is not int or seal["result"]["frames"] != len(rows)):
            raise ValueError("terminal execution result frame count differs from committed evidence")
        return seal, len(rows), rows[-1]["frameId"] if rows else None, world_id

    def _frozen_world_id(self, frozen):
        source = frozen.get("scenario",{}).get("authoringPlan",{}).get("nativeSource")
        return self._world_id(source["worldId"]) if type(source) is dict and "worldId" in source else None

    def execution_status(self, run_id):
        """Read-only durable outcome; never infer that an owner died."""
        directory = self._directory(run_id)
        frozen = self._read_document(directory/"frozen.json")
        if frozen.get("runId") != run_id: raise ValueError("frozen execution identity differs")
        claims, releases = self._execution_ledgers()
        claim, release = claims.get(run_id), releases.get(run_id)
        seal, count, last, world_id = self._execution_evidence(run_id, frozen, claim)
        result = deepcopy(seal["result"]) if seal else None
        if seal:
            status = result["status"]
            requires = claim is not None and release is None
            reason = "execution-release-unconfirmed" if requires else result.get("reason")
        else:
            status, requires = "recovery-required", True
            reason = "durable-admission-without-confirmed-terminal-seal" if claim else "legacy-frozen-execution-outcome-unknown"
        return {"contractVersion":EXECUTION_STATUS_VERSION,"runId":run_id,
            "executionId":claim["executionId"] if claim else None,"worldId":world_id,
            "frozenSha256":digest(frozen),"status":status,"reason":reason,"frames":count,"lastFrameId":last,
            "requiresReconciliation":requires,"sealSha256":digest(seal) if seal else None,
            "result":result,"released":release is not None,"productionAccepted":False}

    def world_execution_status(self, world_id):
        world_id = self._world_id(world_id)
        claims, releases = self._execution_ledgers()
        execution = self._blocking_execution(world_id, claims, releases)
        return {"contractVersion":"aw-hil.exam-world-execution-status/1","worldId":world_id,
            "blocked":execution is not None,"execution":execution,"productionAccepted":False}

    def _blocking_execution(self, world_id, claims, releases):
        active = [claim for run_id,claim in claims.items() if claim["worldId"] == world_id and run_id not in releases]
        if len(active) > 1: raise ValueError("multiple durable admissions reserve one world")
        if active: return self.execution_status(active[0]["runId"])
        for directory in sorted(self.root.iterdir()):
            if directory.name.startswith("."): continue
            if directory.is_symlink(): raise ValueError("redirected legacy execution evidence")
            if not directory.is_dir() or directory.name in claims: continue
            if not (directory/"frozen.json").exists() or (directory/"sealed.json").exists(): continue
            status = self.execution_status(identifier(directory.name))
            if status["worldId"] is None or status["worldId"] == world_id:
                return status
        return None

    def claim_execution(self, run_id, request):
        identifier(run_id)
        if (type(request) is not dict or set(request) != {"contractVersion","executionId","worldId","frozenSha256","frozen"}
                or request["contractVersion"] != EXECUTION_CLAIM_VERSION
                or type(request["frozenSha256"]) is not str or not _SHA.fullmatch(request["frozenSha256"])):
            raise ValueError("invalid execution claim request")
        self._execution_id(request["executionId"]);self._world_id(request["worldId"])
        payload = self._frozen_payload(run_id, request["frozen"])
        if hashlib.sha256(payload).hexdigest() != request["frozenSha256"]:
            raise ValueError("claim frozen digest differs")
        declared_world = self._frozen_world_id(request["frozen"])
        if declared_world is not None and declared_world != request["worldId"]:
            raise ValueError("claim world differs from frozen native source")
        def receipt(accepted,reason,execution=None,blocking=None):
            return {"contractVersion":"aw-hil.exam-execution-claim-receipt/1","runId":run_id,
                "requestedExecutionId":request["executionId"],"accepted":accepted,"reason":reason,
                "execution":execution,"blockingExecution":blocking,"productionAccepted":False}
        with self._execution_guard():
            claims, releases = self._execution_ledgers()
            directory = self._directory(run_id)
            if (directory/"frozen.json").exists():
                status = self.execution_status(run_id)
                reason = "run-already-admitted" if run_id in claims else "run-already-sealed" if status["sealSha256"] else "legacy-execution-outcome-unknown"
                return receipt(False,reason,status)
            if directory.exists() and any(directory.iterdir()):
                raise ValueError("orphan Run evidence blocks execution admission")
            blocker = self._blocking_execution(request["worldId"], claims, releases)
            if blocker is not None: return receipt(False,"world-execution-reserved",blocking=blocker)
            self.freeze(run_id, request["frozen"])
            claim = {"contractVersion":EXECUTION_ADMISSION_VERSION,"runId":run_id,"executionId":request["executionId"],
                "worldId":request["worldId"],"frozenSha256":request["frozenSha256"]}
            self._publish_execution(self._execution_path("claims",run_id+".json"),claim)
            return receipt(True,None,self.execution_status(run_id))

    def finish_execution(self, run_id, request):
        identifier(run_id)
        if (type(request) is not dict or set(request) != {"executionId","cleanupConfirmed","reason"}
                or type(request["cleanupConfirmed"]) is not bool or type(request["reason"]) is not str
                or not 0 < len(request["reason"]) <= 1024):
            raise ValueError("invalid execution finish request")
        self._execution_id(request["executionId"])
        with self._execution_guard():
            claims, releases = self._execution_ledgers()
            claim = claims.get(run_id)
            if claim is None or claim["executionId"] != request["executionId"]:
                raise ValueError("finish differs from admitted execution")
            if run_id in releases and (request["cleanupConfirmed"] is not True or request["reason"] != releases[run_id]["reason"]):
                raise FileExistsError("execution release retry differs")
            status = self.execution_status(run_id)
            reason = ("cleanup-unconfirmed" if not request["cleanupConfirmed"] else "terminal-seal-unconfirmed" if status["result"] is None
                else "sealed-cleanup-unconfirmed" if status["result"].get("cleanup",{}).get("confirmed") is not True
                or status["result"].get("cleanup",{}).get("errors") != [] else
                "sealed-world-restoration-unconfirmed" if not self._world_restoration_confirmed(status["result"],claim["worldId"]) else None)
            if reason is None:
                release = {"contractVersion":EXECUTION_RELEASE_VERSION,**{key:claim[key] for key in ("runId","executionId","worldId","frozenSha256")},
                    "claimSha256":digest(claim),"sealSha256":status["sealSha256"],"cleanupConfirmed":True,"reason":request["reason"]}
                if run_id in releases and canonical(releases[run_id]) != canonical(release):
                    raise FileExistsError("execution release retry differs")
                self._publish_execution(self._execution_path("releases",run_id+".json"),release)
                status = self.execution_status(run_id)
            return {"contractVersion":"aw-hil.exam-execution-finish-receipt/1","runId":run_id,
                "executionId":request["executionId"],"released":status["released"],"reason":reason,
                "execution":status,"productionAccepted":False}

    def _frozen_payload(self, run_id, document):
        if type(document) is not dict:
            raise ValueError("frozen execution must be an object")
        if document.get("runId") != run_id or document.get("contractVersion") not in {"aw-hil.exam-run/1", "aw-hil.exam-run/2"}:
            raise ValueError("frozen exam identity/version mismatch")
        if document.get("contractVersion") == "aw-hil.exam-run/2":
            safety, determinism = document.get("safetyObservation"), document.get("determinism")
            if (not isinstance(safety,dict) or safety.get("contractVersion") != "aw-hil.safety-plan/2"
                    or not isinstance(determinism,dict) or determinism.get("contractVersion") != "aw-hil.determinism/2"
                    or type(determinism.get("seed")) is not int or not 0 <= determinism["seed"] <= 0xffffffff):
                raise ValueError("exam-run/2 requires frozen safety plan and determinism contract")
            validate_safety_plan(safety)
        payload = canonical(document)
        if len(payload) > MAX_DOCUMENT_BYTES: raise ValueError("frozen exam too large")
        return payload

    def freeze(self, run_id, document):
        payload = self._frozen_payload(run_id, document)
        with self._lock:
            publish(self._directory(run_id) / "frozen.json", payload)
        return {"runId": run_id, "frozenSha256": hashlib.sha256(payload).hexdigest(), "productionAccepted": False}

    def blob(self, run_id, vehicle_id, frame, input_id, payload, metadata):
        if type(frame) is not int or frame < 0 or not isinstance(payload, bytes) or not 0 <= len(payload) <= MAX_BLOB_BYTES:
            raise ValueError("invalid binary frame payload")
        identifier(vehicle_id); identifier(input_id)
        encoding = metadata.get("encoding")
        if not isinstance(encoding, str) or not encoding or len(encoding) > 128:
            raise ValueError("explicit payload encoding required")
        directory = self._directory(run_id)
        if not (directory / "frozen.json").is_file() or (directory / "sealed.json").exists():
            raise ValueError("Run not open for binary evidence")
        sha = hashlib.sha256(payload).hexdigest()
        with self._lock:
            publish(directory / "blobs" / (sha + ".bin"), payload)
            reference = {"uri": f"artifact://{run_id}/blobs/{sha}", "bytes": len(payload), "sha256": sha, "encoding": encoding}
            publish(directory / "refs" / vehicle_id / f"{frame:016d}-{input_id}.json", canonical(reference))
        return reference

    def read_blob(self, run_id, sha):
        if not isinstance(sha, str) or not _SHA.fullmatch(sha):
            raise ValueError("invalid binary digest")
        path = self._directory(run_id) / "blobs" / (sha + ".bin")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != sha:
            raise ValueError("binary evidence corrupted")
        return raw

    def append_frame(self, run_id, frame):
        if (frame.get("runId") != run_id or frame.get("contractVersion") != "aw-hil.exam-evidence-frame/1"
                or type(frame.get("frameId")) is not int or frame["frameId"] < 0):
            raise ValueError("frame identity/version mismatch")
        if (not {"contractVersion", "runId", "frameId", "simTimeSec", "worldId", "vehicles"} <= frame.keys()
                or set(frame)-{"contractVersion", "runId", "frameId", "simTimeSec", "worldId", "vehicles", "authoringFrame", "cloudExchange", "safetyVerdictCheckpoint"}
                or type(frame["simTimeSec"]) not in (float, int) or not math.isfinite(frame["simTimeSec"]) or frame["simTimeSec"] < 0
                or not isinstance(frame["worldId"], str) or not frame["worldId"].isdigit()
                or not isinstance(frame["vehicles"], list) or not 1 <= len(frame["vehicles"]) <= 4):
            raise ValueError("complete bounded native evidence frame required")
        directory = self._directory(run_id)
        with self._lock:
            if not (directory / "frozen.json").is_file() or (directory / "sealed.json").exists():
                raise ValueError("Run not open")
            claims, _ = self._execution_ledgers()
            claim = claims.get(run_id)
            if claim is not None and frame["worldId"] != claim["worldId"]:
                raise ValueError("frame world differs from admitted execution")
            frozen = json.loads((directory / "frozen.json").read_bytes())
            if "safetyVerdictCheckpoint" in frame:
                validate_safety_verdict_checkpoint(frame["safetyVerdictCheckpoint"], frame)
            objects = {obj["id"]: obj for obj in frozen["objects"]}
            events = self.events(run_id)
            expected_vehicles = set(frozen["testedVehicleIds"]) if frozen.get("mode")=="cloud-four" else {obj["id"] for obj in frozen["scenario"]["actors"] if obj["role"] == "ego"}
            if len({v.get("vehicleId") for v in frame["vehicles"]}) != len(frame["vehicles"]) or {v.get("vehicleId") for v in frame["vehicles"]} != expected_vehicles:
                raise ValueError("frozen vehicle evidence set differs")
            if frozen.get("mode")=="cloud-four":
                verify_cloud_exchange(frame, frozen, expected_vehicles)
            if "authoringFrame" in frame:
                authored = frame["authoringFrame"]
                if (type(authored) is not dict or authored.get("frame") != frame["frameId"]+1
                        or type(authored.get("simulationTime")) not in (int,float)
                        or not math.isclose(authored["simulationTime"], frame["simTimeSec"]+.05, abs_tol=1e-6, rel_tol=0)):
                    raise ValueError("authoring frame is not the confirmed next native frame")
                script = authored.get("sceneScript")
                if script is not None and (type(script) is not dict or script.get("schemaVersion") != "aw-hil.scene-script-frame/2"
                        or script.get("runId") != run_id or script.get("frameId") != authored["frame"]
                        or script.get("inputFrameId") != frame["frameId"] or script.get("simTimeSec") != authored["simulationTime"]):
                    raise ValueError("sceneScript differs from confirmed authoring frame")
            previous = sorted((directory / "frames").glob("*.json")) if (directory / "frames").exists() else []
            name = f"{frame['frameId']:016d}.json"
            target = directory / "frames" / name
            if previous and not target.exists():
                last = json.loads(previous[-1].read_bytes())
                if frame["frameId"] != last["frameId"] + 1 or frame["simTimeSec"] <= last["simTimeSec"]:
                    raise ValueError("nonconsecutive evidence frame or simulation clock")
            for vehicle in frame.get("vehicles", []):
                truth = vehicle.get("groundTruth")
                if (not isinstance(truth, dict) or truth.get("runId") != run_id
                        or truth.get("vehicleId") != vehicle["vehicleId"] or truth.get("contractVersion") != "aw-hil.ground-truth/1"
                        or truth.get("frameId") != frame["frameId"] or truth.get("simTimeSec") != frame["simTimeSec"]
                        or not {"ego", "objects", "trafficLights", "collisions", "coverage"} <= truth.keys()):
                    raise ValueError("ground truth is not from the exact Run frame")
                collision = truth["coverage"].get("collision", {})
                if "receipt" in collision:
                    validate_safety_receipt(collision["receipt"], truth, truth["collisions"])
                    if collision.get("complete") is not collision["receipt"]["complete"]:
                        raise ValueError("collision legacy and versioned completeness disagree")
                if frozen.get("contractVersion") == "aw-hil.exam-run/2":
                    geometry = truth["coverage"].get("geometry")
                    validate_geometry_observation(geometry, {**truth, "worldId": frame["worldId"]},
                                                  plan=frozen["safetyObservation"])
                    frozen_pairs = frozen["safetyObservation"]["geometry"].get("expectedPairs")
                    expected_pairs = ([pair for pair in frozen_pairs if pair.get("egoActorId") == vehicle["vehicleId"]]
                                      if isinstance(frozen_pairs, list) else None)
                    if not isinstance(expected_pairs, list) or geometry.get("expectedPairs") != expected_pairs:
                        raise ValueError("geometry expected roster differs from frozen safety plan")
                if previous and not target.exists():
                    prior_truth = next(v["groundTruth"] for v in last["vehicles"] if v["vehicleId"] == vehicle["vehicleId"])
                    validate_safety_continuity(prior_truth, truth)
                seen = set()
                vehicle_objects = effective_objects(frozen, vehicle["vehicleId"], frame["frameId"], events)
                expected_objects = set(vehicle_objects)
                if type(vehicle.get("exchanges")) is not list:
                    raise ValueError("algorithm exchange list required")
                for exchange in vehicle.get("exchanges", []):
                    obj = vehicle_objects.get(exchange.get("algorithmId"))
                    if obj is None or obj["id"] in seen or exchange.get("configurationHash") != obj["configurationHash"] or exchange.get("implementationVersion") != obj["version"]:
                        raise ValueError("algorithm evidence differs from frozen object version")
                    seen.add(obj["id"])
                    request, response = exchange["input"], exchange["output"]
                    for identity in ("runId", "vehicleId", "frameId", "simTimeSec"):
                        expected = run_id if identity == "runId" else vehicle["vehicleId"] if identity == "vehicleId" else frame["frameId"]
                        if identity == "simTimeSec": expected = frame["simTimeSec"]
                        if request.get(identity) != expected or response is not None and response.get(identity) != expected:
                            raise ValueError("algorithm evidence frame identity differs")
                    no_ground_truth(request)
                    validate_input_frame(request, obj["type"], obj["selectedInputs"])
                    if "deadlineMs" in obj and request["deadlineMs"] != obj["deadlineMs"]:
                        raise ValueError("exchange deadline differs from frozen object")
                    if response is not None: validate_output(response, request, obj["type"], obj.get("outputMode"))
                    elif exchange.get("status") != "rejected" or not exchange.get("reason"):
                        raise ValueError("missing output requires explicit rejected receipt")
                    if type(exchange.get("latencyMs")) not in (float,int) or not math.isfinite(exchange["latencyMs"]) or exchange["latencyMs"] < 0:
                        raise ValueError("finite measured exchange latency required")
                    if exchange.get("status") not in {"ok", "rejected"}:
                        raise ValueError("explicit exchange status required")
                    if exchange["status"] == "ok" and (response is None or response["status"] != "ok" or exchange["latencyMs"] > request["deadlineMs"]):
                        raise ValueError("exchange success requires timely accepted output")
                    if exchange["status"] == "rejected" and (type(exchange.get("reason")) is not str or not exchange["reason"]):
                        raise ValueError("rejected exchange requires a reason")
                    hardware=[r["hardwareEvidence"]for r in exchange.get("receipts",[])if type(r)is dict and "hardwareEvidence"in r]
                    binding=obj.get("hardwareBinding")
                    if binding is not None and not hardware:raise ValueError("frozen HIL controller is missing hardware frame evidence")
                    if binding is None and hardware:raise ValueError("hardware evidence supplied without frozen HIL binding")
                    for evidence in hardware:
                        validate_hil_evidence(evidence,request,binding=binding)
                        if exchange['status']=='ok'and evidence['status']!='ok':raise ValueError('successful exchange conflicts with rejected hardware evidence')
                        if evidence["mappingSha256"]!=binding["mappingSha256"]:raise ValueError("hardware mapping digest differs from frozen device")
                if seen != expected_objects:
                    raise ValueError("frozen algorithm exchange coverage differs")
                control = vehicle.get("control", {})
                if set(control) != {"throttle","brake","steer"} or any(type(v) not in (int,float) or not math.isfinite(v) or not (-1 if k=="steer" else 0) <= v <= 1 for k,v in control.items()):
                    raise ValueError("bounded applied controls required")
                if control["throttle"] > 0 and control["brake"] > 0:
                    raise ValueError("simultaneous applied throttle and brake")
                if "controlReadback" in vehicle:
                    readback = vehicle["controlReadback"]
                    if (type(readback) is not dict or set(readback) != {"nativeFrameId", "throttle", "brake", "steer"}
                            or type(readback["nativeFrameId"]) is not int or readback["nativeFrameId"] != frame["frameId"]+1
                            or any(type(readback[k]) not in (int,float) or not math.isfinite(readback[k])
                                or abs(readback[k]-control[k]) > 1e-5 for k in control)):
                        raise ValueError("native control readback differs from confirmed next frame")
                direct_outputs = [e["output"]["control"] for e in vehicle["exchanges"]
                    if e["status"] == "ok" and e["output"] is not None and "control" in e["output"]]
                if direct_outputs and (len(direct_outputs) != 1 or any(abs(direct_outputs[0][k]-control[k]) > 1e-5 for k in control)):
                    raise ValueError("applied control differs from the accepted controller output")
                if frozen.get("mode") == "cloud-four":
                    cloud = frame["cloudExchange"]
                    native_ack = next(a for a in cloud["nativeAck"]["request"]["acks"] if a["vehicleId"] == vehicle["vehicleId"])
                    if native_ack["accepted"] and ("controlReadback" not in vehicle or not direct_outputs):
                        raise ValueError("accepted cloud native ACK lacks archived native controller readback")
                    command = next(c for c in cloud["output"]["commands"] if c["vehicleId"] == vehicle["vehicleId"])
                    for e in vehicle["exchanges"]:
                        if e["input"]["inputs"].get("target_speed", {}).get("data") != command["targetSpeedMps"]:
                            raise ValueError("cloud command target differs from per-car controller input")
                self._verify_refs(run_id, vehicle)
            for event in events:
                if event["frameId"] == frame["frameId"]:
                    verify_switch_evidence(event, frozen, self.frames(run_id), frame)
            raw = canonical(frame)
            if len(raw) > MAX_DOCUMENT_BYTES:
                raise ValueError("frame evidence document exceeds limit")
            publish(target, raw)
        return {"runId": run_id, "frameId": frame["frameId"], "sha256": hashlib.sha256(raw).hexdigest()}

    def _verify_refs(self, run_id, value):
        if isinstance(value, dict):
            if {"uri", "bytes", "sha256", "encoding"} <= value.keys():
                expected_uri = f"artifact://{run_id}/blobs/{value['sha256']}"
                if value["uri"] != expected_uri or len(self.read_blob(run_id, value["sha256"])) != value["bytes"]:
                    raise ValueError("data reference differs from archived bytes")
            for item in value.values():
                self._verify_refs(run_id, item)
        elif isinstance(value, list):
            for item in value:
                self._verify_refs(run_id, item)

    def seal(self, run_id, result):
        directory = self._directory(run_id)
        if result.get("runId") != run_id or result.get("status") not in {"completed", "failed", "stopped", "blocked"}:
            raise ValueError("invalid final Run status")
        with self._execution_guard():
            claims, _ = self._execution_ledgers()
            claim = claims.get(run_id)
            if claim is not None and result.get("executionId") != claim["executionId"]:
                raise ValueError("terminal result differs from admitted execution")
            frozen = json.loads((directory / "frozen.json").read_bytes())
            if frozen.get("contractVersion") == "aw-hil.exam-run/2" and result.get("status") == "completed":
                verify_determinism_application(frozen, result.get("determinismEvidence"))
            frames = self.frames(run_id)
            if any("safetyVerdictCheckpoint" in frame for frame in frames):
                if not all("safetyVerdictCheckpoint" in frame for frame in frames):
                    raise ValueError("safety verdict checkpoint missing from archived timeline")
                trace = SafetyVerdictTrace(frozen)
                for frame in frames:
                    original = {key: value for key, value in frame.items() if key != "safetyVerdictCheckpoint"}
                    expected = trace.observe(original)
                    if canonical(frame["safetyVerdictCheckpoint"]) != canonical(expected):
                        raise ValueError("safety verdict checkpoint differs from recomputed archived timeline")
            record = {"contractVersion": "aw-hil.exam-archive/1", "runId": run_id,
                      "frozenSha256": hashlib.sha256((directory / "frozen.json").read_bytes()).hexdigest(),
                      "frames": [{"frameId": row["frameId"], "sha256": digest(row)} for row in frames],
                      "incidents": self.incidents(run_id),
                      "events": self.events(run_id),
                      "result": deepcopy(result), "productionAccepted": False}
            publish(directory / "sealed.json", canonical(record))
        return deepcopy(record)

    def event(self, run_id, value):
        """Publish a validated handoff before its exact native effect frame."""
        validate_switch_event(value, run_id)
        with self._lock:
            directory = self._directory(run_id)
            if not (directory / "frozen.json").is_file() or (directory / "sealed.json").exists():
                raise ValueError("Run not open for immutable controller event")
            target = directory / "events" / (identifier(value["shadowId"])+".json")
            if target.exists():
                publish(target, canonical(value))
                return {"runId": run_id, "shadowId": value["shadowId"], "frameId": value["frameId"], "sha256": digest(value)}
            frozen = json.loads((directory / "frozen.json").read_bytes())
            frames, events = self.frames(run_id), self.events(run_id)
            if not frames or value["frameId"] != frames[-1]["frameId"]+1 or not math.isclose(value["simTimeSec"], frames[-1]["simTimeSec"]+.05, abs_tol=1e-6, rel_tol=0):
                raise ValueError("controller event must target exact next unarchived native frame")
            if any(e["vehicleId"] == value["vehicleId"] and e["frameId"] == value["frameId"] for e in events):
                raise ValueError("controller event slot already published")
            effective_objects(frozen, value["vehicleId"], value["frameId"], events+[value])
            verify_switch_evidence(value, frozen, frames)
            publish(target, canonical(value))
            return {"runId": run_id, "shadowId": value["shadowId"], "frameId": value["frameId"], "sha256": digest(value)}

    def events(self, run_id):
        values = [json.loads(p.read_bytes()) for p in (self._directory(run_id)/"events").glob("*.json")]
        return sorted(values, key=lambda e: (e["frameId"], e["vehicleId"], e["shadowId"]))

    def incident(self, run_id, value):
        if value.get("runId") != run_id or not isinstance(value.get("reason"), str) or not value["reason"]:
            raise ValueError("Run incident identity and failure reason required")
        raw = canonical(value)
        if len(raw) > MAX_DOCUMENT_BYTES: raise ValueError("incident too large")
        with self._lock:
            directory = self._directory(run_id)
            if not (directory / "frozen.json").is_file() or (directory / "sealed.json").exists():
                raise ValueError("Run not open")
            frozen=json.loads((directory/'frozen.json').read_bytes())
            if "safetyObservationTerminal" in value:
                terminal = value["safetyObservationTerminal"]
                if frozen.get("contractVersion") == "aw-hil.exam-run/2":
                    collision_sources = {source["participantId"]: source["sourceId"]
                        for source in frozen["safetyObservation"]["expectedSources"] if source["kind"] == "collision"}
                    if (value.get("vehicleId") not in collision_sources or type(terminal) is not dict
                            or terminal.get("sourceId") != collision_sources[value["vehicleId"]]):
                        raise ValueError("terminal safety observer differs from frozen collision source")
                else:
                    expected_vehicles = set(frozen.get("testedVehicleIds", [])) or {a["id"] for a in frozen["scenario"]["actors"] if a["role"] == "ego"}
                    if value.get("vehicleId") not in expected_vehicles:
                        raise ValueError("terminal safety observer vehicle differs from frozen scene")
                validate_safety_terminal(terminal, run_id, value["vehicleId"])
            for vehicle in value.get('vehicles',[]):
                objects=None
                for exchange in vehicle.get('exchanges',[]):
                    hardware=[r['hardwareEvidence']for r in exchange.get('receipts',[])if type(r)is dict and 'hardwareEvidence'in r]
                    if not hardware:continue
                    if objects is None:objects=effective_objects(frozen,vehicle['vehicleId'],value.get('frameId',0),self.events(run_id))
                    obj=objects.get(exchange.get('algorithmId'))
                    if obj is None or exchange.get('configurationHash')!=obj['configurationHash']or exchange.get('implementationVersion')!=obj['version']:
                        raise ValueError('incident algorithm differs from frozen version')
                    request=exchange['input']
                    for key in ('runId','frameId','simTimeSec'):
                        if request.get(key)!=value.get(key):raise ValueError('incident hardware input identity differs')
                    if request.get('vehicleId')!=vehicle['vehicleId']:raise ValueError('incident vehicle differs')
                    binding=obj.get('hardwareBinding')
                    if binding is None:raise ValueError('incident hardware evidence has no frozen device binding')
                    for observed in hardware:validate_hil_evidence(observed,request,binding=binding)
            publish(directory / "incidents" / (digest(value) + ".json"), raw)
        return {"sha256": digest(value)}

    def incidents(self, run_id):
        return [json.loads(p.read_bytes()) for p in sorted((self._directory(run_id) / "incidents").glob("*.json"))]

    def frames(self, run_id):
        directory = self._directory(run_id)
        return [json.loads(path.read_bytes()) for path in sorted((directory / "frames").glob("*.json"))]

    def archive(self, run_id):
        directory = self._directory(run_id)
        result = json.loads((directory / "sealed.json").read_bytes())
        frozen = json.loads((directory / "frozen.json").read_bytes())
        frames = self.frames(run_id)
        if result["frozenSha256"] != digest(frozen) or result["frames"] != [{"frameId": row["frameId"], "sha256": digest(row)} for row in frames]:
            raise ValueError("sealed Run archive hash mismatch")
        if result.get("incidents", []) != self.incidents(run_id): raise ValueError("sealed Run incidents differ")
        if result.get("events", []) != self.events(run_id): raise ValueError("sealed Run controller events differ")
        for frame in frames:
            self._verify_refs(run_id, frame)
        return {**result, "frozen": frozen, "timeline": frames}

    def archive_manifest(self, run_id):
        """Read the original seal/index without materializing its frame timeline."""
        directory = self._directory(run_id)
        def read(path, limit):
            if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
                raise ValueError("archive index file unavailable or exceeds bound")
            raw = path.read_bytes()
            if len(raw) > limit:
                raise ValueError("archive index file exceeds bound")
            value = json.loads(raw)
            if canonical(value) != raw:
                raise ValueError("archive index is not original canonical bytes")
            return value
        sealed = read(directory / "sealed.json", MAX_ARCHIVE_INDEX_BYTES)
        frozen = read(directory / "frozen.json", MAX_DOCUMENT_BYTES)
        if (sealed.get("contractVersion") != "aw-hil.exam-archive/1" or sealed.get("runId") != run_id
                or sealed.get("productionAccepted") is not False or frozen.get("runId") != run_id
                or sealed.get("frozenSha256") != digest(frozen)):
            raise ValueError("sealed Run archive identity/hash mismatch")
        rows = sealed.get("frames")
        if type(rows) is not list or len(rows) > MAX_ARCHIVE_FRAMES:
            raise ValueError("archive frame index exceeds bound")
        previous = -1
        names = []
        for row in rows:
            if (type(row) is not dict or set(row) != {"frameId", "sha256"}
                    or type(row["frameId"]) is not int or row["frameId"] <= previous
                    or not isinstance(row["sha256"], str) or not _SHA.fullmatch(row["sha256"])):
                raise ValueError("invalid sealed frame index")
            previous = row["frameId"]
            names.append(f"{previous:016d}.json")
        if names != [p.name for p in sorted((directory / "frames").glob("*.json"))]:
            raise ValueError("sealed Run frame files differ from index")
        if sealed.get("incidents", []) != self.incidents(run_id) or sealed.get("events", []) != self.events(run_id):
            raise ValueError("sealed Run incident/controller records differ")
        result = {"contractVersion": "aw-hil.exam-archive-manifest/1", "runId": run_id,
                  "sealSha256": digest(sealed), "frameCount": len(rows),
                  "archive": {**sealed, "frozen": frozen}, "productionAccepted": False}
        if len(canonical(result)) > MAX_ARCHIVE_INDEX_BYTES:
            raise ValueError("archive manifest exceeds bounded response")
        return result

    def archive_page(self, run_id, seal_sha256, offset=0, limit=32):
        """Immutable offset page; every returned frame is checked against the seal."""
        if (not isinstance(seal_sha256, str) or not _SHA.fullmatch(seal_sha256)
                or type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 32):
            raise ValueError("invalid archive page cursor/bound")
        manifest = self.archive_manifest(run_id)
        if manifest["sealSha256"] != seal_sha256:
            raise ValueError("archive seal differs from requested page")
        entries = manifest["archive"]["frames"]
        if offset > len(entries):
            raise ValueError("archive page offset exceeds sealed index")
        timeline, size = [], 0
        for entry in entries[offset:offset + limit]:
            path = self._directory(run_id) / "frames" / f"{entry['frameId']:016d}.json"
            if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_DOCUMENT_BYTES:
                raise ValueError("frame evidence file unavailable or exceeds bound")
            raw = path.read_bytes()
            if len(raw) > MAX_DOCUMENT_BYTES:
                raise ValueError("frame evidence exceeds bound")
            frame = json.loads(raw)
            if (frame.get("runId") != run_id or frame.get("frameId") != entry["frameId"]
                    or canonical(frame) != raw or hashlib.sha256(raw).hexdigest() != entry["sha256"]):
                raise ValueError("sealed Run archive frame hash/identity mismatch")
            if timeline and size + len(raw) > MAX_DOCUMENT_BYTES:
                break
            self._verify_refs(run_id, frame)
            timeline.append(frame); size += len(raw)
        next_offset = offset + len(timeline)
        result = {"contractVersion": "aw-hil.exam-archive-page/1", "runId": run_id,
                  "sealSha256": seal_sha256, "offset": offset, "nextOffset": next_offset,
                  "frameCount": len(entries), "done": next_offset == len(entries),
                  "timeline": timeline, "productionAccepted": False}
        if len(canonical(result)) > MAX_ARCHIVE_PAGE_BYTES:
            raise ValueError("archive page exceeds bounded response")
        return result
