"""Prepare four independent loopback mTLS exam services; never touch CARLA.

The launcher owns credentials, dependency receipts and exact process records.
Read-only checks neither provision identities nor install packages/start workers.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import subprocess
import time
import uuid
from urllib.parse import quote

try:
    from . import launcher_runtime as runtime
    from . import local_exam_security as security
except ImportError:
    import launcher_runtime as runtime
    import local_exam_security as security

ROLES = {"algorithm": ("algorithm-runtime", 18101), "archive": ("archive", 18106),
         "cloud": ("cloud-control", 18102), "hil": ("hil-gateway", 18107)}
VERSION = "aw-hil.cluster/1"
GATEWAY = "http://127.0.0.1:8001"
IMPORTS = {"fastapi": "fastapi", "uvicorn": "uvicorn", "pillow": "PIL", "numpy": "numpy",
           "onnxruntime": "onnxruntime", "grpcio": "grpc", "protobuf": "google.protobuf"}


def _state(state_dir):
    return Path(state_dir).resolve() / "exam-services"


def _role(role):
    if role not in ROLES:
        raise ValueError("Unknown exam service role")
    return role


def _prepared(state_dir, *, complete=True):
    value = _json(_state(state_dir) / "prepared.json")
    if (type(value) is not dict or value.get("schemaVersion") != "aw-hil.local-exam-services/1"
            or not isinstance(value.get("root"), str) or type(value.get("services")) is not dict
            or value.get("productionAccepted") is not False
            or set(value["services"]) - set(ROLES)
            or (complete and set(value["services"]) != set(ROLES))):
        raise RuntimeError("Four independent exam service preparation receipts are incomplete or invalid")
    return value


def _json(path):
    return json.loads(Path(path).read_bytes())


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                                    allow_nan=False).encode("utf8")).hexdigest()


def _execution_key(state_dir):
    """Read the already-provisioned local key; never create or rotate it."""
    path = Path(state_dir).resolve() / "execution-key.txt"
    raw = runtime._read_key_bytes(path)
    if len(raw) > 4098:
        raise ValueError("Invalid execution key file length")
    try:
        key = runtime._valid_key(raw.decode("ascii").rstrip("\r\n"))
    except UnicodeError:
        raise ValueError("Invalid execution key file encoding") from None
    configured = os.environ.get("AW_HIL_CARLA_EXECUTION_KEY")
    if configured is not None:
        runtime._valid_key(configured)
        if not secrets.compare_digest(configured, key):
            raise ValueError("Configured execution key and the existing local key file differ")
    return key


def _gateway_request(method, path, key=None, payload=None):
    """One bounded loopback request with no redirect or credential forwarding."""
    if not isinstance(path, str) or not path.startswith("/") or "//" in path[1:]:
        raise ValueError("Invalid gateway control path")
    connection = http.client.HTTPConnection("127.0.0.1", 8001, timeout=3.)
    body = json.dumps(payload or {}, ensure_ascii=False).encode("utf8") if method == "POST" else None
    headers = {"Content-Type": "application/json"}
    if key is not None:
        headers["X-AIStar-Execution-Key"] = key
    try:
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        raw = response.read(4 * 1024 * 1024 + 1)
        if response.status != 200 or len(raw) > 4 * 1024 * 1024:
            raise RuntimeError("Gateway control HTTP response was not successful")
        value = json.loads(raw)
        if type(value) is not dict:
            raise ValueError("Gateway control response must be an object")
        return value
    except (http.client.HTTPException, OSError, UnicodeError, json.JSONDecodeError) as error:
        raise RuntimeError("Gateway control request failed") from error
    finally:
        connection.close()


def _safe_run_id(value):
    if (not isinstance(value, str) or not value or len(value) > 160
            or any(not 33 <= ord(character) <= 126 for character in value)):
        return None
    return value


def _gateway_execution_key_status(key):
    return _gateway_request("GET", "/api/engine/execution/status", key)


def _gateway_is_idle(key, execution=None):
    """Match the complete launcher idle gate, including manual/AI/queue state."""
    execution = _gateway_execution_key_status(key) if execution is None else execution
    gate = execution.get("mutationGate")
    if type(gate) is not dict:
        return False
    status = _gateway_request("GET", "/api/status")
    manual = _gateway_request("GET", "/api/manual-driving/traffic-review")
    queue = status.get("operation_queue") or {}
    tasks = (status.get("platform") or {}).get("tasks", [])
    if (type(manual) is not dict or type(queue) is not dict or not isinstance(tasks, list)
            or any(type(task) is not dict or not isinstance(task.get("status"), str) for task in tasks)):
        return False
    return (execution.get("enabled") is True and execution.get("inFlight") is False
            and execution.get("lease", True) is None and gate.get("owned") is False
            and gate.get("legacyInFlight") == gate.get("executionInFlight") == 0
            and gate.get("safetyLatched") is False and manual.get("active") is False
            and status.get("autopilot_enabled") is False and (status.get("ai_loop") or {}).get("enabled") is False
            and (status.get("safety") or {}).get("emergency_stop") is False
            and queue.get("pending_count") == 0 and queue.get("waiting") == []
            and all(op is None or op.get("status") in {"succeeded", "failed", "cancelled"}
                    for op in (queue.get("current"), status.get("operation")))
            and not any(task.get("status") in {"pending", "queued", "running"} for task in tasks))


def restart_probe(state_dir):
    """Perform one read-only restart gate probe; BAT owns retries and deadlines."""
    base = {"status": "forced-unconfirmed", "runId": None, "runStatus": None,
            "cleanupClaimed": False, "productionAccepted": False}
    try:
        key = _execution_key(state_dir)
        execution = _gateway_execution_key_status(key)
        gate = execution.get("mutationGate")
        if type(gate) is not dict:
            raise ValueError("Gateway execution mutation gate is malformed")
        owner = gate.get("ownerId")
        run_id = _safe_run_id(execution.get("runId")) or _safe_run_id(owner)
        run_status = execution.get("status") if isinstance(execution.get("status"), str) else None
        if _gateway_is_idle(key, execution):
            return {**base, "status": "idle", "runId": run_id, "runStatus": run_status}
        return {**base, "status": "active", "runId": run_id, "runStatus": run_status}
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError) as error:
        return {**base, "reason": type(error).__name__}


def restart_stop(state_dir, run_id):
    """Send one stop request for the exact retained run; never claim terminal cleanup."""
    base = {"status": "forced-unconfirmed", "runId": None, "cleanupClaimed": False,
            "productionAccepted": False}
    run_id = _safe_run_id(run_id)
    if run_id is None:
        return {**base, "reason": "InvalidRunId"}
    try:
        key = _execution_key(state_dir)
        value = _gateway_request("POST", "/api/engine/exam/runs/" + quote(run_id, safe="") + "/stop", key)
        if _safe_run_id(value.get("runId")) != run_id or not isinstance(value.get("status"), str):
            raise RuntimeError("Stop response identity or status did not match")
        return {"status": "stop-requested", "runId": run_id, "runStatus": value["status"],
                "cleanupClaimed": False, "productionAccepted": False}
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError) as error:
        return {**base, "runId": run_id, "reason": type(error).__name__}


def _archive_durable_release(state_dir, run_id, receipt):
    prepared = _prepared(state_dir)
    manifest = security.check(state_dir)
    row = prepared["services"]["archive"]
    code, durable = _request(row, manifest, "/internal/v1/exam/runs/" + quote(run_id, safe="") + "/execution")
    return code == 200 and durable == receipt


def restart_release(state_dir, run_id):
    """Make one bounded release readback; pending returns false and is never polled here."""
    base = {"status": "forced-unconfirmed", "runId": None, "released": False,
            "cleanupClaimed": False, "requiresReconciliation": True, "productionAccepted": False}
    run_id = _safe_run_id(run_id)
    if run_id is None:
        return {**base, "reason": "InvalidRunId"}
    try:
        key = _execution_key(state_dir)
        retained = _gateway_request("GET", "/api/engine/exam/runs/" + quote(run_id, safe=""), key)
        execution = _gateway_execution_key_status(key)
        status = retained.get("status")
        if retained.get("runId") != run_id or not isinstance(status, str):
            raise RuntimeError("Restart release identity is malformed")
        if retained.get("requiresReconciliation") is True or retained.get("worldLeaseRetained") is True:
            raise RuntimeError("Restart release requires reconciliation")
        if status not in {"completed", "failed", "stopped", "blocked"}:
            return {"status": "pending", "runId": run_id, "released": False,
                    "cleanupClaimed": False, "requiresReconciliation": False, "productionAccepted": False}
        cleanup = retained.get("cleanup")
        restoration = retained.get("worldRestoration")
        receipt = retained.get("executionReceipt")
        if (not isinstance(cleanup, dict) or not isinstance(restoration, dict)
                or not isinstance(receipt, dict)):
            raise RuntimeError("Restart release receipt is malformed")
        quiet = _gateway_is_idle(key, execution)
        if cleanup.get("confirmed") is not True or restoration.get("confirmed") is not True:
            return {"status": "pending", "runId": run_id, "released": False,
                    "cleanupClaimed": False, "requiresReconciliation": False, "productionAccepted": False}
        if (receipt.get("runId") != run_id or receipt.get("released") is not True
                or receipt.get("requiresReconciliation") is not False
                or not isinstance(receipt.get("sealSha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", receipt["sealSha256"]) or not quiet
                or not _archive_durable_release(state_dir, run_id, receipt)):
            raise RuntimeError("Restart release readback is not confirmed")
        return {"status": "exam-released", "runId": run_id, "released": True,
                "cleanupClaimed": True, "requiresReconciliation": False,
                "sealSha256": receipt["sealSha256"], "productionAccepted": False}
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError, http.client.HTTPException,
            subprocess.SubprocessError) as error:
        return {**base, "runId": run_id, "reason": type(error).__name__}


def restart_reserve(state_dir):
    """Claim one version-switch owner after release is confirmed."""
    base = {"status": "forced-unconfirmed", "ownerId": None, "productionAccepted": False}
    try:
        key = _execution_key(state_dir)
        request_id = str(uuid.uuid4())
        value = _gateway_request("POST", "/api/engine/execution/reserve-version-switch", key,
                                 {"requestId": request_id})
        owner = "version-switch/" + request_id
        if value.get("ownerId") != owner:
            raise RuntimeError("Version-switch reservation owner did not match")
        return {"status": "reserved", "ownerId": owner, "productionAccepted": False}
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError) as error:
        return {**base, "reason": type(error).__name__}


def _write(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(path.name + "." + uuid.uuid4().hex + ".pending")
    try:
        with pending.open("x", encoding="utf8") as stream:
            json.dump(value, stream, ensure_ascii=False, sort_keys=True, allow_nan=False)
            stream.flush(); os.fsync(stream.fileno())
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def _projects(root):
    root = Path(root).resolve()
    document = _json(root / "modules/processes.json")
    if document.get("schemaVersion") != "aw-hil.processes/1":
        raise ValueError("Invalid independent process registry")
    result = {}
    for role, (package_role, port) in ROLES.items():
        rows = [row for row in document["processes"] if row.get("packageRole") == package_role]
        if len(rows) != 1 or rows[0].get("port") != port or rows[0].get("kind") != "http-service":
            raise ValueError("Missing or ambiguous exam deployment role: " + role)
        row = rows[0]; project = (root / row["project"]).resolve(); entry = (project / row["entry"]).resolve()
        if (not project.is_relative_to(root / "modules") or not entry.is_relative_to(project)
                or not entry.is_file() or not (project / "requirements.txt").is_file()):
            raise ValueError("Exam service entry or requirements is outside its module: " + role)
        result[role] = {"role": role, "service": package_role, "port": port,
                        "project": str(project), "entry": str(entry)}
    return result


def _requirements(project):
    path = Path(project) / "requirements.txt"
    value = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#"): continue
        match = re.fullmatch(r"([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+-]+)", line)
        if not match or match[1].lower() not in IMPORTS:
            raise ValueError("Exam service requires reviewed fixed dependencies: " + str(path))
        value[match[1]] = match[2]
    if not value: raise ValueError("Exam requirements must be nonempty")
    return value, hashlib.sha256(path.read_bytes()).hexdigest()


def _probe(python, requirements):
    script = ("import importlib,importlib.metadata,json; expected=" + repr(requirements) + "; imports=" + repr(IMPORTS) +
        "; assert all(importlib.metadata.version(k)==v for k,v in expected.items()); "
        "[importlib.import_module(imports[k.lower()]) for k in expected]; "
        "print(json.dumps({'pythonVersion':__import__('sys').version.split()[0],'versions':expected}))")
    result = subprocess.run([str(python), "-I", "-B", "-c", script], capture_output=True, text=True, timeout=90,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return json.loads(result.stdout) if result.returncode == 0 else None


def _venv(state_dir, role):
    return _state(state_dir) / "venvs" / role / "Scripts/python.exe"


def _prepare_python(base_python, state_dir, role, project):
    python = _venv(state_dir, role)
    requirements, digest = _requirements(project)
    marker = _state(state_dir) / "dependencies" / (role + ".json")
    if not python.is_file():
        python.parent.parent.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([str(base_python), "-m", "venv", str(python.parent.parent)], check=True, timeout=180,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    checked = _probe(python, requirements)
    if checked is None:
        subprocess.run([str(python), "-m", "pip", "install", "--disable-pip-version-check", "-r",
            str(Path(project) / "requirements.txt")], check=True, timeout=1800,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        checked = _probe(python, requirements)
        if checked is None: raise RuntimeError("Exam service imports/pinned versions remain unavailable: " + role)
    receipt = {"python": str(python), "requirementsSha256": digest, **checked}
    # Avoid a write on every already-prepared startup; imports are still checked.
    if not marker.is_file() or _json(marker) != receipt: _write(marker, receipt)
    return receipt


def _local_checkout_environment(role, root):
    if role == "algorithm":
        camera = Path(root) / "modules/algorithm_center/services/algorithm-service/domain/perception"
        for name, expected in (("yolox_nano.onnx", "c789161ed43c8269fcd4e67c67eeeb4e80c622da2eb296a20bc6007bd18a0b7d"),
                               ("yolox_s.onnx", "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063")):
            path = camera / "models" / name
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                raise RuntimeError("Pinned local camera artifact is absent or changed: " + name)
        return {"argv": None, "environment": {"AISTAR_CAMERA_MODEL": "yolox_s", "AISTAR_CAMERA_INTRA_THREADS": "4"}}
    if role == "cloud":
        return {"argv": ["-m", "aw_cloud_control.cluster_api"], "environment": {"AW_CLOUD_PORT": "18102"}}
    return {"argv": None, "environment": {}}


def _source_revision(root, project):
    files = []
    for directory in (Path(project), Path(root) / "cluster_runtime"):
        for path in directory.rglob("*"):
            if (not path.is_file() or any(part in {".venv", "venv", "data", "tests", "tools", "__pycache__", "node_modules"}
                                        for part in path.relative_to(directory).parts)):
                continue
            if path.suffix == ".py" or path.name in {"requirements.txt", ".source-checkout"}:
                files.append((str(path.relative_to(root)), hashlib.sha256(path.read_bytes()).hexdigest()))
    return _hash(sorted(files))


def _endpoint_env(prefix, role, client, token, manifest):
    return {prefix + "_URL": "https://127.0.0.1:" + str(ROLES[role][1]),
        prefix + "_CA_FILE": manifest["caFile"], prefix + "_CERT_FILE": manifest["clients"][client]["certFile"],
        prefix + "_KEY_FILE": manifest["clients"][client]["keyFile"], prefix + "_TOKEN_FILE": manifest["tokenFiles"][token]}


def consumer_environment(scope, state_dir):
    manifest = security.check(state_dir)
    if scope == "platform":
        bindings = [("AW_HIL_EXAM_ALGORITHM", "algorithm", "algorithm"),
                    ("AW_HIL_EXAM_ARCHIVE_READ", "archive", "archiveRead"), ("AW_HIL_HIL_GATEWAY", "hil", "hil")]
        client = "platform"
    elif scope in {"gateway", "simulation"}:
        bindings = [("AW_HIL_EXAM_ALGORITHM", "algorithm", "algorithm"),
                    ("AW_HIL_EXAM_ARCHIVE", "archive", "archiveWriter"), ("AW_HIL_EXAM_CLOUD", "cloud", "cloudAdmin")]
        client = "simulation"
    elif scope == "algorithm":
        bindings = [("AW_HIL_EXAM_SENSOR", "archive", "archiveSensor"), ("AW_HIL_HIL_GATEWAY", "hil", "hil")]
        client = "algorithm"
    else:
        raise ValueError("Unknown exam consumer scope")
    result = {}
    for prefix, role, token in bindings: result.update(_endpoint_env(prefix, role, client, token, manifest))
    if client == "simulation": result["AW_HIL_EXAM_SHADOW_TOKEN_FILE"] = manifest["tokenFiles"]["shadow"]
    try:
        prepared = _prepared(state_dir)
        result["AW_HIL_LOCAL_EXAM_REVISION"] = _hash({role: row["revision"] for role, row in prepared["services"].items()})
    except (OSError, ValueError, KeyError) as error:
        raise RuntimeError("Prepare four independent exam services before configuring consumers") from error
    return result


def _secret_environment_files(role, manifest):
    if role != "cloud":
        return {}
    return {"AW_CLOUD_ADMIN_KEY": manifest["tokenFiles"]["cloudAdmin"],
        **{"AW_CLOUD_V" + str(number) + "_KEY": manifest["tokenFiles"]["cloudV" + str(number)]
           for number in range(1, 5)}}


def _service_env(row, manifest, *, include_secret_values=True):
    role = row["role"]; tokens = manifest["tokenFiles"]; project = Path(row["project"])
    env = {"AW_HIL_BIND_HOST": "127.0.0.1", "AW_HIL_BIND_PORT": str(row["port"]),
        "AW_HIL_TLS_CA_FILE": manifest["caFile"], "AW_HIL_TLS_CERT_FILE": manifest["servers"][role]["certFile"],
        "AW_HIL_TLS_KEY_FILE": manifest["servers"][role]["keyFile"], "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    if role == "algorithm":
        env.update(AW_HIL_ALGORITHM_TOKEN_FILE=tokens["algorithm"], AW_HIL_EXAM_SHADOW_TOKEN_FILE=tokens["shadow"],
                   AW_HIL_EXAM_ALGORITHM_DIR=str(project / "data/exam"))
    elif role == "archive":
        env.update(AW_HIL_ARCHIVE_TOKEN_FILE=tokens["archiveWriter"], AW_HIL_ARCHIVE_READ_TOKEN_FILE=tokens["archiveRead"],
                   AW_HIL_ARCHIVE_SENSOR_TOKEN_FILE=tokens["archiveSensor"], AW_HIL_ARCHIVE_DIR=str(project / "data"))
    elif role == "hil":
        env.update(AW_HIL_HIL_TOKEN_FILE=tokens["hil"], AW_HIL_DEVICE_DIR=str(project / "data/exam"))
    else:
        env.update(AW_CLOUD_MODE="production", AW_CLOUD_DATA_DIR=str(project / "data/exam"))
        if include_secret_values:
            for name, path in _secret_environment_files(role, manifest).items():
                env[name] = Path(path).read_text(encoding="ascii").strip()
    return env


def _configuration(row, manifest, dependency, root):
    # Record only public file fingerprints, never token values or private keys.
    identity_files = [manifest["caFile"], *manifest["servers"][row["role"]].values(),
        manifest["clients"]["algorithmProbe"]["certFile"], manifest["clients"]["algorithmProbe"]["keyFile"]]
    return _hash({"deployment": row, "dependency": dependency, "source": _source_revision(root, row["project"]),
                  "localRuntime": _local_checkout_environment(row["role"], root),
                  "identities": [(str(path), hashlib.sha256(Path(path).read_bytes()).hexdigest()) for path in identity_files]})


def prepare(root, python, state_dir):
    root = Path(root).resolve(); manifest = security.prepare(state_dir)
    rows = _projects(root)
    for role, row in rows.items():
        dependency = _prepare_python(python, state_dir, role, row["project"])
        row.update(python=dependency["python"], dependency=dependency)
        row["revision"] = _configuration(row, manifest, dependency, root)
    result = {"schemaVersion": "aw-hil.local-exam-services/1", "root": str(root), "services": rows,
              "productionAccepted": False}
    _write(_state(state_dir) / "prepared.json", result)
    return result


def prepare_role(root, python, state_dir, role):
    """Prepare one role's inputs/dependencies; never start a service or wait for it."""
    _role(role)
    root = Path(root).resolve()
    path = _state(state_dir) / "prepared.json"
    existing = _prepared(state_dir, complete=False) if path.is_file() else None
    if existing is not None and Path(existing["root"]).resolve() != root:
        raise RuntimeError("Exam preparation receipt belongs to another repository")
    manifest = security.prepare(state_dir, readonly=True)
    row = _projects(root)[role]
    dependency = _prepare_python(python, state_dir, role, row["project"])
    row.update(python=dependency["python"], dependency=dependency)
    row["revision"] = _configuration(row, manifest, dependency, root)
    rows = dict(existing["services"]) if existing is not None else {}
    rows[role] = row
    _write(path, {"schemaVersion": "aw-hil.local-exam-services/1", "root": str(root),
        "services": rows, "productionAccepted": False})
    return row


def _prepared_role(role, state_dir):
    _role(role)
    prepared = _prepared(state_dir)
    row = prepared["services"][role]
    actual = _projects(prepared["root"])[role]
    if type(row) is not dict or any(row.get(key) != value for key, value in actual.items()):
        raise RuntimeError("Exam deployment registry changed: " + role)
    if (row.get("python") != str(_venv(state_dir, role)) or type(row.get("dependency")) is not dict
            or row["dependency"].get("python") != row["python"]):
        raise RuntimeError("Exam dependency interpreter receipt is invalid: " + role)
    requirements, digest = _requirements(row["project"])
    if digest != row["dependency"].get("requirementsSha256"):
        raise RuntimeError("Exam dependency receipt is stale: " + role)
    manifest = security.check(state_dir)
    revision_row = {key: value for key, value in row.items() if key != "revision"}
    if _configuration(revision_row, manifest, row["dependency"], prepared["root"]) != row.get("revision"):
        raise RuntimeError("Exam service inputs changed: " + role)
    return prepared, row, manifest, requirements


def launch_descriptor(role, state_dir):
    """Return one BAT launch's public paths/options; secret values are never exported."""
    prepared, row, manifest, _ = _prepared_role(role, state_dir)
    environment = _service_env(row, manifest, include_secret_values=False)
    if role == "algorithm":
        environment.update(consumer_environment("algorithm", state_dir))
    local = _local_checkout_environment(role, prepared["root"])
    environment.update(local["environment"])
    environment["AW_HIL_LOCAL_EXAM_REVISION"] = _hash({name: item["revision"]
        for name, item in prepared["services"].items()})
    manifest_path = Path(manifest["caFile"]).parent / "manifest.json"
    return {"schemaVersion": "aw-hil.local-exam-launch/1", "role": role,
        "port": row["port"], "python": row["python"], "project": row["project"], "entry": row["entry"],
        "argv": local["argv"] if local["argv"] is not None else ["-u", row["entry"]],
        "environment": environment, "secretEnvironmentFiles": _secret_environment_files(role, manifest),
        "securityManifestFile": str(manifest_path),
        "securityManifestSha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
        "revision": row["revision"], "productionAccepted": False}


def write_launch_descriptor(role, state_dir):
    """Atomically export one public launch description without starting a process."""
    descriptor = launch_descriptor(role, state_dir)
    path = _state(state_dir) / "batch-launch" / (role + ".json")
    _write(path, descriptor)
    return path


def record_started(role, state_dir):
    """Confirm and persist one externally launched listener; no spawn, stop, retry or sleep."""
    _, row, manifest, requirements = _prepared_role(role, state_dir)
    if _probe(row["python"], requirements) is None:
        raise RuntimeError("Exam dependency imports/pinned versions changed: " + role)
    owners = runtime.port_owners(row["port"])
    if not owners:
        raise RuntimeError("Exam mTLS listener has no confirmed owner: " + role)
    identities = []
    for pid in sorted(owners):
        identity = runtime.gateway_process(pid, Path(row["project"]), Path(row["python"]))
        if identity is None or identity.pid != pid:
            raise RuntimeError("Exam listener process identity is not owned: " + role)
        identities.append({"pid": identity.pid, "created": identity.created})
    info = _ready(row, manifest)
    record = {"revision": row["revision"], "instanceId": info["instanceId"], "owners": identities}
    if not _owned(row, record):
        raise RuntimeError("Exam listener process changed during readiness confirmation: " + role)
    _write(_state(state_dir) / "processes" / (role + ".json"), record)
    return {"role": role, "ready": True, "port": row["port"], "instanceId": info["instanceId"],
        "revision": row["revision"], "productionAccepted": False}


def _request(row, manifest, path, *, token=None):
    role = row["role"]
    token = token or {"algorithm": "algorithm", "archive": "archiveRead", "cloud": "cloudAdmin", "hil": "hil"}[role]
    context = ssl.create_default_context(cafile=manifest["caFile"])
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(manifest["clients"]["algorithmProbe"]["certFile"], manifest["clients"]["algorithmProbe"]["keyFile"])
    connection = http.client.HTTPSConnection("127.0.0.1", row["port"], context=context, timeout=2.)
    try:
        credential = Path(manifest["tokenFiles"][token]).read_text(encoding="ascii").strip()
        connection.request("GET", path, headers={"Authorization": "Bearer " + credential,
            "X-AW-Cluster-Version": VERSION, "Accept": "application/json"})
        response = connection.getresponse(); body = response.read(4 * 1024 * 1024 + 1)
        if len(body) > 4 * 1024 * 1024: raise ValueError("Exam health response exceeds bound")
        return response.status, json.loads(body)
    finally:
        connection.close()


def _ready(row, manifest):
    status, info = _request(row, manifest, "/internal/v1/capabilities")
    if (status != 200 or info.get("service") != row["service"] or info.get("ready") is not True
            or info.get("productionAccepted") is not False or VERSION not in info.get("contractVersions", [])
            or str(uuid.UUID(info.get("instanceId", ""))) != info["instanceId"]):
        raise RuntimeError("Exam mTLS role/version health mismatch: " + row["role"])
    role = row["role"]
    if role == "algorithm":
        code, value = _request(row, manifest, "/internal/v1/exam/input-catalog")
        if code != 200 or not isinstance(value.get("inputs"), list): raise RuntimeError("Algorithm exam routes unavailable")
        code, value = _request(row, manifest, "/internal/v1/exam/algorithms")
        if code != 200 or not isinstance(value.get("algorithms"), list): raise RuntimeError("Algorithm registry unavailable")
    elif role == "hil":
        code, value = _request(row, manifest, "/internal/v1/hil/devices")
        if code != 200 or not isinstance(value.get("devices"), list): raise RuntimeError("HIL inventory unavailable")
    elif role in {"archive", "cloud"}:
        # Query a fresh impossible-to-predict ID. A route-specific 404 proves
        # the exam API is mounted, while reading/creating no Run or native world.
        identity = "launcher-probe-" + uuid.uuid4().hex
        path = ("/internal/v1/exam/runs/" + identity + "/archive" if role == "archive"
                else "/internal/v1/exam/cloud/runs/" + identity)
        code, value = _request(row, manifest, path)
        expected = "evidence not found" if role == "archive" else "unknown_cloud_exam_run"
        if code != 404 or value.get("detail") != expected: raise RuntimeError("Exam archive/cloud route unavailable")
    else:
        code, value = _request(row, manifest, "/internal/v1/capabilities", token="hil")
        if code != 200 or value.get("service") != "hil-gateway" or value.get("ready") is not True:
            raise RuntimeError("HIL capabilities unavailable")
    return info


def _owned(row, record):
    owners = runtime.port_owners(row["port"])
    expected = {item["pid"]: item["created"] for item in record.get("owners", [])}
    if not owners or owners != set(expected): return False
    for pid in owners:
        identity = runtime.gateway_process(pid, Path(row["project"]), Path(row["python"]))
        if identity is None or identity.created != expected[pid]: return False
    return True


def check(state_dir):
    """Return public readiness; fail closed without modifying disk or services."""
    result = {"ready": True, "services": [], "productionAccepted": False}
    try:
        prepared = _prepared(state_dir); manifest = security.check(state_dir)
        actual_projects = _projects(prepared["root"])
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        return {"ready": False, "services": [{"role": role, "port": port, "ready": False,
            "reason": type(error).__name__ + ": exam service preparation or security receipt unavailable"}
            for role, (_, port) in ROLES.items()], "productionAccepted": False}
    for role, row in prepared["services"].items():
        try:
            if {key: row[key] for key in actual_projects[role]} != actual_projects[role]:
                raise RuntimeError("Deployment registry changed")
            requirements, digest = _requirements(row["project"])
            if digest != row["dependency"]["requirementsSha256"] or _probe(row["python"], requirements) is None:
                raise RuntimeError("Exam dependency receipt is stale")
            revision_row = {key: value for key, value in row.items() if key != "revision"}
            if _configuration(revision_row, manifest, row["dependency"], prepared["root"]) != row["revision"]:
                raise RuntimeError("Exam service inputs changed; restart requires explicit ownership review")
            record = _json(_state(state_dir) / "processes" / (role + ".json"))
            if record["revision"] != row["revision"] or not _owned(row, record): raise RuntimeError("Exam process ownership changed")
            info = _ready(row, manifest)
            if info["instanceId"] != record["instanceId"]: raise RuntimeError("Exam instance changed")
            result["services"].append({"role": role, "ready": True, "port": row["port"], "instanceId": info["instanceId"], "revision": row["revision"]})
        except (OSError, ValueError, RuntimeError, KeyError, http.client.HTTPException, subprocess.SubprocessError) as error:
            result["ready"] = False
            result["services"].append({"role": role, "ready": False, "port": row["port"], "reason": str(error)[:300]})
    return result


def start(root, python, state_dir, logs):
    prepared = prepare(root, python, state_dir); manifest = security.check(state_dir)
    status = {"ready": True, "services": [], "productionAccepted": False}
    for role, row in prepared["services"].items():
        path = _state(state_dir) / "processes" / (role + ".json")
        owners = runtime.port_owners(row["port"])
        if owners:
            if not path.is_file(): raise RuntimeError(f"Exam {role} port {row['port']} belongs to an unrecorded process; no process was stopped")
            record = _json(path)
            if record.get("revision") != row["revision"] or not _owned(row, record):
                raise RuntimeError(f"Exam {role} occupied port/configuration differs; no process was stopped")
            info = _ready(row, manifest)
            if info["instanceId"] != record["instanceId"]: raise RuntimeError("Exam service instance differs from its startup receipt")
            reused = True
        else:
            environment = {key: value for key, value in os.environ.items()
                if not key.startswith(("AW_HIL_", "AW_CLOUD_")) and key not in {"PYTHONPATH", "PYTHONHOME"}}
            environment.update(_service_env(row, manifest))
            if role == "algorithm": environment.update(consumer_environment("algorithm", state_dir))
            local = _local_checkout_environment(role, prepared["root"])
            arguments = local["argv"] if local["argv"] is not None else ["-u", row["entry"]]
            environment.update(local["environment"])
            process = runtime.spawn_service("exam-" + role, [row["python"], *arguments],
                Path(row["project"]), environment, Path(logs))
            deadline = time.monotonic() + 90.; last_error = None
            while True:
                if process.poll() not in (None, 0): raise RuntimeError("Exam " + role + " exited; see its local log")
                try:
                    info = _ready(row, manifest); break
                except (OSError, ValueError, RuntimeError, http.client.HTTPException) as error: last_error = error
                if time.monotonic() >= deadline: raise RuntimeError("Exam " + role + " readiness failed; see local log") from last_error
                time.sleep(.3)
            identities = []
            for pid in runtime.port_owners(row["port"]):
                identity = runtime.gateway_process(pid, Path(row["project"]), Path(row["python"]))
                if identity is None: raise RuntimeError("New exam listener process identity is not owned")
                identities.append({"pid": identity.pid, "created": identity.created})
            if not identities: raise RuntimeError("Exam mTLS listener has no confirmed owner")
            _write(path, {"revision": row["revision"], "instanceId": info["instanceId"], "owners": identities})
            reused = False
        status["services"].append({"role": role, "ready": True, "port": row["port"], "instanceId": info["instanceId"], "reused": reused})
    return status


ensure = start
