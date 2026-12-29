"""Six-object registry, checked immutable bindings and bounded execution leases."""
from __future__ import annotations
from copy import deepcopy
import json
import hashlib
import os
from pathlib import Path
import re
import tempfile
import threading
import time
import uuid

from cluster_runtime.exam_contracts import (ContractError, EXAM_VERSION, HEADER_FIELDS, OBJECT_TYPES, CLOUD_POLICY_VERSIONS, canonical_hash,
    contract_for, identifier, keys, no_ground_truth, number, output_header, safe_stop, validate_header, validate_input_frame, validate_output)
from cluster_runtime.input_catalog import CATALOG, fixed_check_frame, get_input_catalog, select_frame_inputs, validate_selected_inputs
try:
    from ..infrastructure.exam_adapters import AdapterError, AdapterBlocked, make_adapter
    from .exam_switching import ShadowSwitching
except ImportError:
    from infrastructure.exam_adapters import AdapterError, AdapterBlocked, make_adapter
    from application.exam_switching import ShadowSwitching

STATES = {"registered", "checking", "ready", "bound", "running", "released", "failed", "offline"}
MAX_REGISTRATIONS = 1000


def public_failure_detail(value):
    detail=str(value).replace('\r',' ').replace('\n',' ')[:512]
    detail=re.sub(r'(?i)bearer\s+\S+','Bearer [redacted]',detail)
    return re.sub(r'(?i)((?:token|password|secret|credential|api[_-]?key)\s*[:=]\s*)[^\s,;]+',r'\1[redacted]',detail)


def validate_registration(payload, available_inputs=None):
    keys(payload, {"name", "type", "contractVersion", "implementationVersion", "transport", "selectedInputs", "timeoutMs", "resource", "outputMode"}, {"policyVersion"}, field="registration")
    if (type(payload["name"]) is not str or not payload["name"].strip() or len(payload["name"])>160
            or any(ord(char)<32 for char in payload["name"])):raise ContractError("invalid_name","bounded nonempty display name required")
    identifier(payload["implementationVersion"], "implementationVersion")
    kind = payload["type"]
    if "policyVersion" in payload and (kind != "cloud_control" or payload["policyVersion"] not in CLOUD_POLICY_VERSIONS):
        raise ContractError("invalid_cloud_policy", "explicit supported cloud-only policyVersion required")
    if payload["contractVersion"] != contract_for(kind): raise ContractError("contract_version", "six-object version mismatch")
    number(payload["timeoutMs"], 1, 30000, "timeoutMs")
    expected = {"perception": "objects", "localization": "pose", "planning": "trajectory", "control": "control", "cloud_control": "commands"}
    if payload["outputMode"] not in ({"control", "trajectory"} if kind == "end_to_end" else {expected[kind]}):
        raise ContractError("invalid_output_mode", kind)
    selected = validate_selected_inputs(kind, payload["selectedInputs"], available_inputs)
    r = payload["resource"]
    keys(r, {"cpuCores", "memoryMb", "gpuCount"}, field="resource")
    number(r["cpuCores"], .1, 64, "cpuCores")
    if type(r["memoryMb"]) is not int or not 32 <= r["memoryMb"] <= 262144: raise ContractError("invalid_resource", "memoryMb")
    if type(r["gpuCount"]) is not int or not 0 <= r["gpuCount"] <= 8: raise ContractError("invalid_resource", "gpuCount")
    t = payload["transport"]
    if type(t) is not dict: raise ContractError("invalid_transport", "object required")
    transport = t.get("kind")
    if transport == "process":
        keys(t, {"kind", "command"}, {"cwd"}, field="process transport")
        command = t["command"]
        if (type(command) is not list or not 1 <= len(command) <= 64 or any(type(x) is not str or not x or len(x) > 4096 for x in command)
                or not Path(command[0]).is_absolute()): raise ContractError("invalid_transport", "absolute executable argv, never shell")
        if "cwd" in t and (not Path(t["cwd"]).is_absolute() or not Path(t["cwd"]).is_dir()): raise ContractError("invalid_transport", "cwd")
    elif transport in {"grpc", "hil"}:
        required = {"kind", "target", "caFile", "certFile", "keyFile", "tokenFile"} if transport == "grpc" else {"kind", "url", "caFile", "certFile", "keyFile", "tokenFile", "deviceId", "deviceConfigurationHash", "mappingVersion"}
        keys(t, required, field="gateway transport")
        if transport == "grpc":
            if type(t["target"]) is not str or not re.fullmatch(r"[A-Za-z0-9.-]+:[0-9]{1,5}", t["target"]): raise ContractError("invalid_transport", "host:port required")
        else:
            if kind != "control" or payload["outputMode"] != "control": raise ContractError("hil_control_only", "HIL gateway binds control output only")
            from urllib.parse import urlsplit
            url = urlsplit(t["url"])
            if url.scheme != "https" or not url.hostname or not url.port or url.path not in ("", "/") or url.username or url.password or url.query or url.fragment: raise ContractError("invalid_transport", "verified HIL gateway HTTPS origin required")
            identifier(t["deviceId"]); identifier(t["mappingVersion"])
            if type(t["deviceConfigurationHash"]) is not str or not re.fullmatch(r"[0-9a-f]{64}", t["deviceConfigurationHash"]): raise ContractError("invalid_transport", "deviceConfigurationHash")
        for key in ("caFile", "certFile", "keyFile", "tokenFile"):
            if type(t[key]) is not str or not Path(t[key]).is_absolute(): raise ContractError("invalid_transport", key)
    elif transport == "container":
        keys(t, {"kind", "image"}, {"args"}, field="container transport")
        if type(t["image"]) is not str or not re.fullmatch(r"[a-zA-Z0-9._/:@-]+@sha256:[0-9a-f]{64}", t["image"]): raise ContractError("invalid_transport", "immutable image digest required")
        if "args" in t and (type(t["args"]) is not list or len(t["args"]) > 64 or any(type(x) is not str or len(x) > 2048 for x in t["args"])): raise ContractError("invalid_transport", "args")
    else: raise ContractError("invalid_transport", "process/grpc/container/hil only")
    no_ground_truth(payload)
    normalized = {**deepcopy(payload), "selectedInputs": selected}
    if transport == "process":
        normalized["transport"]["cwd"] = str(Path(t.get("cwd", Path.cwd())).resolve())
    return normalized


def implementation_artifacts(config):
    if config["transport"]["kind"] != "process": return []
    artifacts = []
    directory = Path(config["transport"].get("cwd", Path.cwd()))
    for argument in config["transport"]["command"]:
        path = Path(argument)
        if not path.is_absolute(): path = directory / path
        if path.is_file():
            path = path.resolve()
            with path.open("rb") as source: digest = hashlib.file_digest(source, "sha256").hexdigest()
            artifacts.append({"path": str(path), "bytes": path.stat().st_size, "sha256": digest})
    return artifacts


class ExamRegistry(ShadowSwitching):
    """Configuration persists; worker processes and leases are always local owned resources."""
    def __init__(self, data_dir=None, *, adapter_factory=make_adapter, slots=4, cpu_cores=16., memory_mb=32768, gpu_count=0, available_inputs=None):
        if type(slots) is not int or not 1 <= slots <= 64: raise ValueError("slots must be 1..64")
        self.directory = Path(data_dir) if data_dir is not None else None
        self.adapter_factory, self.capacity = adapter_factory, slots
        self.resources = dict(cpuCores=cpu_cores, memoryMb=memory_mb, gpuCount=gpu_count)
        self.available_inputs = deepcopy(available_inputs) if available_inputs is not None else {k: 20. for k,v in CATALOG.items() if not v["isGroundTruth"]}
        self.records, self.compositions, self.leases = {}, {}, {}
        self.checks = {}
        self.shadows = {}
        self.lock = threading.RLock()
        if self.directory and (self.directory / "registry.json").is_file():
            raw = json.loads((self.directory / "registry.json").read_bytes())
            for record in raw.get("algorithms", []):
                config = validate_registration(record["configuration"], self.available_inputs)
                self.records[record["id"]] = {**record, "configuration": config, "state": "registered", "check": None}
            self.compositions = {r["id"]: r for r in raw.get("compositions", [])}

    def _save(self):
        if self.directory is None: return
        self.directory.mkdir(parents=True, exist_ok=True)
        content = json.dumps({"contractVersion": EXAM_VERSION, "algorithms": list(self.records.values()), "compositions": list(self.compositions.values())}, allow_nan=False, sort_keys=True, indent=2)
        fd, path = tempfile.mkstemp(prefix="registry-", suffix=".tmp", dir=self.directory)
        try:
            with os.fdopen(fd, "w", encoding="utf8") as handle: handle.write(content)
            os.replace(path, self.directory / "registry.json")
        finally:
            Path(path).unlink(missing_ok=True)

    def _record(self, algorithm_id):
        if algorithm_id not in self.records: raise KeyError("algorithm_not_found")
        return self.records[algorithm_id]

    def public(self, record):
        config = deepcopy(record["configuration"])
        t = config["transport"]
        config["transport"] = {"kind": t["kind"], "configured": True, **({"deviceId": t["deviceId"]} if t.get("deviceId") else {})}
        result={"id": record["id"], "state": record["state"], "configuration": config, "configurationHash": record["configurationHash"], "type": config["type"], "implementationVersion": config["implementationVersion"], "selectedInputs": deepcopy(config["selectedInputs"]), "deadlineMs": config["timeoutMs"], "outputMode": config["outputMode"], "check": deepcopy(record.get("check")), "productionAccepted": False}
        if "policyVersion" in config: result["policyVersion"] = config["policyVersion"]
        if t["kind"]=="hil" and (record.get("check")or{}).get("status")=="ready":
            checked=record["check"]["checks"][0]
            result["hardwareBinding"]={key:checked[key] for key in ("deviceId","deviceConfigurationHash","mappingVersion","mappingSha256")}
        return result

    def register(self, payload):
        config = validate_registration(payload, self.available_inputs)
        artifacts = implementation_artifacts(config)
        with self.lock:
            if len(self.records) >= MAX_REGISTRATIONS: raise ContractError("registry_full", "registration limit")
            identity = str(uuid.uuid4())
            record = dict(id=identity, configuration=config, implementationArtifacts=artifacts, configurationHash=canonical_hash({"configuration": config, "implementationArtifacts": artifacts}), state="registered", check=None)
            self.records[identity] = record
            self._save()
            return self.public(record)

    def list_algorithms(self):
        with self.lock: return [self.public(r) for r in self.records.values()]

    def get(self, identity):
        with self.lock: return self.public(self._record(identity))

    def _admit_workers(self, workers):
        """Called under the registry lock; cleanup still owns its reservation."""
        reserved = [worker for lease in self.leases.values() if not lease["released"] for worker in lease["workers"]]
        reserved.extend(self.checks.values())
        if len(reserved) + len(workers) > self.capacity:
            raise ContractError("slot_pool_busy", "no execution slots available")
        if any(sum(worker["resource"][key] for worker in reserved + workers) > limit for key, limit in self.resources.items()):
            raise ContractError("resource_exhausted", "declared pool resource budget")

    @staticmethod
    def _close_workers(workers):
        errors = []
        for worker in workers:
            adapter = worker.get("adapter")
            if adapter is None: continue
            try:
                if adapter.close() is False: errors.append("adapter did not confirm resource cleanup")
            except Exception as exc:
                errors.append(public_failure_detail(getattr(exc, "detail", type(exc).__name__)))
        return errors

    def _finish_check(self, record, reservation, result):
        errors = self._close_workers([reservation])
        result["resourceReleaseConfirmed"] = not errors
        if errors:
            result.update(status="failed", code="resource_release_unconfirmed", reason="; ".join(errors))
        with self.lock:
            reservation["active"] = False
            if not errors: self.checks.pop(record["id"], None)
            record["state"] = "ready" if result["status"] == "ready" else "offline" if result["status"] == "blocked" else "failed"
            record["check"] = result
            self._save()
            return self.public(record)

    def check(self, identity):
        with self.lock:
            record = self._record(identity)
            if record["state"] in {"bound", "running", "checking"}: raise ContractError("algorithm_busy", "cannot check a bound/running object")
            config = deepcopy(record["configuration"])
            reservation = self.checks.get(identity)
            retry_cleanup = reservation is not None
            if reservation is not None:
                if reservation["active"]: raise ContractError("algorithm_busy", "check cleanup is in progress")
                reservation["active"] = True
            else:
                reservation = {"algorithmId": identity, "resource": config["resource"], "adapter": None, "active": True}
                self._admit_workers([reservation])
                self.checks[identity] = reservation
            record["state"] = "checking"
        if retry_cleanup:
            result = {**deepcopy(record["check"]), "status": "failed", "reason": "previous worker cleanup retried; repeat the fixed-frame check before binding"}
            return self._finish_check(record, reservation, result)
        adapter = None
        checked = []
        try:
            if implementation_artifacts(config) != record.get("implementationArtifacts", []): raise AdapterError("implementation_changed", "register a new immutable implementation version")
            adapter = self.adapter_factory({**config, "id": identity})
            reservation["adapter"] = adapter
            request = fixed_check_frame(config["type"], config["selectedInputs"])
            if config["transport"]["kind"] == "hil":
                physical = adapter.check()
                result = {"status": "ready", "fixtureOnly": False, "checks": [physical], "resourceReleaseConfirmed": False, "restartRecoveryChecked": False}
            for frame_id in (() if config["transport"]["kind"] == "hil" else (1, 2, 3)):
                if frame_id == 3:
                    adapter.close()
                    reservation["adapter"] = None
                    adapter = self.adapter_factory({**config, "id": identity})
                    reservation["adapter"] = adapter
                request["frameId"] = frame_id
                request["simTimeSec"] = (frame_id - 1) * .05
                request["deadlineMs"] = config["timeoutMs"]
                for value in request["inputs"].values(): value.update(frameId=frame_id, simTimeSec=request["simTimeSec"])
                start = time.monotonic()
                reply = adapter.exchange(request, config["timeoutMs"] / 1000.)
                if (time.monotonic() - start) * 1000 > config["timeoutMs"]: raise AdapterError("timeout", "fixed frame deadline exceeded")
                valid = validate_output(reply, request, config["type"], config["outputMode"])
                if valid["status"] != "ok": raise AdapterError("check_rejected", valid["reason"])
                checked.append({"frameId": frame_id, "inputHash": canonical_hash(request), "outputHash": canonical_hash(valid)})
            if config["transport"]["kind"] != "hil":
                result = {"status": "ready", "fixtureOnly": True, "checks": checked, "resourceReleaseConfirmed": False, "restartRecoveryChecked": True}
        except Exception as exc:
            result = {"status": "blocked" if isinstance(exc, AdapterBlocked) else "failed", "fixtureOnly": True,
                      "code": getattr(exc, "code", "adapter_error"), "reason": getattr(exc, "detail", type(exc).__name__), "checks": checked, "resourceReleaseConfirmed": False}
        return self._finish_check(record, reservation, result)

    def create_composition(self, payload):
        keys(payload, {"mode", "algorithms"}, field="composition")
        mode, identities = payload["mode"], payload["algorithms"]
        if mode not in {"single", "full_stack", "end_to_end", "cloud_four_vehicle"} or type(identities) is not list or not 1 <= len(identities) <= 8 or len(set(identities)) != len(identities):
            raise ContractError("invalid_composition", "mode or unique algorithm list")
        with self.lock:
            records = [self._record(i) for i in identities]
            kinds = [r["configuration"]["type"] for r in records]
            if mode == "single" and len(kinds) != 1 or mode == "full_stack" and kinds != ["perception", "localization", "planning", "control"]:
                raise ContractError("invalid_composition", "ordered stages do not match mode")
            if mode == "end_to_end" and not (kinds == ["end_to_end"] and records[0]["configuration"]["outputMode"] == "control" or kinds == ["end_to_end", "control"] and records[0]["configuration"]["outputMode"] == "trajectory"):
                raise ContractError("invalid_composition", "end-to-end output routing mismatch")
            if mode == "cloud_four_vehicle" and kinds != ["cloud_control", "control"]:
                raise ContractError("invalid_composition", "cloud plus vehicle control required")
            if any(r["state"] not in {"ready", "released"} or not r.get("check") or r["check"]["status"] != "ready" for r in records): raise ContractError("not_ready", "all stages require current fixed-frame check")
            result = {"id": str(uuid.uuid4()), "mode": mode, "algorithms": list(identities),
                      "versions": [{"id": r["id"], "configurationHash": r["configurationHash"], "implementationVersion": r["configuration"]["implementationVersion"]} for r in records]}
            result["configurationHash"] = canonical_hash(result)
            self.compositions[result["id"]] = result
            self._save()
            return deepcopy(result)

    def lease(self, payload):
        keys(payload, {"runId"}, {"algorithmId", "compositionId", "availableInputs"}, field="lease")
        identifier(payload["runId"], "runId")
        if ("algorithmId" in payload) == ("compositionId" in payload): raise ContractError("invalid_lease", "select one algorithm or composition")
        with self.lock:
            comp = self.compositions.get(payload.get("compositionId"))
            if "compositionId" in payload and comp is None: raise KeyError("composition_not_found")
            identities = comp["algorithms"] if comp else [payload["algorithmId"]]
            records = [self._record(i) for i in identities]
            available = payload.get("availableInputs", self.available_inputs)
            if not isinstance(available, (dict, list, tuple, set)): raise ContractError("invalid_capabilities", "availableInputs")
            for record in records:
                validate_selected_inputs(record["configuration"]["type"], record["configuration"]["selectedInputs"], available)
            artifact_checks=[(deepcopy(record["configuration"]),deepcopy(record.get("implementationArtifacts",[]))) for record in records]
        # Executable hashing and worker startup are I/O; they must not block
        # another live lease's global registry lookup or frame completion.
        for config,expected in artifact_checks:
            if implementation_artifacts(config)!=expected:raise ContractError("implementation_changed", "checked executable bytes changed; register a new version")
        with self.lock:
            copies = 4 if comp and comp["mode"] == "cloud_four_vehicle" else 1
            needed = len(records) + (3 if copies == 4 else 0)
            if any(r["state"] not in {"ready", "released", "bound", "running"} or not r.get("check") or r["check"]["status"] != "ready" for r in records):
                raise ContractError("not_ready", "fixed-frame health check required")
            workers = []
            for i, record in enumerate(records):
                for copy in range(4 if copies == 4 and i == 1 else 1):
                    config = deepcopy(record["configuration"])
                    workers.append({"algorithmId": record["id"], "configuration": config, "resource": config["resource"],
                        "adapter": None, "copy": copy})
            self._admit_workers(workers)
            lease_id = str(uuid.uuid4())
            frozen = {"runId": payload["runId"], "algorithms": [{"id": r["id"], "configurationHash": r["configurationHash"], "configuration": deepcopy(r["configuration"])} for r in records], "composition": deepcopy(comp)}
            lease = {"id": lease_id, "runId": payload["runId"], "workers": workers, "frozen": frozen, "hash": canonical_hash(frozen),
                     "released": False, "releasing": False, "initializing":True, "lock": threading.Lock(),
                     "releaseLock": threading.Lock(), "lastFrames": {}, "latestFrames": {}, "receipts": []}
            self.leases[lease_id] = lease
            for record in records:record["state"]="bound"
            # Reserved descriptors count against slots/resources before startup;
            # concurrent cold leases cannot overbook the pool.
        self._initialize_lease(lease, artifact_checks)
        with self.lock:
            if lease["released"] or lease["releasing"]: raise ContractError("lease_released", "lease cancelled during initialization")
            self._save()
            return {"leaseId": lease_id, "runId": payload["runId"], "frozenConfigHash": lease["hash"], "configurationHash": lease["hash"], "configurationHashes": {r["id"]: r["configurationHash"] for r in records}, "algorithms": [{"id": r["id"], "configurationHash": r["configurationHash"], "type": r["configuration"]["type"], "implementationVersion": r["configuration"]["implementationVersion"]} for r in records], "frozenInputs": [{"algorithmId": r["id"], "type": r["configuration"]["type"], "contractVersion": r["configuration"]["contractVersion"], "implementationVersion": r["configuration"]["implementationVersion"], "selectedInputs": deepcopy(r["configuration"]["selectedInputs"])} for r in records], "slots": needed}

    def _initialize_lease(self, lease, artifact_checks):
        workers = lease["workers"]
        try:
            for worker in workers:
                adapter=self.adapter_factory({**worker["configuration"],"id":str(uuid.uuid4())})
                with self.lock:
                    # Always retain the original instance, including a factory
                    # that finished after cancellation, until cleanup confirms.
                    worker["adapter"] = adapter
                    cancelled = lease["releasing"]
                if cancelled:
                    raise ContractError("lease_released","lease cancelled during initialization")
            # Startup is a lease operation, never charged to the first simulation frame.
            # Software workers verify a fixed frame; physical HIL only checks hardware status.
            for worker in workers:
                with self.lock:
                    if lease["releasing"]: raise ContractError("lease_released", "lease cancelled during warmup")
                config = worker["configuration"]
                if config["transport"]["kind"] == "hil": worker["adapter"].prepare_run(lease["runId"])
                else:
                    warm = fixed_check_frame(config["type"], config["selectedInputs"])
                    warm["deadlineMs"] = config["timeoutMs"]
                    warmed = validate_output(worker["adapter"].exchange(warm, config["timeoutMs"] / 1000.), warm, config["type"], config["outputMode"])
                    if warmed["status"] != "ok": raise AdapterError("warmup_rejected", "candidate rejected leased fixture")
            for config,expected in artifact_checks:
                if implementation_artifacts(config)!=expected:raise ContractError("implementation_changed","candidate implementation changed during initialization")
            with self.lock:
                if lease["releasing"]: raise ContractError("lease_released", "lease cancelled during warmup")
                lease["initializing"] = False
        except Exception:
            with self.lock: lease["initializing"] = False
            self.release(lease["id"])
            raise

    def release(self, lease_id):
        with self.lock:
            lease = self.leases.get(lease_id)
            if lease is None: raise KeyError("lease_not_found")
            if lease["released"]: return {"leaseId": lease_id, "released": True, "replayed": True}
            lease["releasing"] = True
        if not lease["releaseLock"].acquire(blocking=False): raise ContractError("slot_busy", "resource cleanup already in progress")
        try:
            with self.lock:
                if lease["initializing"]: raise ContractError("lease_initializing", "cancel requested; initializer still owns reserved resources")
            errors = []
            try: self._release_shadow_children(lease_id)
            except Exception as exc: errors.append(public_failure_detail(getattr(exc, "detail", type(exc).__name__)))
            errors.extend(self._close_workers(lease["workers"]))
            if errors: raise ContractError("resource_release_unconfirmed", "; ".join(errors))
            with self.lock:
                lease["released"] = True
                for worker in lease["workers"]:
                    identity = worker["algorithmId"]
                    active = any(not l["released"] and any(w["algorithmId"] == identity for w in l["workers"]) for l in self.leases.values())
                    self.records[identity]["state"] = "bound" if active else "released"
                self._save()
            return {"leaseId": lease_id, "released": True, "replayed": False}
        finally: lease["releaseLock"].release()

    def _stage(self, lease, worker, source, deadline):
        config = worker["configuration"]
        request = select_frame_inputs(source, config["type"], config["selectedInputs"])
        for row in config["selectedInputs"]:
            observed = request["inputs"].get(row["inputId"])
            if row["required"] and observed and observed["health"] != "healthy": raise ContractError("required_input_unhealthy", row["inputId"])
        timeout = min(config["timeoutMs"] / 1000., max(0., deadline - time.monotonic()))
        if timeout <= 0: raise AdapterError("timeout", "shared frame deadline exhausted")
        worker["hardwareRequest"]=deepcopy(request)
        worker.pop("pendingHardwareEvidence",None)
        try:
            reply = worker["adapter"].exchange(request, timeout)
        finally:
            take=getattr(worker["adapter"],"take_hardware_evidence",None)
            if take is not None:
                evidence=take()
                if evidence is not None:worker["pendingHardwareEvidence"]=evidence
        if lease["released"] or lease["releasing"]: raise AdapterError("lease_released", "released during outstanding frame")
        if time.monotonic() > deadline: raise AdapterError("timeout", "same-frame output arrived late")
        output = validate_output(reply, request, config["type"], config["outputMode"])
        if output["status"] != "ok":
            error=AdapterError("algorithm_rejected",public_failure_detail(output["reason"]))
            error.candidate_raw_hash=canonical_hash(output)
            error.candidate_output={**deepcopy(output),"reason":public_failure_detail(output["reason"])}
            error.candidate_request=request
            error.candidate_worker=worker
            raise error
        return request, output

    @staticmethod
    def _observation(source, input_id, data):
        meta = CATALOG[input_id]
        return {"frameId": source["frameId"], "simTimeSec": source["simTimeSec"], "health": "healthy", "data": deepcopy(data), "coordinate": meta["coordinate"], "unit": meta["unit"]}

    def execute(self, lease_id, frame, *, _deadline=None):
        with self.lock:
            lease = self.leases.get(lease_id)
            if lease is None: raise KeyError("lease_not_found")
            if lease["released"] or lease["releasing"]: raise ContractError("lease_released", "acquire a new checked binding")
            if lease.get("initializing"):raise ContractError("lease_initializing","cold-start lease is reserved but not ready")
        if not lease["lock"].acquire(blocking=False): raise ContractError("slot_busy", "no frame queue or cross-task reuse")
        start = time.monotonic(); receipts = []
        try:
            validate_header(frame); no_ground_truth(frame)
            if frame["runId"] != lease["runId"]: raise ContractError("frame_mismatch", "runId differs from lease")
            last = lease["lastFrames"].get(frame["vehicleId"])
            if last is not None and (frame["frameId"] <= last[0] or frame["simTimeSec"] <= last[1]): raise ContractError("stale_frame", "frame/time must increase")
            deadline = start + frame["deadlineMs"] / 1000.
            if _deadline is not None: deadline = min(deadline, _deadline)
            source = deepcopy(frame); output = None
            comp = lease["frozen"]["composition"]
            if comp and comp["mode"] == "cloud_four_vehicle":
                request, cloud = self._stage(lease, lease["workers"][0], source, deadline)
                receipts.append(self._receipt(lease, lease["workers"][0], request, cloud))
                vehicle_frames = source["inputs"].get("cloud_bsm", {}).get("data", {}).get("vehicles", [])
                controls, acks = [], []
                for vehicle, worker in zip(vehicle_frames, lease["workers"][1:]):
                    command = next(c for c in cloud["commands"] if c["vehicleId"] == vehicle["vehicleId"])
                    child = deepcopy(source); child["vehicleId"] = vehicle["vehicleId"]
                    ego = {"position": vehicle["position"], "orientation": {"roll": 0., "pitch": 0., "yaw": vehicle["headingRad"]}, "velocity": {"x": vehicle["speedMps"] * __import__("math").cos(vehicle["headingRad"]), "y": vehicle["speedMps"] * __import__("math").sin(vehicle["headingRad"]), "z": 0.}, "speedMps": vehicle["speedMps"]}
                    child["inputs"]["ego_state"] = self._observation(child, "ego_state", ego)
                    child["inputs"]["target_speed"] = self._observation(child, "target_speed", 0. if command["action"] in {"stop", "yield"} else command["targetSpeedMps"])
                    req, result = self._stage(lease, worker, child, deadline)
                    receipts.append(self._receipt(lease, worker, req, result)); controls.append(result)
                    acks.append({"vehicleId": vehicle["vehicleId"], "frameId": frame["frameId"], "accepted": True, "commandHash": canonical_hash(command)})
                output = {"cloud": cloud, "controls": controls, "acks": acks}
            else:
                for worker in lease["workers"]:
                    request, output = self._stage(lease, worker, source, deadline)
                    receipts.append(self._receipt(lease, worker, request, output))
                    kind = worker["configuration"]["type"]
                    if kind == "perception": source["inputs"]["perception_objects"] = self._observation(source, "perception_objects", output["objects"])
                    elif kind == "localization": source["inputs"]["localization_pose"] = self._observation(source, "localization_pose", {k: output[k] for k in ("pose", "velocityMps", "confidence")})
                    elif kind in {"planning", "end_to_end"} and "trajectory" in output:
                        source["inputs"]["planning_trajectory"] = self._observation(source, "planning_trajectory", {"behavior": output.get("behavior", "end-to-end"), "trajectory": output["trajectory"], "targetSpeedMps": output["targetSpeedMps"]})
            lease["lastFrames"][frame["vehicleId"]] = (frame["frameId"], frame["simTimeSec"])
            lease["latestFrames"][frame["vehicleId"]] = {"frameId": frame["frameId"], "inputHash": canonical_hash(frame),
                "outputHash": canonical_hash(output), "output": deepcopy(output), "deadline": deadline}
            result = {"contractVersion": EXAM_VERSION, "leaseId": lease_id, "status": "ok", "output": output, "safety": None, "receipts": receipts, "elapsedMs": (time.monotonic()-start)*1000., "frozenConfigHash": lease["hash"]}
            with self.lock:
                for worker in lease["workers"]: self.records[worker["algorithmId"]]["state"] = "running"
            return result
        except (ContractError, AdapterError, OSError, StopIteration) as exc:
            if hasattr(exc,"candidate_output"):
                refused=self._receipt(lease,exc.candidate_worker,exc.candidate_request,exc.candidate_output)
                refused.update(status="rejected",candidate_output=deepcopy(exc.candidate_output),rawOutputHash=exc.candidate_raw_hash,
                               reasonRedacted=exc.candidate_raw_hash!=refused["outputHash"])
                receipts.append(refused)
            for worker in lease["workers"]:
                evidence=worker.pop("pendingHardwareEvidence",None)
                if evidence is not None:
                    request=worker["hardwareRequest"]
                    receipts.append({"algorithmId":worker["algorithmId"],"implementationVersion":worker["configuration"]["implementationVersion"],
                        "type":worker["configuration"]["type"],"frameId":request["frameId"],"vehicleId":request["vehicleId"],
                        "inputHash":canonical_hash(request),"outputHash":None,"selectedInputs":deepcopy(worker["configuration"]["selectedInputs"]),
                        "status":"rejected","hardwareEvidence":deepcopy(evidence)})
            self.release(lease_id)
            reason = getattr(exc, "code", "adapter_error")
            with self.lock:
                for worker in lease["workers"]:
                    self.records[worker["algorithmId"]]["state"] = "failed"
                self._save()
            return {"contractVersion": EXAM_VERSION, "leaseId": lease_id, "status": "rejected", "reason": reason,
                    "detail":public_failure_detail(getattr(exc,"detail",type(exc).__name__)),
                    "output": None, "safety": safe_stop(frame, reason) if all(k in frame for k in ("runId", "vehicleId", "frameId", "simTimeSec")) else None,
                    "receipts": receipts, "released": True, "frozenConfigHash": lease["hash"]}
        finally:
            lease["lock"].release()

    @staticmethod
    def _receipt(lease, worker, request, output):
        result={"algorithmId": worker["algorithmId"], "implementationVersion": worker["configuration"]["implementationVersion"],
                "type": worker["configuration"]["type"], "frameId": request["frameId"], "vehicleId": request["vehicleId"],
                "inputHash": canonical_hash(request), "outputHash": canonical_hash(output), "selectedInputs": deepcopy(worker["configuration"]["selectedInputs"]), "status": "ok"}
        evidence=worker.pop("pendingHardwareEvidence",None)
        if evidence is not None:result["hardwareEvidence"]=deepcopy(evidence)
        return result

    execute_composition = execute

    def close(self):
        for identity in list(self.leases): self.release(identity)
