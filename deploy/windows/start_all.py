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
from shared.config import carla_client_wheel, discover_carla_installations

ROOT = Path(__file__).resolve().parents[2]
GATEWAY = platform.GATEWAY
SESSION = GATEWAY + "/api/engine/session"
STATUS = GATEWAY + "/api/status"
EXECUTION = GATEWAY + "/api/engine/execution/status"
RECOVERABLE = (OSError, ValueError, RuntimeError, subprocess.SubprocessError)
EGO_MODELS = {"model3": "vehicle.tesla.model3", "patrol": "vehicle.nissan.patrol"}


def say(message):
    print(message, flush=True)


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
                     if (found := runtime.gateway_process(pid, ROOT / "backend", interpreter))), None)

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
        raise RuntimeError(f"No matching CARLA client wheel for Python {sys.version.split()[0]} "
                           f"on {sysconfig.get_platform()} in {carla_root / 'PythonAPI/carla/dist'}.")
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
        requirements = ROOT / "backend/requirements.txt"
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


def carla_stack(mode, python, key, home, state_dir, logs, version, switch_version=False):
    render = gateway.render_profile()
    say(f"[carla] Render profile {render.name}: {render.quality_level} "
        f"{render.width}x{render.height}@{render.fps}fps "
        f"({'offscreen' if render.offscreen else 'windowed'}). "
        "Sensor resolution is set separately by the video-stream profile.")
    if home is None:
        home = gateway.resolve_carla_root(version=version)
        if not home.is_dir():
            found = ", ".join(discover_carla_installations()) or "none"
            raise RuntimeError(f"CARLA {version} package folder was not found. Installed versions: {found}. "
                               f"Set CARLA_ROOT_{version.replace('.', '_')} to the extracted package folder.")
    command = gateway.engine_command(home)
    engine_dir = Path(command[0]).parent
    expected_exe = "CarlaUnreal.exe" if version == "1.0" else "CarlaUE4.exe"
    if Path(command[0]).name.casefold() != expected_exe.casefold():
        raise RuntimeError(f"Selected CARLA {version} requires {expected_exe}, found {command[0]}.")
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
        return [str(isolated), "-u", str(ROOT / "backend/main.py")], ROOT / "backend", env

    session = ensure_service("gateway", 8001, launch, lambda: authenticated_session(key, native_world_id, manifest),
                             logs, seconds=90)
    return session, carry_ego


def verify_vehicle(session, expected=None):
    """Confirm two live samples through the same proxy that feeds the workstation."""
    if not session.get("connected"):
        say("[ego] Spectator camera only. No vehicle or vehicle-mounted sensors.")
        return
    previous, issue = None, None

    def advancing():
        nonlocal previous, issue
        latest = platform._request(platform.WORKSTATION, "/engine-api/engine/session", require_platform_proxy=True)
        status = platform._request(platform.WORKSTATION, "/engine-api/status", require_platform_proxy=True,
                                   limit=4 * 1024 * 1024)
        if not latest or not status:
            issue = "workstation sensor proxy unavailable"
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


def start(mode, python, home, state_dir, open_browser, version="1.0", switch_version=False, restore=None):
    if mode not in ("carla", "carla-only"):
        raise ValueError("Unsupported launcher mode")
    logs = state_dir / "logs"
    key = runtime.execution_key(state_dir) if mode != "carla-only" else None
    failures = []
    session = None
    try:
        session, carry_ego = carla_stack(mode, python, key, home, state_dir, logs, version, switch_version)
        if mode == "carla" and not session:
            raise RuntimeError("The gateway session changed during startup.")
    except RECOVERABLE as exc:
        failures.append(str(exc))
    if mode != "carla-only":
        def business_spec():
            platform.prepare_management(ROOT, python)
            return platform.management_spec(ROOT, python, "carla", key)
        def web_spec():
            node = shutil.which("node.exe")
            if not node:
                raise RuntimeError("Node.js was not found. Install Node.js with npm.")
            platform.prepare_frontend(ROOT, Path(node))
            return platform.frontend_spec(ROOT, Path(node))
        for name, port, factory, probe in (
            ("management", 8000, business_spec, platform.management_ready),
            ("workstation", 5173, web_spec, platform.frontend_ready),
        ):
            try:
                ensure_service(name, port, factory, probe, logs)
            except RECOVERABLE as exc:
                failures.append(str(exc))
        if not failures:
            problem = wait_for_routes(mode, session, version)
            if problem:
                failures.append(problem)
            else:
                try:
                    session = ready_vehicle(session, state_dir, key, version, restore, carry_ego)
                except RECOVERABLE as exc:
                    failures.append(str(exc))
    if failures:
        raise RuntimeError("\n".join(failures) + f"\nService logs: {logs}")
    if mode == "carla-only":
        return
    url = platform.WORKSTATION + "/sim-workstation"
    if session and not session.get("connected"):
        say("Select a vehicle in the workstation when the world is idle.")
    say(f"Ready: {url}")
    if open_browser:
        webbrowser.open(url)


def workstation_route_problem(mode, session, version):
    expected_world = (session or {}).get("source", {}).get("worldId")
    problem = platform.route_problem(mode, (session or {}).get("gatewayId"),
                                     require_ego=bool((session or {}).get("connected")),
                                     expected_world=expected_world)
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


def check(mode, state_dir, version="1.0"):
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
        session = authenticated_session(key, native_world_id) if key and native_world_id else None
        checks[8001] = bool(session)
    if mode != "carla-only":
        checks[8000] = platform.management_ready()
        checks[5173] = platform.frontend_ready()
    for port, ready in checks.items():
        say(f"[{port}] {'ready' if ready else 'not ready'} (listening PIDs: {sorted(runtime.port_owners(port))})")
    if all(checks.values()) and mode != "carla-only":
        problem = workstation_route_problem(mode, session, version)
        if problem:
            say(problem)
            return 1
        verify_vehicle(session)
    return 0 if all(checks.values()) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", nargs="?", choices=("carla", "carla-only"), default="carla")
    parser.add_argument("--check", action="store_true", help="check existing services without starting them")
    parser.add_argument("--no-browser", action="store_true", help="skip opening the browser")
    parser.add_argument("--carla-version", choices=(*gateway.CARLA_VERSIONS, "0.9.16"),
                        help="require this engine; otherwise follow port 2000 or the saved cold-start preference")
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
    requested = "0.9" if args.carla_version == "0.9.16" else args.carla_version
    if args.check:
        return check(args.mode, state_dir, select_version(state_dir, requested))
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
    with runtime.startup_lock(state_dir):
        version = select_version(state_dir, requested, args.switch_version)
        restore = "spectator" if args.spectator else args.restore_ego
        start(args.mode, python, None, state_dir, not args.no_browser, version, args.switch_version, restore)
        if args.switch_version:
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
