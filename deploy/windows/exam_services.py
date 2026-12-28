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
import ssl
import subprocess
import time
import uuid

try:
    from . import launcher_runtime as runtime
    from . import local_exam_security as security
except ImportError:
    import launcher_runtime as runtime
    import local_exam_security as security

ROLES = {"algorithm": ("algorithm-runtime", 18101), "archive": ("archive", 18106),
         "cloud": ("cloud-control", 18102), "hil": ("hil-gateway", 18107)}
VERSION = "aw-hil.cluster/1"
IMPORTS = {"fastapi": "fastapi", "uvicorn": "uvicorn", "pillow": "PIL", "numpy": "numpy",
           "onnxruntime": "onnxruntime", "grpcio": "grpc", "protobuf": "google.protobuf"}


def _state(state_dir):
    return Path(state_dir).resolve() / "exam-services"


def _json(path):
    return json.loads(Path(path).read_bytes())


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                                    allow_nan=False).encode("utf8")).hexdigest()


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
        prepared = _json(_state(state_dir) / "prepared.json")
        result["AW_HIL_LOCAL_EXAM_REVISION"] = _hash({role: row["revision"] for role, row in prepared["services"].items()})
    except (OSError, ValueError, KeyError) as error:
        raise RuntimeError("Prepare four independent exam services before configuring consumers") from error
    return result


def _service_env(row, manifest):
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
        env.update(AW_CLOUD_MODE="production", AW_CLOUD_DATA_DIR=str(project / "data/exam"),
                   AW_CLOUD_ADMIN_KEY=Path(tokens["cloudAdmin"]).read_text(encoding="ascii").strip())
        for number in range(1, 5):
            env["AW_CLOUD_V" + str(number) + "_KEY"] = Path(tokens["cloudV" + str(number)]).read_text(encoding="ascii").strip()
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
        prepared = _json(_state(state_dir) / "prepared.json"); manifest = security.check(state_dir)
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
