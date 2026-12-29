"""Windows launcher CARLA probes, read-only handoff planning and service configuration."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "modules/simulation/services/simulation-service"))
from infrastructure.carla.existing_session import resolve_existing_session, save_manifest
from shared.config import (CARLA_VERSIONS, RENDER_PROFILES, carla_client_wheel, load_render_profile, require_carla_version,
                           resolve_carla_executable, resolve_carla_root, selected_carla_version)

__all__ = ["CARLA_VERSIONS", "RENDER_PROFILES", "engine_command", "engine_ready", "engine_world_id", "render_profile",
           "resolve_carla_root", "selected_carla_version", "prepare_client", "batch_configuration", "probe_native",
           "write_batch_descriptor"]


def _family(version):
    aliases = {"1": "1.0", "1.0": "1.0", "2": "0.9", "0.9": "0.9", "0.9.16": "0.9"}
    family = aliases.get(str(version).strip())
    if family is None:
        raise ValueError("CARLA version must be 1.0 or 0.9.16")
    return family


def client_python(state, version):
    return Path(state) / "carla-python" / _family(version) / "Scripts/python.exe"


def client_site(python):
    return Path(python).parents[1] / "Lib/site-packages"


def installed_carla_version(python):
    result = subprocess.run([str(python), "-I", "-c", "import importlib.metadata as m; print(m.version('carla'))"],
                            capture_output=True, text=True, timeout=30)
    return result.stdout.strip() if result.returncode == 0 else None


def prepare_client(python, carla_root, state, version, full=True):
    """Prepare dependencies only. This function never starts an engine or service."""
    import platform_services as platform
    python, carla_root, version = Path(python), Path(carla_root), _family(version)
    wheel = carla_client_wheel(carla_root, version)
    if not wheel:
        display = "0.9.16" if version == "0.9" else version
        raise RuntimeError(f"未找到与 Python {sys.version.split()[0]} / {sysconfig.get_platform()} 匹配的 "
                           f"CARLA {display} SDK wheel：{carla_root / 'PythonAPI/carla/dist'}。"
                           "请确认安装包完整且版本与所选一致。")
    expected = wheel.name.split("-")[1]
    isolated = client_python(state, version)
    if not isolated.is_file():
        subprocess.run([str(python), "-m", "venv", str(isolated.parents[1])], check=True)
    if installed_carla_version(isolated) != expected:
        print(f"[carla] Installing Python client {expected} ...", flush=True)
        platform.pip_install(isolated, "--no-deps", str(wheel))
        if installed_carla_version(isolated) != expected:
            raise RuntimeError(f"Could not verify CARLA SDK {expected} in {isolated}.")
    print(f"[carla] SDK {expected}: {isolated}", flush=True)
    if full:
        imports = "import fastapi, uvicorn, numpy, onnxruntime, multipart, PIL, websockets; from pydantic import field_validator"
        available = subprocess.run([str(python), "-c", imports], stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL).returncode == 0
        if not available:
            requirements = ROOT / "deploy/windows/requirements.txt"
            platform.check_requirements(requirements)
            platform.pip_install(python, "-r", str(requirements))
    # A single-call BAT helper exits after preparation; preserve the old probe path
    # for callers that also perform a read-only check in that same interpreter.
    sys.path.insert(0, str(client_site(isolated)))
    return isolated


def batch_configuration(root, state, version=None):
    """Return public launch metadata; BAT owns every application start/stop."""
    # Local import avoids the existing select_version -> carla_gateway import cycle.
    from carla_version_switch import select_version
    requested = None if version is None else _family(version)
    family = select_version(Path(state), requested=requested, switch=False)
    family = _family(family)
    home = resolve_carla_root(version=family)
    command = engine_command(home)
    executable = Path(command[0])
    expected = "CarlaUnreal.exe" if family == "1.0" else "CarlaUE4.exe"
    if executable.name.casefold() != expected.casefold():
        raise RuntimeError(f"CARLA {family} requires {expected}; selected executable is {executable}.")
    wheel = carla_client_wheel(executable.parent, family)
    if wheel is None:
        raise RuntimeError(f"No matching CARLA {family} SDK wheel under {executable.parent}.")
    python = Path(sys.executable).resolve()
    profile = render_profile()
    isolated = client_python(Path(state).resolve(), family)
    return {"contractVersion": "aw-hil.windows-carla-batch/1", "version": family,
            "displayVersion": "0.9.16" if family == "0.9" else family,
            "root": str(Path(root).resolve()), "state": str(Path(state).resolve()),
            "selectedRoot": str(executable.parent), "engineExe": str(executable),
            "engineCwd": str(executable.parent), "engineArgs": command[1:],
            "engineArguments": subprocess.list2cmdline(command[1:]), "engineCommand": command,
            "serverPython": str(python), "serverSite": str(client_site(python)),
            "clientPython": str(isolated), "clientSite": str(client_site(isolated)),
            "sdkWheel": str(wheel), "sdkVersion": wheel.name.split("-")[1],
            "host": "127.0.0.1", "port": 2000,
            "renderProfile": {"name": profile.name, "qualityLevel": profile.quality_level,
                              "width": profile.width, "height": profile.height, "fps": profile.fps,
                              "offscreen": profile.offscreen}}


_NATIVE_PROBE = """import json, sys
import carla
family = sys.argv[1]
client = carla.Client('127.0.0.1', 2000)
client.set_timeout(4.0)
sdk, server = client.get_client_version(), client.get_server_version()
if not isinstance(sdk, str) or not sdk or server != sdk or (sdk != family and not sdk.startswith((family + '.', family + '-'))):
    raise RuntimeError('CARLA SDK and server must exactly match the selected family')
world = client.get_world()
world_id = world.id
if type(world_id) is not int or not 0 <= world_id < (1 << 64):
    raise RuntimeError('Invalid native world identity')
synchronous = world.get_settings().synchronous_mode
if type(synchronous) is not bool:
    raise RuntimeError('Invalid native synchronous setting')
count = len(world.get_actors())
if client.get_world().id != world_id:
    raise RuntimeError('Native world changed during read-only probe')
print(json.dumps({'contractVersion':'aw-hil.windows-carla-native-probe/1','ready':True,'version':family,
    'sdkVersion':sdk,'serverVersion':server,'worldId':str(world_id),'synchronousMode':synchronous,
    'async':not synchronous,'actorCount':count}, sort_keys=True))
"""


def _probe_record(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".carla-probe-", suffix=".json", delete=False) as stream:
        staged = Path(stream.name)
        stream.write((json.dumps(value, ensure_ascii=True, sort_keys=True, indent=2) + "\n").encode("utf-8"))
    try:
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def probe_native(state, version, *, persist=True):
    """Run one isolated SDK probe; checks may opt out of diagnostic writes."""
    if type(persist) is not bool:
        raise ValueError("CARLA native probe persistence must be a boolean")
    state, family = Path(state), _family(version)
    python = client_python(state, family)
    destination = state / "carla-native-probe.json"
    failed = {"contractVersion": "aw-hil.windows-carla-native-probe/1", "ready": False, "version": family}
    try:
        if not python.is_file():
            raise RuntimeError("The selected isolated CARLA SDK Python is missing; prepare_client first.")
        result = subprocess.run([str(python), "-I", "-c", _NATIVE_PROBE, family],
                                capture_output=True, text=True, encoding="utf-8", timeout=20)
        if result.returncode != 0 or len(result.stdout) > 65536:
            raise RuntimeError("CARLA native read-only probe did not complete; world left unchanged.")
        value = json.loads(result.stdout)
        fields = {"contractVersion", "ready", "version", "sdkVersion", "serverVersion", "worldId",
                  "synchronousMode", "async", "actorCount"}
        if (not isinstance(value, dict) or set(value) != fields or value.get("contractVersion") != failed["contractVersion"]
                or value.get("ready") is not True or value.get("version") != family
                or not isinstance(value.get("worldId"), str) or not value["worldId"].isascii()
                or not value["worldId"].isdigit() or not 0 <= int(value["worldId"]) < (1 << 64)
                or type(value.get("actorCount")) is not int or value["actorCount"] < 0
                or type(value.get("synchronousMode")) is not bool or type(value.get("async")) is not bool
                or value["async"] == value["synchronousMode"]
                or not isinstance(value.get("sdkVersion"), str) or not value["sdkVersion"]
                or value.get("serverVersion") != value["sdkVersion"]
                or not (value["sdkVersion"] == family or value["sdkVersion"].startswith((family + ".", family + "-")))):
            raise RuntimeError("CARLA native probe returned invalid public metadata.")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        if persist:
            _probe_record(destination, {**failed, "error": "native-read-only-probe-failed"})
        detail = " see carla-native-probe.json." if persist else ""
        raise RuntimeError("CARLA native read-only probe failed;" + detail + " No world settings or actors changed.") from error
    if persist:
        _probe_record(destination, value)
    return value


def render_profile():
    """本次启动会用到的画质档位，供启动器打印与排障使用。"""
    return load_render_profile()


def engine_command(carla_root: Path) -> list[str]:
    # 1.0 ships Carla-1.0-Win64-Shipping/CarlaUnreal.exe; 0.9.x ships
    # WindowsNoEditor/CarlaUE4.exe. resolve_carla_executable accepts either layout.
    executable = resolve_carla_executable(carla_root)
    if executable.is_file():
        # 画质级别/离屏分辨率/帧率由 shared.config 的渲染档位统一生成，这里不再
        # 写死；RPC 端口固定 2000，与 gateway_environment / engine_ready 保持一致。
        return [str(executable.resolve()), *render_profile().engine_args(2000)]
    raise RuntimeError(f"No CARLA executable (CarlaUnreal.exe / CarlaUE4.exe) found under {carla_root}. "
                       "Set CARLA_ROOT to the extracted package for the selected version.")


def _client(timeout):
    import carla
    client = carla.Client("127.0.0.1", 2000)
    client.set_timeout(timeout)
    return client


def engine_world_id(version=None, *, strict=False):
    try:
        client = _client(1.5)
        if version is not None:
            require_carla_version(client, version)
        world_id = client.get_world().id
        return str(world_id) if type(world_id) is int and 0 <= world_id < (1 << 64) else None
    except (RuntimeError, OSError, UnicodeDecodeError):
        return None
    except ValueError:
        if strict:
            raise
        return None


def engine_ready(version=None):
    return engine_world_id(version) is not None


def gateway_environment(carla_root, key, manifest):
    # Defaults in the gateway start a connect only when AUTO_START is also enabled.
    # The engine is already verified ready; start_carla_runtime simply reuses it.
    env = {"CARLA_ROOT": str(carla_root), "CARLA_HOST": "127.0.0.1", "CARLA_PORT": "2000",
           "CARLA_TM_PORT": "8100", "AISTAR_AUTO_START_CARLA": "0" if manifest else "1",
           "AISTAR_AUTO_CONNECT_CARLA": "0" if manifest else "1", "AISTAR_ENABLE_RUN_EXECUTION": "1",
           "AW_HIL_CARLA_EXECUTION_KEY": key, "AISTAR_RESUME_SESSION_FILE": str(manifest or ""),
           "AISTAR_CAMERA_MODEL": os.environ.get("AISTAR_CAMERA_MODEL", "yolox_s"),
           "AISTAR_CAMERA_INTRA_THREADS": os.environ.get("AISTAR_CAMERA_INTRA_THREADS", "4")}
    # 画质档位必须一起传下去：网关进程里还有“停止后重启引擎”的入口，
    # 不继承这一组变量的话，重启出来的引擎会回到默认档位。
    for name in ("CARLA_RENDER_PROFILE", "CARLA_QUALITY_LEVEL", "CARLA_RENDER_RES", "CARLA_RENDER_FPS",
                 "CARLA_ENGINE_LOG"):
        if os.environ.get(name):
            env[name] = os.environ[name]
    return env


def write_batch_descriptor(root, python, state, config, exam_mode=True):
    """Export one gateway launch without creating a process, actor or world tick."""
    try:
        from . import exam_services
    except ImportError:
        import exam_services
    root, python, state = Path(root).resolve(), Path(python).resolve(), Path(state).resolve()
    if (type(config) is not dict or type(exam_mode) is not bool
            or Path(config.get("root", "")).resolve() != root
            or Path(config.get("state", "")).resolve() != state):
        raise ValueError("Gateway batch configuration belongs to another repository or runtime")
    if Path(config.get("serverPython", "")).resolve() != python:
        raise ValueError("Gateway batch server interpreter binding differs")
    family = _family(config.get("version"))
    isolated = client_python(state, family)
    if Path(config.get("clientPython", "")).resolve() != isolated:
        raise ValueError("Gateway batch SDK interpreter binding differs")
    carla_root = Path(config["selectedRoot"]).resolve()
    # Exam starts with no actor creation. Workstation handoff remains the
    # existing read-only source/manifest validation, never a guessed adoption.
    manifest = None if exam_mode else choose_manifest(root, state, version=family)
    key = exam_services._execution_key(state)
    environment = gateway_environment(carla_root, key, manifest)
    environment.update(exam_services.consumer_environment("gateway", state))
    if environment.pop("AW_HIL_CARLA_EXECUTION_KEY", None) != key:
        raise RuntimeError("Gateway execution credential binding differs")
    environment.update({
        "AISTAR_SESSION_CHECKPOINT_FILE": str(state / "session-resume.json"),
        "AISTAR_DATA_DIR": str(gateway_data_dir(root)),
        "PYTHONNOUSERSITE": "1",
        "PYTHONPATH": os.pathsep.join((str(client_site(isolated)), str(client_site(python)))),
    })
    if exam_mode:
        environment.update(AISTAR_AUTO_START_CARLA="0", AISTAR_AUTO_CONNECT_CARLA="0", AISTAR_RESUME_SESSION_FILE="")
    project = root / "modules/simulation/services/simulation-service"
    entry = project / "main.py"
    descriptor = {
        "schemaVersion": "aw-hil.local-exam-launch/1", "role": "gateway", "port": 8001,
        "python": str(isolated), "project": str(project), "entry": str(entry), "argv": ["-u", str(entry)],
        "environment": environment,
        "secretEnvironmentFiles": {"AW_HIL_CARLA_EXECUTION_KEY": str(state / "execution-key.txt")},
        "productionAccepted": False,
    }
    path = state / "batch-launch/gateway.json"
    exam_services._write(path, descriptor)
    return path


def gateway_is_ours(session):
    return (isinstance(session, dict) and session.get("schemaVersion") == "1.0"
            and session.get("engine") == "carla" and isinstance(session.get("gatewayId"), str)
            and bool(session["gatewayId"]) and isinstance(session.get("source"), dict)
            and isinstance(session.get("sensors"), list) and isinstance(session.get("capabilities"), dict))


def gateway_ready(session):
    return (gateway_is_ours(session) and session["capabilities"].get("runLifecycle") is True
            and session["capabilities"].get("synchronousStep") is True)


def gateway_data_dir(project_root):
    """Use the configured state root or the simulation service's own data."""
    return Path(os.environ.get("AISTAR_DATA_DIR") or
                project_root / "modules/simulation/services/simulation-service/data").resolve()


def legacy_recoverable(session, status, project_root, gateway_pid, management_pid):
    if not gateway_is_ours(session) or session.get("connected") is not True or not isinstance(status, dict):
        return False
    if not gateway_pid or management_pid not in (None, gateway_pid):
        return False
    capabilities = session["capabilities"]
    if any(capabilities.get(key) is not False for key in ("runLifecycle", "synchronousStep", "algorithmExecution")):
        return False
    platform = status.get("platform") or {}
    data_file = platform.get("data_file")
    if (not isinstance(data_file, str)
            or Path(data_file).resolve() != gateway_data_dir(project_root) / "platform_state.json"):
        return False
    queue = status.get("operation_queue") or {}
    def idle(op):
        return op is None or isinstance(op, dict) and op.get("status") in {"succeeded", "failed", "cancelled"}
    return (status.get("connected") is True and (status.get("ego") or {}).get("id") == session["source"].get("egoId")
            and (status.get("camera_geometry") or {}).get("camera_id") == session["source"].get("cameraId")
            and idle(status.get("operation")) and idle(queue.get("current")) and queue.get("waiting") == []
            and queue.get("pending_count") == 0 and (status.get("ai_loop") or {}).get("enabled") is False
            and status.get("autopilot_enabled") is False and (status.get("safety") or {}).get("emergency_stop") is False
            and all(t.get("status") not in {"running", "pending", "queued"} for t in platform.get("tasks", [])))


def _read(path):
    if path.stat().st_size > 65536:
        raise ValueError("Resume manifest exceeds 64 KiB")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _same_source(session, manifest):
    if not gateway_is_ours(session):
        return False
    source = session["source"]
    if manifest.get("mode") == "spectator":
        # This observer has no ego, so its /engine/session deliberately reports disconnected.
        return (source.get("egoId") is None and str(manifest["world_id"]) == source.get("worldId")
                and manifest["camera"]["id"] == source.get("cameraId"))
    if not session.get("connected") or not isinstance(manifest.get("ego"), dict):
        return False
    if (source.get("worldId") != str(manifest["world_id"]) or source.get("egoId") != manifest["ego"]["id"]
            or source.get("cameraId") != manifest["camera"]["id"]):
        return False
    actual = {item["kind"]: (item.get("sensorId"), item.get("parentId")) for item in session["sensors"]
              if item.get("sensorId") is not None}
    expected = {kind: (record["id"], source["egoId"]) for kind, record in manifest["sensors"].items()}
    expected["camera"] = (source["cameraId"], source["egoId"])
    return actual == expected


def same_source(session, manifest_path):
    return _same_source(session, _read(manifest_path))


def choose_manifest(project_root, runtime_dir, session=None, *, version=None, world_id=None):
    """Select only a validated session or a truly empty asynchronous world.

    A prior manifest is evidence only when native Actor identities, parents,
    attributes and current persisted camera/sensor configuration match.
    """
    client = _client(4)
    if version:
        require_carla_version(client, version)
    world = client.get_world()
    if world_id is not None and str(world.id) != world_id:
        raise RuntimeError("CARLA world changed before gateway handoff.")
    if world.get_settings().synchronous_mode:
        raise RuntimeError("CARLA has an existing synchronous owner; cannot hand off the gateway.")
    destination = runtime_dir / "session-resume.json"
    explicit = os.environ.get("AISTAR_RESUME_SESSION_FILE")
    paths = [Path(explicit)] if explicit else [destination, project_root / "docs/technical-design/2026-12-04/r01-session-resume.json"]
    state_path = gateway_data_dir(project_root) / "platform_state.json"
    recorded = json.loads(state_path.read_text(encoding="utf-8-sig")) if state_path.exists() else {}
    candidates = []
    for path in paths:
        if not path.is_file():
            if explicit:
                raise RuntimeError(f"Specified resume manifest is missing: {path}")
            continue
        manifest = _read(path)
        if manifest["world_id"] != world.id:
            if explicit:
                raise RuntimeError("Explicit resume manifest belongs to another CARLA world.")
            continue
        candidates.append(manifest)
        try:
            resolve_existing_session(world, manifest, sensor_configs=recorded.get("sensors"),
                                     stream_config=recorded.get("stream_config"))
        except (KeyError, TypeError, ValueError):
            if explicit:
                raise
            continue
        if session is not None and not _same_source(session, manifest):
            continue
        if client.get_world().id != world.id:
            raise RuntimeError("CARLA world changed during resume validation.")
        if path != destination:
            save_manifest(destination, manifest)
        return destination
    if session is not None and gateway_is_ours(session) and session.get("connected") is True:
        # Only the original gateway can identify its sensor ownership. Preserve a
        # collision listener only by recorded ID, never by guessing a child by type.
        ego_id = session["source"]["egoId"]
        collision_ids = {a.id for a in world.get_actors().filter("sensor.other.collision")
                         if a.parent is not None and a.parent.id == ego_id}
        known_ids = {m["collision"]["id"] for m in candidates if m.get("collision") and (m.get("ego") or {}).get("id") == ego_id}
        if collision_ids and (len(collision_ids) != 1 or not collision_ids.issubset(known_ids)):
            raise RuntimeError("Existing collision listener ownership could not be confirmed; gateway retained.")
        from scripts.capture_existing_session import capture
        manifest = capture(api_origin="http://127.0.0.1:8001", host="127.0.0.1", port=2000,
                           collision_id=next(iter(collision_ids), None))
        if not _same_source(session, manifest) or client.get_world().id != world.id:
            raise RuntimeError("Gateway source changed during handoff capture.")
        resolve_existing_session(world, manifest, sensor_configs=recorded.get("sensors"), stream_config=recorded.get("stream_config"))
        save_manifest(destination, manifest)
        return destination
    actors = world.get_actors()
    if any(a.type_id.startswith(("sensor.", "walker.", "vehicle.", "controller.")) for a in actors):
        raise RuntimeError("This running CARLA world has Actors without a matching gateway manifest; it was preserved.")
    if client.get_world().id != world.id:
        raise RuntimeError("CARLA world changed while checking the empty session.")
    return None
