"""One-click startup for the existing local AW-HIL services."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import time
from urllib.error import HTTPError
import webbrowser

import carla_gateway as gateway
from carla_version_switch import select_version, stop_previous
from ego_readiness import check_sensors
from ego_restore import EgoRestoreBlocked, reconcile_ego, restore_ego
from infrastructure.carla.ego_preference import PREFERENCE_NAME, preferred_blueprint, preserve_checkpoint, remember_blueprint
import launcher_runtime as runtime
import platform_services as platform
import scene_editor_service as scene_editor
import auth_redis
import exam_services
from shared.config import carla_client_wheel, discover_carla_installations

ROOT = Path(__file__).resolve().parents[2]
GATEWAY = platform.GATEWAY
SESSION = GATEWAY + "/api/engine/session"
STATUS = GATEWAY + "/api/status"
EXECUTION = GATEWAY + "/api/engine/execution/status"
RECOVERABLE = (OSError, ValueError, RuntimeError, subprocess.SubprocessError)
EGO_MODELS = {"model3": "vehicle.tesla.model3", "patrol": "vehicle.nissan.patrol"}
# 内部版本族只有 1.0 / 0.9 两种；0.9 族的正式发行号是 0.9.16，界面与环境变量用发行号。
VERSION_DISPLAY = {"1.0": "1.0", "0.9": "0.9.16"}
VERSION_ALIASES = {"1": "1.0", "1.0": "1.0", "2": "0.9", "0.9": "0.9", "0.9.16": "0.9"}


def say(message):
    print(message, flush=True)


def normalize_carla_version(value, source="CARLA 版本"):
    """把 1 / 1.0 / 2 / 0.9 / 0.9.16 统一成内部版本族，写错直接中文报错。"""
    family = VERSION_ALIASES.get(str(value).strip().lower())
    if family is None:
        raise RuntimeError(f"{source}无效：{value!r}。可选 1（CARLA 1.0）或 2（CARLA 0.9.16）。")
    return family


def prompt_carla_version(input_fn=input, installed=None):
    """启动时让用户选引擎版本；直接回车默认 1.0，输错重新选。"""
    installed = discover_carla_installations() if installed is None else installed
    say("请选择要启动的 CARLA 版本：")
    for number, family in (("1", "1.0"), ("2", "0.9")):
        state = f"已找到：{installed[family]}" if family in installed else "未找到安装包"
        say(f"  {number}. CARLA {VERSION_DISPLAY[family]}（{state}）")
    while True:
        try:
            answer = input_fn("请输入 1 或 2（直接回车默认 1.0）：").strip()
        except EOFError:
            say("未读取到选择，默认使用 CARLA 1.0。")
            return "1.0"
        if not answer:
            return "1.0"
        if answer in VERSION_ALIASES:
            return VERSION_ALIASES[answer]
        say(f"输入无效：{answer!r}，请输入 1 或 2。")


def resolve_requested_version(cli_value=None, environ=None, interactive=False, input_fn=input):
    """命令行 > 环境变量 CARLA_VERSION > 交互选择 > 默认 1.0。

    返回 (版本族, 是否用户明确选择)。非交互且未指定时返回 (None, False)，
    交给 select_version 沿用正在运行的引擎或上次保存的偏好，不擅自停引擎。
    """
    environ = os.environ if environ is None else environ
    if cli_value:
        return normalize_carla_version(cli_value, "--carla-version"), True
    env_value = (environ.get("CARLA_VERSION") or "").strip()
    if env_value:
        return normalize_carla_version(env_value, "环境变量 CARLA_VERSION"), True
    if interactive:
        return prompt_carla_version(input_fn), True
    return None, False


def validate_carla_installation(version, installed=None):
    """校验所选版本安装包（含引擎与对应 SDK wheel）存在，缺失时中文报错。"""
    installed = discover_carla_installations() if installed is None else installed
    package = installed.get(version)
    if package is None:
        found = "、".join(f"CARLA {VERSION_DISPLAY[family]}" for family in sorted(installed)) or "无"
        exe = "CarlaUnreal.exe" if version == "1.0" else "CarlaUE4.exe"
        env_name = "CARLA_ROOT_1_0" if version == "1.0" else "CARLA_ROOT_0_9"
        raise RuntimeError(
            f"未找到 CARLA {VERSION_DISPLAY[version]} 安装包（需要 {exe} 与 PythonAPI/carla/dist 下"
            f"对应版本的 SDK wheel）。本机已找到：{found}。"
            f"请确认安装包已解压，或设置环境变量 {env_name} 指向该版本安装包目录后重试。")
    return package


def apply_version_environment(version, package, environ=None):
    """把所选版本写进环境，子进程（网关/管理服务）继承同一套路径与端口。"""
    environ = os.environ if environ is None else environ
    environ["CARLA_VERSION"] = VERSION_DISPLAY[version]
    environ["CARLA_ROOT"] = str(package)
    environ["CARLA_ROOT_" + version.replace(".", "_")] = str(package)
    environ.setdefault("CARLA_HOST", "127.0.0.1")
    environ.setdefault("CARLA_PORT", "2000")
    say(f"[carla] 已选择 CARLA {VERSION_DISPLAY[version]}：{package}（RPC {environ['CARLA_HOST']}:{environ['CARLA_PORT']}）")


def wait_until(name, probe, seconds, process=None, log=None, detached_parent=False):
    deadline = time.monotonic() + seconds
    while True:
        code = process.poll() if process else None
        if code is not None and not (detached_parent and code == 0):
            raise RuntimeError(f"{name} exited with code {code}. See {log}")
        value = probe()
        if value:
            return value
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            detail = f" See {log}" if log else ""
            raise RuntimeError(f"{name} did not confirm readiness within {seconds}s.{detail}")
        time.sleep(min(.4, remaining))


def ensure_service(name, port, spec, ready, logs, seconds=60, detached_parent=False):
    existing = ready()
    if existing:
        say(f"[{port}] {name} already ready.")
        return existing
    owners = runtime.port_owners(port)
    if owners:
        raise RuntimeError(f"{name}: port {port} is occupied by PID(s) {sorted(owners)}; its required health check failed.")
    argv, directory, overrides = spec()
    say(f"[{port}] Starting {name} ...")
    process = runtime.spawn_service(name, argv, directory, {**os.environ, **overrides}, logs)
    confirmed = wait_until(name, ready, seconds, process, logs / (name + ".log"), detached_parent)
    say(f"[{port}] {name} ready.")
    return confirmed


def gateway_session():
    try:
        data = runtime.get_json(SESSION)
        return data if gateway.gateway_is_ours(data) else None
    except (OSError, ValueError):
        return None


def execution_status(key):
    return runtime.get_json(EXECUTION, headers={"X-AIStar-Execution-Key": key})


def disabled_execution(key):
    # Only a known, explicitly disabled gateway may be replaced automatically.
    try:
        execution_status(key)
    except HTTPError as exc:
        try:
            return exc.code == 503 and json.loads(exc.read()).get("code") == "execution_disabled"
        except (ValueError, AttributeError):
            pass
    except (OSError, ValueError):
        pass
    return False


def authenticated_session(key, native_world_id, manifest=None):
    session = gateway_session()
    if not session or not gateway.gateway_ready(session):
        return None
    source = session["source"]
    if source.get("worldId") != native_world_id:
        return None
    if manifest and not gateway.same_source(session, manifest):
        return None
    try:
        status = execution_status(key)
        if status.get("enabled") is not True or status.get("providerCapabilities", {}).get("runLifecycle") is not True:
            return None
        if session.get("connected") is not True:
            # A brand-new map can be connected while no ego vehicle has been created.
            native = runtime.get_json(STATUS)
            if (native.get("connected") is not True or source.get("egoId") is not None
                    or not source.get("worldId") or not source.get("cameraId")):
                return None
    except (OSError, ValueError):
        return None
    return session


def migrate_observer(session, python, key, state_dir):
    gateway_pids, management_pids = runtime.port_owners(8001), runtime.port_owners(8000)
    if len(gateway_pids) != 1:
        raise RuntimeError("Could not establish the owner of the old gateway on 8001.")
    pid = next(iter(gateway_pids))
    collision = pid if management_pids == {pid} else None
    if management_pids and not collision and not platform.management_identity():
        raise RuntimeError(f"Management port 8000 belongs to another process: {sorted(management_pids)}.")
    identity = next((found for interpreter in dict.fromkeys([python, Path(sys.executable)])
                     if (found := runtime.gateway_process(pid, (ROOT / "backend", ROOT / "modules/simulation/services/simulation-service"), interpreter))), None)

    def idle():
        current = gateway_session()
        return (current is not None and current.get("gatewayId") == session.get("gatewayId")
                and current.get("source") == session.get("source") and runtime.port_owners(8001) == {pid}
                and runtime.port_owners(8000) == management_pids and disabled_execution(key)
                and gateway.legacy_recoverable(current, runtime.get_json(STATUS), ROOT, pid, collision))

    if not identity or not idle():
        raise RuntimeError("Existing gateway is active, unverified, or uses a different execution key. Its process was left running.")
    manifest = gateway.choose_manifest(ROOT, state_dir, session)
    if manifest is None or not gateway.same_source(session, manifest):
        raise RuntimeError("Could not preserve the original world/actors before gateway replacement.")
    say(f"[8001] Restarting verified idle observer PID {pid} with its saved world and sensors.")
    runtime.stop_gateway(identity, lambda: idle() and gateway.same_source(gateway_session(), manifest))
    wait_until("release of observer ports", lambda: not runtime.port_owners(8001)
               and (not collision or not runtime.port_owners(8000)), 15)
    return manifest


def installed_carla_version(python):
    """Read the installed client version, so a stale 0.9.x client cannot silently face a 1.0 server."""
    probe = "import importlib.metadata as m; print(m.version('carla'))"
    result = subprocess.run([python, "-I", "-c", probe], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None


def client_python(state_dir, version):
    return state_dir / "carla-python" / version / "Scripts/python.exe"


def client_site(python):
    return python.parents[1] / "Lib/site-packages"


def prepare_carla(python, carla_root, full, state_dir, version):
    def available(imports):
        return subprocess.run([python, "-c", imports], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    wheel = carla_client_wheel(carla_root, version)
    if not wheel:
        raise RuntimeError(f"未找到与 Python {sys.version.split()[0]} / {sysconfig.get_platform()} 匹配的 "
                           f"CARLA {VERSION_DISPLAY[version]} SDK wheel：{carla_root / 'PythonAPI/carla/dist'}。"
                           "请确认安装包完整且版本与所选一致。")
    # The client and the server must be the same release; an older client connects but
    # fails on the first RPC, which is far harder to diagnose than reinstalling the wheel.
    expected = wheel.name.split("-")[1]
    isolated = client_python(state_dir, version)
    if not isolated.is_file():
        subprocess.run([str(python), "-m", "venv", str(isolated.parents[1])], check=True)
    if installed_carla_version(isolated) != expected:
        say(f"[carla] Installing Python client {expected} ...")
        platform.pip_install(isolated, "--no-deps", str(wheel))
        if installed_carla_version(isolated) != expected:
            raise RuntimeError(f"Could not verify CARLA SDK {expected} in {isolated}.")
    say(f"[carla] SDK {expected}: {isolated}")
    if full and not available("import fastapi, uvicorn, numpy, onnxruntime, multipart, PIL, websockets; from pydantic import field_validator"):
        requirements = ROOT / "deploy/windows/requirements.txt"
        platform.check_requirements(requirements)
        platform.pip_install(python, "-r", str(requirements))
    # The short-lived launcher needs the same native bindings for its RPC probes.
    # Each invocation starts in a fresh process; the management Python stays untouched.
    sys.path.insert(0, str(client_site(isolated)))
    return isolated


def gateway_family():
    info = runtime.get_json(GATEWAY + "/api/runtime/status", timeout=5)
    root = Path(info.get("carla_root") or "").resolve()
    if info.get("host") in {"localhost", "127.0.0.1", "::1"} and info.get("port") == 2000:
        for family, folder in discover_carla_installations().items():
            if folder == root:
                return family
    raise RuntimeError("8001: unknown CARLA package or RPC address. Existing gateway retained.")


def gateway_idle(key):
    """Never replace a lost gateway on evidence of a live or unknown control owner."""
    execution = execution_status(key)
    gate = execution.get("mutationGate") or {}
    status = runtime.get_json(STATUS)
    queue = status.get("operation_queue") or {}
    manual = runtime.get_json(GATEWAY + "/api/manual-driving/traffic-review")
    return (execution.get("enabled") is True and execution.get("inFlight") is False
            and execution.get("lease", True) is None and gate.get("owned") is False
            and gate.get("legacyInFlight") == gate.get("executionInFlight") == 0
            and gate.get("safetyLatched") is False and manual.get("active") is False
            and status.get("autopilot_enabled") is False and (status.get("ai_loop") or {}).get("enabled") is False
            and (status.get("safety") or {}).get("emergency_stop") is False
            and queue.get("pending_count") == 0 and queue.get("waiting") == []
            and all(op is None or op.get("status") in {"succeeded", "failed", "cancelled"}
                    for op in (queue.get("current"), status.get("operation")))
            and not any(task.get("status") in {"pending", "queued", "running"}
                        for task in (status.get("platform") or {}).get("tasks", [])))


def exam_gateway_ready(key, world_id, revision):
    """A native exam can be ready without creating a camera or an ego vehicle."""
    try:
        value = runtime.get_json(GATEWAY + "/api/engine/exam/readiness", timeout=15,
                                 headers={"X-AIStar-Execution-Key": key})
        if (value.get("contractVersion") != "aw-hil.exam-readiness/1" or value.get("ready") is not True
                or value.get("worldId") != world_id or value.get("configurationRevision") != revision):
            return None
        return {**value, "startupMode": "exam"}
    except (OSError, ValueError):
        return None


def exam_management_ready(revision):
    try:
        return platform.management_ready() and runtime.get_json(platform.MANAGEMENT + "/health").get("examConfigurationRevision") == revision
    except (OSError, ValueError):
        return False


def wait_for_gateway(session, key, native_world_id, version):
    """Poll only the original gateway. A different listener is never a recovery."""
    owners = runtime.port_owners(8001)
    if len(owners) != 1:
        raise RuntimeError("Cannot verify a unique gateway listener on 8001 during reconnection.")
    gateway_id = session["gatewayId"]
    last = session["source"].get("worldId")
    exited = object()
    idle = False
    try:
        idle = gateway_idle(key)
    except (OSError, ValueError):
        pass  # a transient HTTP failure may recover, but cannot authorize replacement

    def reconnected():
        nonlocal last, idle
        current = runtime.port_owners(8001)
        if not current:
            if not idle or gateway.engine_world_id(version, strict=True) != native_world_id:
                raise RuntimeError("8001 exited without a confirmed idle handoff or the native world changed.")
            return exited
        if current != owners:
            raise RuntimeError(f"8001 listener changed from {sorted(owners)} to {sorted(current)}.")
        found = authenticated_session(key, native_world_id)
        if found:
            return found if found["gatewayId"] == gateway_id else None
        observed = gateway_session()
        if observed and observed["gatewayId"] != gateway_id:
            raise RuntimeError("Gateway identity changed during reconnection.")
        if observed:
            last = observed["source"].get("worldId")
            try:
                idle = gateway_idle(key)
            except (OSError, ValueError):
                idle = False
        return None

    say(f"[8001] Waiting for gateway {gateway_id}: world {last} -> {native_world_id}.")
    try:
        result = wait_until("existing execution gateway reconnection", reconnected, 90)
    except RuntimeError as exc:
        raise RuntimeError(f"{exc} Gateway {gateway_id}, PID {sorted(owners)}, "
                           f"last world={last}, native={native_world_id}, CARLA={version}.") from exc
    if result is exited:
        say("[8001] Idle gateway exited. Rechecking native actors before starting a replacement.")
        return None
    return result


def carla_stack(mode, python, key, home, state_dir, logs, version, switch_version=False, exam_mode=False):
    render = gateway.render_profile()
    say(f"[carla] Render profile {render.name}: {render.quality_level} "
        f"{render.width}x{render.height}@{render.fps}fps "
        f"({'offscreen' if render.offscreen else 'windowed'}). "
        "Sensor resolution is set separately by the video-stream profile.")
    if home is None:
        home = gateway.resolve_carla_root(version=version)
        if not home.is_dir():
            validate_carla_installation(version)  # 统一中文报错：缺哪个版本、去哪设置路径
            raise RuntimeError(f"未找到 CARLA {VERSION_DISPLAY[version]} 安装包目录：{home}。")
    command = gateway.engine_command(home)
    engine_dir = Path(command[0]).parent
    expected_exe = "CarlaUnreal.exe" if version == "1.0" else "CarlaUE4.exe"
    if Path(command[0]).name.casefold() != expected_exe.casefold():
        raise RuntimeError(f"所选 CARLA {VERSION_DISPLAY[version]} 需要 {expected_exe}，实际找到 {command[0]}，"
                           "请检查安装包路径是否指向了另一个版本。")
    say(f"[carla] Engine {version}: {command[0]}")
    isolated = prepare_carla(python, engine_dir, mode != "carla-only", state_dir, version)
    if mode == "carla" and not (state_dir / PREFERENCE_NAME).exists():
        preserve_checkpoint(state_dir)
    carry_ego = stop_previous(version, state_dir, ROOT) if switch_version else None
    def world():
        return gateway.engine_world_id(version, strict=True)
    if runtime.port_owners(2000):
        # UE opens the socket before the first map is ready. Do not launch a second engine.
        native_world_id = world() or wait_until("existing CARLA RPC", world, 90)
        say(f"[2000] Reusing CARLA {version}, world {native_world_id}.")
    else:
        native_world_id = ensure_service("carla", 2000, lambda: (command, engine_dir, {}),
                                         world, logs, seconds=180, detached_parent=True)
    if mode == "carla-only":
        return None, None
    if exam_mode:
        config = exam_services.consumer_environment("gateway", state_dir)
        revision = config["AW_HIL_LOCAL_EXAM_REVISION"]
        def launch_exam_gateway():
            env = gateway.gateway_environment(engine_dir, key, None)
            env.update(config)
            env.update(AISTAR_AUTO_START_CARLA="0", AISTAR_AUTO_CONNECT_CARLA="0",
                       AISTAR_RESUME_SESSION_FILE="", AISTAR_SESSION_CHECKPOINT_FILE=str(state_dir / "session-resume.json"),
                       AISTAR_DATA_DIR=str(gateway.gateway_data_dir(ROOT)), PYTHONNOUSERSITE="1")
            env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(client_site(isolated)), str(client_site(python))]))
            return ([str(isolated), "-u", str(ROOT / "modules/simulation/services/simulation-service/main.py")],
                    ROOT / "modules/simulation/services/simulation-service", env)
        confirmed = ensure_service("gateway", 8001, launch_exam_gateway,
            lambda: exam_gateway_ready(key, native_world_id, revision), logs, seconds=90)
        if confirmed.get("worldIdle") is not True:
            say("[exam] Existing actors or a synchronous owner remain. Retained unchanged; release them explicitly before a formal Run.")
        return confirmed, None
    ready = authenticated_session(key, native_world_id)
    session = ready or gateway_session()
    if session and (ready or gateway.gateway_ready(session)):
        family = gateway_family()
        if family != version:
            # Validate the replacement world before stopping even a verified idle process.
            gateway.choose_manifest(ROOT, state_dir, version=version, world_id=native_world_id)
            say(f"[8001] Gateway uses CARLA {family}, native engine uses {version}. Checking idle ownership.")
            stop_previous(version, state_dir, ROOT, stale_gateway=(family, session["gatewayId"], native_world_id))
            session = None
        elif ready:
            say("[8001] CARLA execution gateway already ready.")
            return ready, carry_ego
        else:
            try:
                status = execution_status(key)
            except HTTPError as exc:
                if exc.code in (401, 403):
                    raise RuntimeError("The existing execution gateway could not be authenticated for reuse.") from None
            except (OSError, ValueError):
                pass
            else:
                if status.get("enabled") is not True or (status.get("providerCapabilities") or {}).get("runLifecycle") is not True:
                    raise RuntimeError("The existing execution gateway does not confirm native execution support.")
            session = wait_for_gateway(session, key, native_world_id, version)
            if session:
                return session, carry_ego
    if session:
        manifest = migrate_observer(session, isolated, key, state_dir)
    else:
        if runtime.port_owners(8001):
            raise RuntimeError("Port 8001 has an unrecognized listener. Check the gateway log and owning PID.")
        manifest = gateway.choose_manifest(ROOT, state_dir, version=version, world_id=native_world_id)
    def launch():
        env = gateway.gateway_environment(engine_dir, key, manifest)
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [
            str(client_site(isolated)), str(client_site(python)), os.environ.get("PYTHONPATH")
        ]))
        env["AISTAR_SESSION_CHECKPOINT_FILE"] = str(state_dir / "session-resume.json")
        env["PYTHONNOUSERSITE"] = "1"
        env["AISTAR_DATA_DIR"] = str(gateway.gateway_data_dir(ROOT))
        return ([str(isolated), "-u", str(ROOT / "modules/simulation/services/simulation-service/main.py")],
                ROOT / "modules/simulation/services/simulation-service", env)

    session = ensure_service("gateway", 8001, launch, lambda: authenticated_session(key, native_world_id, manifest),
                             logs, seconds=90)
    return session, carry_ego


def verify_vehicle(session, expected=None):
    """Check native sensor progress before the browser user logs into the platform."""
    if not session.get("connected"):
        say("[ego] Spectator camera only. No vehicle or vehicle-mounted sensors.")
        return
    previous, issue = None, None

    def advancing():
        nonlocal previous, issue
        latest = platform._request(GATEWAY, "/api/engine/session")
        status = platform._request(GATEWAY, "/api/status",
                                   limit=4 * 1024 * 1024)
        if not latest or not status:
            issue = "native gateway sensor status unavailable"
            return None
        if latest.get("gatewayId") != session["gatewayId"] or latest.get("source") != session["source"]:
            raise RuntimeError("Gateway or vehicle identity changed during sensor verification.")
        report, issue = check_sensors(latest, status, previous, expected=expected)
        if previous is None:
            previous = report
            return None
        return report

    try:
        report = wait_until("vehicle sensor streams", advancing, 15)
    except RuntimeError as exc:
        raise RuntimeError(f"{exc} Last sensor check: {issue or 'waiting for two matching samples'}.") from exc
    rows = report["sensors"]
    frames = ", ".join(f"{kind}={row['frame']}" for kind, row in rows.items())
    say(f"[ego] Vehicle {report['egoId']}, advancing frames: {frames}. "
        f"LiDAR points={rows.get('lidar', {}).get('pointCount', 'disabled')}, "
        f"radar targets={rows.get('radar', {}).get('detectionCount', 'disabled')}.")


def ready_vehicle(session, state_dir, key, version, restore, carry_ego):
    # Inspect a prior operation before all policy branches, even when the saved
    # model is absent. An unresolved journal must never turn into another POST.
    request = EGO_MODELS.get(restore) if not session["connected"] else None
    session, expected = reconcile_ego(session, state_dir, requested_blueprint=request)
    if session["connected"]:
        if restore == "spectator":
            say("[ego] Existing vehicle retained. --spectator never removes actors.")
    elif restore == "spectator":
        say("[ego] --spectator selected. Automatic restoration disabled.")
    else:
        blueprint = carry_ego or request or preferred_blueprint(state_dir)
        if not blueprint and restore == "last":
            raise RuntimeError("No confirmed vehicle history. Select a vehicle in the workstation first.")
        if blueprint:
            say(f"[ego] Checking empty world before restoring {blueprint}.")
            try:
                session, expected = restore_ego(session, key, blueprint, state_dir)
            except EgoRestoreBlocked as exc:
                if restore or carry_ego:
                    raise
                say(f"[ego] Automatic restore skipped. {exc} No vehicle created.")
            else:
                remember_blueprint(state_dir, blueprint)
        else:
            say("[ego] No confirmed vehicle history. Waiting for model selection.")
    if expected is not None:
        problem = wait_for_routes("carla", session, version)
        if problem:
            raise RuntimeError(problem)
    verify_vehicle(session, expected)
    return session


def start(mode, python, home, state_dir, open_browser, version="1.0", switch_version=False, restore=None,
          rebuild_scene_editor=False, exam_mode=True):
    if mode not in ("carla", "carla-only"):
        raise ValueError("Unsupported launcher mode")
    logs = state_dir / "logs"
    if mode != "carla-only":
        auth_redis.ensure(ROOT, url=auth_redis.configured_url())
        say("[6379] Redis login/session store ready.")
        exam_services.start(ROOT, python, state_dir, logs)
        say("[exam] Algorithm, archive, cloud-control and HIL gateway services ready; physical HIL still requires a checked device.")
    key = runtime.execution_key(state_dir) if mode != "carla-only" else None
    failures = []
    session = None
    try:
        session, carry_ego = carla_stack(mode, python, key, home, state_dir, logs, version, switch_version, exam_mode)
        if mode == "carla" and not session:
            raise RuntimeError("The gateway session changed during startup.")
    except RECOVERABLE as exc:
        failures.append(str(exc))
    if mode != "carla-only":
        def business_spec():
            platform.prepare_management(ROOT, python)
            argv, directory, env = platform.management_spec(ROOT, python, "carla", key)
            return argv, directory, {**env, **exam_services.consumer_environment("platform", state_dir)}
        def web_spec():
            node = shutil.which("node.exe")
            if not node:
                raise RuntimeError("Node.js was not found. Install Node.js with npm.")
            platform.prepare_frontend(ROOT, Path(node))
            return platform.frontend_spec(ROOT, Path(node))
        for name, port, factory, probe in (
            ("management", 8000, business_spec, lambda: exam_management_ready(exam_services.consumer_environment("platform", state_dir)["AW_HIL_LOCAL_EXAM_REVISION"]) if exam_mode else platform.management_ready()),
            ("workstation", 5173, web_spec, platform.frontend_ready),
        ):
            try:
                ensure_service(name, port, factory, probe, logs)
            except RECOVERABLE as exc:
                failures.append(str(exc))
        try:
            # Prepare before the reuse check: a healthy editor can still serve an
            # older frontend. Keep its process and identity sessions while updating
            # static files; no platform or simulation process owns this service.
            if not scene_editor.ready() and runtime.port_owners(8010):
                raise RuntimeError("scene-editor: port 8010 is occupied by an unrecognized or unhealthy service; "
                                   "the listener was retained.")
            rebuilt = scene_editor.prepare(ROOT, python, state_dir, rebuild=rebuild_scene_editor)
            if rebuilt:
                say("[8010] Scene editor frontend rebuilt. Refresh open editor tabs with Ctrl+F5.")
            ensure_service("scene-editor", 8010, lambda: scene_editor.scene_editor_spec(ROOT),
                           lambda: scene_editor.ready(root=ROOT), logs)
        except RECOVERABLE as exc:
            failures.append(f"Scene editor: {exc}")
        if not failures:
            problem = wait_for_routes(mode, session, version)
            if problem:
                failures.append(problem)
            else:
                try:
                    if not exam_mode:
                        session = ready_vehicle(session, state_dir, key, version, restore, carry_ego)
                except RECOVERABLE as exc:
                    failures.append(str(exc))
    if failures:
        raise RuntimeError("\n".join(failures) + f"\nService logs: {logs}")
    if mode == "carla-only":
        return
    url = platform.WORKSTATION + ("/ai-exam" if exam_mode else "/sim-workstation")
    if session and session.get("startupMode") == "exam":
        say("[exam] Native world verified without creating actors. Select a scene and checked algorithm in AI Exam.")
    elif session and not session.get("connected"):
        say("Select a vehicle in the workstation when the world is idle.")
    say(f"Ready: {url}")
    say(f"Scene editor: {scene_editor.SCENE_EDITOR}/compose")
    if open_browser:
        webbrowser.open(url)


def workstation_route_problem(mode, session, version):
    if (session or {}).get("startupMode") == "exam":
        problem = platform.startup_route_problem(mode)
        if problem:
            return problem
        world_id = gateway.engine_world_id(version)
        if world_id != session.get("worldId"):
            return "Native exam world changed during startup"
        return None
    expected_world = (session or {}).get("source", {}).get("worldId")
    problem = platform.startup_route_problem(mode)
    if problem is None and mode == "carla":
        world_id = gateway.engine_world_id(version)
        if world_id is None or world_id != expected_world:
            return "2000 -> 8001: the native CARLA world changed during workstation readiness checks"
        try:
            rpc = runtime.get_json(GATEWAY + "/api/runtime/version").get("serverVersion")
            if gateway_family() != version or not isinstance(rpc, str) or not (
                    rpc == version or rpc.startswith((version + ".", version + "-"))):
                return f"2000 -> 8001: expected CARLA {version}, gateway reported {rpc!r}"
        except (OSError, ValueError, RuntimeError) as exc:
            return f"8001: gateway package or RPC version could not be checked: {exc}"
        say(f"[8001] Confirmed CARLA {rpc} via gateway {session['gatewayId']}.")
    return problem


def wait_for_routes(mode, session, version):
    last_problem = None
    def connected():
        nonlocal last_problem
        last_problem = workstation_route_problem(mode, session, version)
        return last_problem is None
    try:
        wait_until("workstation proxy routes", connected, 20)
    except RuntimeError:
        return last_problem or "Workstation proxy readiness timed out."
    return None


def check(mode, state_dir, version="1.0", exam_mode=True):
    checks = {}
    session = None
    render = gateway.render_profile()
    say(f"[carla] Configured render profile: {render.name} / {render.quality_level} "
        f"{render.width}x{render.height}@{render.fps}fps")
    native_world_id = None
    try:
        isolated = client_python(state_dir, version)
        if not isolated.is_file():
            raise ImportError("Missing isolated client")
        sys.path.insert(0, str(client_site(isolated)))
        native_world_id = gateway.engine_world_id(version, strict=True)
        checks[2000] = native_world_id is not None
    except ImportError:
        say(f"CARLA {version} isolated Python client unavailable. Run start_all.bat to prepare it.")
        checks[2000] = False
    if mode == "carla":
        path = state_dir / "execution-key.txt"
        key = path.read_text(encoding="ascii").strip() if path.is_file() else ""
        try:
            config = exam_services.consumer_environment("gateway", state_dir)
        except (ValueError, RuntimeError, OSError):
            config = {}
        session = (exam_gateway_ready(key, native_world_id, config.get("AW_HIL_LOCAL_EXAM_REVISION"))
                   if exam_mode and key and native_world_id else authenticated_session(key, native_world_id) if key and native_world_id else None)
        checks[8001] = bool(session)
    if mode != "carla-only":
        try:
            revision = exam_services.consumer_environment("platform", state_dir)["AW_HIL_LOCAL_EXAM_REVISION"]
        except (OSError, ValueError, RuntimeError, KeyError):
            revision = None
        checks[8000] = exam_management_ready(revision) if exam_mode and revision else platform.management_ready() if not exam_mode else False
        checks[5173] = platform.frontend_ready()
        checks[8010] = scene_editor.ready(root=ROOT)
        checks[6379] = auth_redis.ready(auth_redis.configured_url())
        report = exam_services.check(state_dir)
        services = report.get("services")
        if type(services) is dict:
            rows = services.items()
        elif type(services) is list:  # compatibility with early local state receipts
            rows = ((row.get("role", "exam"), row) for row in services if type(row) is dict)
        else:
            rows = ()
        for role, service in rows:
            if type(service) is not dict or type(service.get("port")) is not int:
                continue
            checks[service["port"]] = service.get("ready") is True
            if service.get("ready") is not True:
                say(f"[{service['port']}] {role}: {service.get('reason', 'not ready')}")
    for port, ready in checks.items():
        say(f"[{port}] {'ready' if ready else 'not ready'} (listening PIDs: {sorted(runtime.port_owners(port))})")
    if all(checks.values()) and mode != "carla-only":
        problem = workstation_route_problem(mode, session, version)
        if problem:
            say(problem)
            return 1
        if not exam_mode:
            verify_vehicle(session)
    return 0 if all(checks.values()) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", nargs="?", choices=("carla", "carla-only"), default="carla")
    parser.add_argument("--check", action="store_true", help="check existing services without starting them")
    parser.add_argument("--no-browser", action="store_true", help="skip opening the browser")
    parser.add_argument("--workstation", action="store_true",
                        help="open the live camera workstation and enable its explicit vehicle restore policy; default leaves the world idle for AI exams")
    parser.add_argument("--rebuild-scene-editor", action="store_true",
                        help="force rebuilding the independent scene editor before startup")
    parser.add_argument("--carla-version", choices=("1", "2", *gateway.CARLA_VERSIONS, "0.9.16"),
                        help="选择引擎版本：1/1.0 或 2/0.9.16；也可设环境变量 CARLA_VERSION 跳过交互选择，"
                             "都不指定时启动时交互选择（回车默认 1.0）")
    vehicle = parser.add_mutually_exclusive_group()
    vehicle.add_argument("--restore-ego", nargs="?", const="last", choices=("last", *EGO_MODELS),
                         help="require a verified previous or explicit model in an idle empty world")
    vehicle.add_argument("--spectator", action="store_true",
                         help="skip automatic restoration of the last verified vehicle; retain existing actors")
    parser.add_argument("--switch-version", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--render", choices=tuple(gateway.RENDER_PROFILES),
                        help="engine render profile: low / medium / high / epic / cinematic "
                             "(overrides CARLA_RENDER_PROFILE; changing it restarts the engine)")
    args = parser.parse_args()
    if args.rebuild_scene_editor and (args.mode == "carla-only" or args.check):
        parser.error("--rebuild-scene-editor requires a normal workstation startup")
    if args.switch_version and (args.mode != "carla" or not args.carla_version or args.check):
        parser.error("--switch-version requires carla --carla-version and a normal startup")
    if args.restore_ego and (args.mode != "carla" or args.check or args.switch_version):
        parser.error("--restore-ego requires a normal workstation startup")
    if args.spectator and (args.mode != "carla" or args.check):
        parser.error("--spectator requires a workstation startup")
    # 在启动任何子进程之前把档位写进环境，网关进程会继承，重启引擎时保持一致。
    if args.render:
        os.environ["CARLA_RENDER_PROFILE"] = args.render
    state_dir = Path(os.environ["LOCALAPPDATA"]) / "AI-STAR/runtime"
    if args.check:
        # --check 不弹选择：命令行/环境变量指定才校验该版本，否则跟随运行中引擎或上次偏好。
        requested, _ = resolve_requested_version(args.carla_version)
        return check(args.mode, state_dir, select_version(state_dir, requested), exam_mode=not args.workstation)
    python = Path(sys.executable)
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError("The local CARLA setup requires Python 3.12 (the interpreter the client wheel is installed for).")
    local_pythons = [ROOT / name / "Scripts/python.exe" for name in (".venv312", ".venv")]
    if python not in local_pythons:
        with runtime.startup_lock(state_dir):
            local = next((item for item in local_pythons if item.is_file()), local_pythons[0])
            if not local.is_file():
                subprocess.run([python, "-m", "venv", local.parents[1]], check=True)
        return subprocess.call([local, __file__, *sys.argv[1:]])
    # 交互选择放在虚拟环境重入之后，避免问两次；选择前不持有启动锁。
    interactive = bool(sys.stdin and sys.stdin.isatty())
    requested, explicit = resolve_requested_version(args.carla_version, interactive=interactive)
    switch_version = args.switch_version
    if explicit:
        package = validate_carla_installation(requested)
        apply_version_environment(requested, package)
        # 用户明确选了版本且与运行中引擎不同时，走既有安全切换（空闲核验后才停旧引擎）。
        switch_version = switch_version or (args.mode == "carla" and bool(runtime.port_owners(2000)))
    with runtime.startup_lock(state_dir):
        version = select_version(state_dir, requested, switch_version)
        if not explicit:
            package = validate_carla_installation(version)
            apply_version_environment(version, package)
        restore = "spectator" if args.spectator else args.restore_ego
        start(args.mode, python, None, state_dir, not args.no_browser, version, switch_version, restore,
              rebuild_scene_editor=args.rebuild_scene_editor,
              exam_mode=not (args.workstation or args.restore_ego))
        if explicit or args.switch_version:
            preference = state_dir / "carla-version.json"
            temp = preference.with_suffix(".tmp")
            temp.write_text(json.dumps({"version": version}) + "\n", encoding="utf-8")
            temp.replace(preference)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RECOVERABLE as failure:
        print(f"[ERROR] {failure}", file=sys.stderr, flush=True)
        sys.exit(1)
