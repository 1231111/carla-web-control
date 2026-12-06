"""One-click startup for the existing local AW-HIL services."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from urllib.error import HTTPError
import webbrowser

import carla_gateway as gateway
import launcher_runtime as runtime
import platform_services as platform

ROOT = Path(__file__).resolve().parents[2]
GATEWAY = platform.GATEWAY
SESSION = GATEWAY + "/api/engine/session"
STATUS = GATEWAY + "/api/status"
EXECUTION = GATEWAY + "/api/engine/execution/status"
RECOVERABLE = (OSError, ValueError, RuntimeError, subprocess.SubprocessError)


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


def authenticated_session(key, manifest=None):
    session = gateway_session()
    if not session or not gateway.gateway_ready(session):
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
            source = session["source"]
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
    identity = runtime.gateway_process(pid, ROOT / "backend", python)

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


def carla_client_wheel(carla_root):
    """Pick the wheel built for this interpreter, whatever the CARLA release is."""
    tag = f"cp{sys.version_info.major}{sys.version_info.minor}"
    dist = carla_root / "PythonAPI/carla/dist"
    return ((sorted(dist.glob(f"carla-*{tag}-*.whl")) or sorted(dist.glob("carla-*.whl"))
             or sorted(dist.glob("carla-*.egg"))) or [None])[0]


def installed_carla_version(python):
    """Read the installed client version, so a stale 0.9.x client cannot silently face a 1.0 server."""
    probe = "import importlib.metadata as m; print(m.version('carla'))"
    result = subprocess.run([python, "-c", probe], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None


def prepare_carla(python, carla_root, full):
    def available(imports):
        return subprocess.run([python, "-c", imports], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    wheel = carla_client_wheel(carla_root)
    if not wheel:
        raise RuntimeError(f"CARLA Python client wheel was not found under {carla_root}.")
    # The client and the server must be the same release; an older client connects but
    # fails on the first RPC, which is far harder to diagnose than reinstalling the wheel.
    expected = wheel.name.split("-")[1]
    if installed_carla_version(python) != expected:
        say(f"[carla] Installing Python client {expected} ...")
        platform.pip_install(python, str(wheel))
    if full and not available("import fastapi, uvicorn, numpy, onnxruntime, multipart, PIL, websockets; from pydantic import field_validator"):
        requirements = ROOT / "backend/requirements.txt"
        platform.check_requirements(requirements)
        platform.pip_install(python, "-r", str(requirements))


def carla_stack(mode, python, key, home, state_dir, logs):
    render = gateway.render_profile()
    say(f"[carla] Render profile {render.name}: {render.quality_level} "
        f"{render.width}x{render.height}@{render.fps}fps "
        f"({'offscreen' if render.offscreen else 'windowed'}). "
        "Sensor resolution is set separately by the video-stream profile.")
    command = gateway.engine_command(home)
    engine_dir = Path(command[0]).parent
    prepare_carla(python, engine_dir, mode != "carla-only")
    ensure_service("carla", 2000, lambda: (command, engine_dir, {}), gateway.engine_ready,
                   logs, seconds=180, detached_parent=True)
    if mode == "carla-only":
        return None
    ready = authenticated_session(key)
    if ready:
        say("[8001] CARLA execution gateway already ready.")
        return ready
    session = gateway_session()
    if session:
        manifest = migrate_observer(session, python, key, state_dir)
    else:
        if runtime.port_owners(8001):
            raise RuntimeError("Port 8001 has an unrecognized listener. Check the gateway log and owning PID.")
        manifest = gateway.choose_manifest(ROOT, state_dir)
    def launch():
        env = gateway.gateway_environment(engine_dir, key, manifest)
        env["AISTAR_SESSION_CHECKPOINT_FILE"] = str(state_dir / "session-resume.json")
        return [str(python), "-u", str(ROOT / "backend/main.py")], ROOT / "backend", env

    return ensure_service("gateway", 8001, launch, lambda: authenticated_session(key, manifest), logs, seconds=90)


def start(mode, python, home, state_dir, open_browser):
    logs = state_dir / "logs"
    key = runtime.execution_key(state_dir) if mode != "carla-only" else None
    failures = []
    session = None
    if mode != "demo":
        try:
            session = carla_stack(mode, python, key, home, state_dir, logs)
            if mode == "carla" and not session:
                raise RuntimeError("The gateway session changed during startup.")
        except RECOVERABLE as exc:
            failures.append(str(exc))
    if mode != "carla-only":
        def business_spec():
            platform.prepare_management(ROOT, python)
            # Demo only starts the business service and UI. The same configuration also serves
            # a later full launch; the legacy business adapter never connects to the CARLA world.
            return platform.management_spec(ROOT, python, "carla", key)
        def web_spec():
            node = shutil.which("node.exe")
            if not node:
                raise RuntimeError("Node.js was not found. Install Node.js with npm.")
            platform.prepare_frontend(ROOT, Path(node))
            return platform.frontend_spec(ROOT, Path(node))
        for name, port, factory, probe in (
            ("management", 8000, business_spec, lambda: platform.management_ready(mode="available" if mode == "demo" else "carla")),
            ("workstation", 5173, web_spec, platform.frontend_ready),
        ):
            try:
                ensure_service(name, port, factory, probe, logs)
            except RECOVERABLE as exc:
                failures.append(str(exc))
        if not failures:
            problem = wait_for_routes(mode, session)
            if problem:
                failures.append(problem)
    if failures:
        raise RuntimeError("\n".join(failures) + f"\nService logs: {logs}")
    if mode == "carla-only":
        return
    url = platform.WORKSTATION + ("/sim-workstation" if mode == "carla" else "/")
    if session and not session.get("connected"):
        say("CARLA is running on a new map. Select an ego vehicle in the workstation to enable Run.")
    say(f"Ready: {url}")
    if open_browser:
        webbrowser.open(url)


def wait_for_routes(mode, session):
    last_problem = None
    def connected():
        nonlocal last_problem
        last_problem = platform.route_problem(mode, (session or {}).get("gatewayId"),
                                              require_ego=bool((session or {}).get("connected")))
        return last_problem is None
    try:
        wait_until("workstation proxy routes", connected, 20)
    except RuntimeError:
        return last_problem or "Workstation proxy readiness timed out."
    return None


def check(mode, state_dir):
    checks = {}
    session = None
    if mode != "demo":
        render = gateway.render_profile()
        say(f"[carla] Configured render profile: {render.name} / {render.quality_level} "
            f"{render.width}x{render.height}@{render.fps}fps")
        try:
            checks[2000] = gateway.engine_ready()
        except ImportError:
            say("CARLA Python client is unavailable in this interpreter.")
            checks[2000] = False
        if mode == "carla":
            path = state_dir / "execution-key.txt"
            key = path.read_text(encoding="ascii").strip() if path.is_file() else ""
            session = authenticated_session(key) if key else None
            checks[8001] = bool(session)
    if mode != "carla-only":
        checks[8000] = platform.management_ready(mode="available" if mode == "demo" else "carla")
        checks[5173] = platform.frontend_ready()
    for port, ready in checks.items():
        say(f"[{port}] {'ready' if ready else 'not ready'} (listening PIDs: {sorted(runtime.port_owners(port))})")
    if all(checks.values()) and mode != "carla-only":
        problem = platform.route_problem(mode, (session or {}).get("gatewayId"), require_ego=bool((session or {}).get("connected")))
        if problem:
            say(problem)
            return 1
    return 0 if all(checks.values()) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", nargs="?", choices=("carla", "demo", "carla-only"), default="carla")
    parser.add_argument("--check", action="store_true", help="check existing services without starting them")
    parser.add_argument("--no-browser", action="store_true", help="skip opening the browser")
    parser.add_argument("--render", choices=tuple(gateway.RENDER_PROFILES),
                        help="engine render profile: low / medium / high / epic / cinematic "
                             "(overrides CARLA_RENDER_PROFILE; changing it restarts the engine)")
    args = parser.parse_args()
    # 在启动任何子进程之前把档位写进环境，网关进程会继承，重启引擎时保持一致。
    if args.render:
        os.environ["CARLA_RENDER_PROFILE"] = args.render
    state_dir = Path(os.environ["LOCALAPPDATA"]) / "AI-STAR/runtime"
    if args.check:
        return check(args.mode, state_dir)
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
        start(args.mode, python, Path(os.environ.get("CARLA_ROOT", gateway.DEFAULT_CARLA_ROOT)),
              state_dir, not args.no_browser)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RECOVERABLE as failure:
        print(f"[ERROR] {failure}", file=sys.stderr, flush=True)
        sys.exit(1)
