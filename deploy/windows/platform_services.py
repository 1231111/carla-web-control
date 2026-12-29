"""Process arguments and readiness checks for the local management API and workstation."""
from __future__ import annotations

from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from urllib.parse import urlsplit


MANAGEMENT = "http://127.0.0.1:8000"
GATEWAY = "http://127.0.0.1:8001"
WORKSTATION = "http://127.0.0.1:5173"
# These deployment locators are consumed by the platform's existing stores and
# process-package registry. BAT strips inherited AW_HIL_* from child processes,
# so retain their explicit values (including empty values) in the public launch
# descriptor rather than silently switching to default persistent data.
PLATFORM_DATA_LOCATORS = (
    "AW_HIL_MANAGEMENT_DIR", "AW_HIL_SCENARIO_DIR", "AW_HIL_EVALUATION_DIR",
    "AW_HIL_DATA_CENTER_DIR", "AW_HIL_REPLAY_DIR", "AW_HIL_ACTOR_ASSET_DIR",
    "AW_HIL_MODEL_STUDIO_DIR", "AW_HIL_ALGORITHM_CENTER_DIR", "AW_HIL_ALGORITHM_PACKAGES",
)


def management_spec(root: Path, python: Path, mode: str, key: str):
    if mode != "carla":
        raise ValueError("Unsupported management mode")
    if not (32 <= len(key) <= 4096 and key.isascii() and all(33 <= ord(ch) <= 126 for ch in key)):
        raise ValueError("CARLA startup requires a valid local execution key")
    # Explicit deployment policy wins; the protected local file supplies a
    # digest-only policy after an administrator explicitly provisions it.
    try:
        from .local_identity import policy_overrides
    except ImportError:  # Direct start_all.py import.
        from local_identity import policy_overrides
    identity = policy_overrides() if os.name == "nt" and os.environ.get("LOCALAPPDATA") else {}
    return ([str(python), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000",
             "--no-proxy-headers", "--workers", "1"],
            root / "modules/platform/services/platform-api", {
                "AW_HIL_CARLA_GATEWAY_URL": GATEWAY,
                "AW_HIL_ENABLE_GATEWAY_EXECUTION": "1",
                "AW_HIL_CARLA_EXECUTION_KEY": key,
                "AW_HIL_AUTH_REDIS_URL": os.environ.get("AW_HIL_AUTH_REDIS_URL", "redis://127.0.0.1:6379/1"),
                "AW_HIL_REQUIRE_PLATFORM_SESSION": "1",
                **identity,
            })


def write_batch_descriptor(root, python, state):
    """Export one management launch's public inputs; BAT owns process startup."""
    try:
        from . import exam_services
    except ImportError:
        import exam_services
    root, python, state = Path(root).resolve(), Path(python).resolve(), Path(state).resolve()
    key = exam_services._execution_key(state)
    argv, project, environment = management_spec(root, python, "carla", key)
    # BAT clears inherited AW_HIL_*; forward the credential file path, never its contents.
    environment.update({name: os.environ[name] for name in (*PLATFORM_DATA_LOCATORS, "AW_HIL_RUN_IDENTITIES",
                                                         "AW_HIL_MEMORY_DSN_FILE")
                        if name in os.environ})
    environment.update(exam_services.consumer_environment("platform", state))
    if environment.pop("AW_HIL_CARLA_EXECUTION_KEY", None) != key:
        raise RuntimeError("Management execution credential binding differs")
    descriptor = {
        "schemaVersion": "aw-hil.local-exam-launch/1", "role": "platform", "port": 8000,
        "python": argv[0], "project": str(project), "entry": "app.main:app", "argv": argv[1:],
        "environment": environment,
        "secretEnvironmentFiles": {"AW_HIL_CARLA_EXECUTION_KEY": str(state / "execution-key.txt")},
        "productionAccepted": False,
    }
    path = state / "batch-launch/platform.json"
    exam_services._write(path, descriptor)
    return path


def frontend_spec(root: Path, node: Path):
    directory = root / "apps/sim-workstation"
    return ([str(node), str(directory / "node_modules/vite/bin/vite.js"),
             "--config", "vite.platform.config.ts",
             "--host", "127.0.0.1", "--port", "5173", "--strictPort"], directory,
            {"VITE_BACKEND_URL": MANAGEMENT})


def prepare_frontend(root: Path, node: Path):
    command, directory, _ = frontend_spec(root, node)
    if Path(command[1]).is_file() and (directory / "node_modules/@vitejs/plugin-vue/package.json").is_file():
        return
    npm = shutil.which("npm.cmd") or shutil.which("npm")
    candidates = [node.resolve().parent / "node_modules/npm/bin/npm-cli.js"]
    if npm:
        candidates.append(Path(npm).resolve().parent / "node_modules/npm/bin/npm-cli.js")
    script = next((path for path in candidates if path.is_file()), None)
    if not script:
        raise RuntimeError("Local Vite dependencies are missing. Install Node.js with npm, then retry.")
    print("[frontend] Installing dependencies from package-lock.json ...", flush=True)
    subprocess.run([str(node), str(script), "ci", "--include=dev", "--no-audit", "--no-fund"],
                   cwd=directory, check=True)


def pip_install(python: Path, *arguments, quiet=False):
    """Install into the launcher interpreter with UTF-8 forced for pip itself.

    pip decodes requirements files with the platform default codec, which is GBK on a
    Chinese Windows install. A single UTF-8 character in a comment (for example an
    em dash) then aborts the install before any package is downloaded. UTF-8 mode
    makes the launcher independent of the active code page.
    """
    argv = [str(python), "-m", "pip", "install", "--disable-pip-version-check"]
    if quiet:
        argv.append("--quiet")
    subprocess.run(argv + list(arguments), check=True,
                   env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})


def check_requirements(path: Path):
    """Reject non-ASCII bytes beyond a UTF-8 BOM, and name the offending line.

    pip decodes requirements files with the active code page (GBK on Chinese Windows),
    not UTF-8, so a single UTF-8 character in a comment raises UnicodeDecodeError while
    parsing and no package is ever downloaded. Keeping these files ASCII makes them
    readable under every code page.
    """
    data = path.read_bytes()
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]  # pip strips a UTF-8 BOM before decoding
    for offset, byte in enumerate(data):
        if byte > 0x7F:
            line = data[:offset].count(b"\n") + 1
            raise RuntimeError(f"{path}:{line} contains non-ASCII byte 0x{byte:02x}. "
                               "requirements files must stay ASCII: pip decodes them with the "
                               "active code page and aborts before installing anything.")


def prepare_management(root: Path, python: Path):
    directory = root / "modules/platform/services/platform-api"
    requirements = directory / "requirements.txt"
    check_requirements(requirements)
    # Do not import app.main as a check; it loads persistent state at import time.
    probe = "import fastapi, uvicorn, websockets; from pydantic import field_validator"
    satisfied = subprocess.run([str(python), "-c", probe],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    if not satisfied:
        print("[management] Installing Python dependencies ...", flush=True)
        pip_install(python, "-r", str(requirements))
        return
    # The probe only covers the service-critical imports, while requirements.txt also
    # pins optional clients (pillow, carla). Re-run the file quietly so the installed
    # set never drifts from the manifest; an already-satisfied run downloads nothing.
    pip_install(python, "-r", str(requirements), quiet=True)


class RequestRejected(RuntimeError):
    """A verified gateway explicitly refused a write before performing it."""


def _request(origin: str, path: str, *, body=None, html=False, text=False, require_platform_proxy=False,
             timeout=2.5, limit=128 * 1024, raise_rejected=False):
    # Direct loopback HTTP: never follow redirects, use HTTP proxies, or send deployment credentials.
    url = urlsplit(origin)
    if url.scheme != "http" or url.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("Launcher checks require a loopback HTTP origin")
    conn = HTTPConnection(url.hostname, url.port, timeout=timeout)
    try:
        payload = json.dumps(body).encode("utf-8") if body is not None else None
        conn.request("POST" if body is not None else "GET", path, body=payload,
                     headers={"Content-Type": "application/json"} if body is not None else {})
        response = conn.getresponse()
        if require_platform_proxy and response.headers.get_all("X-AW-Workstation-Proxy") != ["platform-api"]:
            return None
        rejected = (raise_rejected and require_platform_proxy and body is not None
                    and response.status in (409, 422))
        if response.status != 200 and not rejected:
            return None
        expected = ({"text/javascript", "application/javascript", "text/css"} if text else
                    {"text/html" if html else "application/json"})
        if response.headers.get_content_type() not in expected:
            return None
        raw = response.read(limit + 1)
        if len(raw) > limit:
            return None
        if html or text:
            return raw.decode("utf-8")
        value = json.loads(raw)
        if rejected:
            if isinstance(value, dict) and value.get("detail"):
                raise RequestRejected(f"Gateway rejected request (HTTP {response.status})")
            return None
        return value if isinstance(value, dict) else None
    except (OSError, HTTPException, ValueError, RecursionError):
        return None
    finally:
        conn.close()


def _data(response):
    if isinstance(response, dict) and response.get("code") == 0 and isinstance(response.get("data"), dict):
        return response["data"]
    return {}


def management_identity(origin: str = MANAGEMENT) -> bool:
    return (_data(_request(origin, "/")).get("service") == "aw-hil-platform-api"
            and (_request(origin, "/health") or {}).get("status") == "ok")


def authentication_ready(origin: str = MANAGEMENT) -> bool:
    result = _request(origin, "/api/v1/auth/ready")
    data = _data(result)
    return (isinstance(result, dict) and result.get("contract") == "aw-hil.platform-session/1"
            and data.get("status") == "ready" and data.get("sessionTtlSeconds") == 15 * 24 * 60 * 60
            and "scene-editor" in data.get("ssoClients", []))


def authentication_route_ready(origin: str = WORKSTATION) -> bool:
    """Verify the workstation's public bootstrap route to the Redis-backed API."""
    result = _request(origin, "/api/v1/auth/ready")
    data = _data(result)
    return (isinstance(result, dict) and result.get("contract") == "aw-hil.platform-session/1"
            and data.get("status") == "ready" and data.get("sessionTtlSeconds") == 1296000
            and "scene-editor" in data.get("ssoClients", []))


def _preflight(origin, target):
    # The platform implements this POST as a read-only diagnostic: no Run, lease, or world command.
    return _data(_request(origin, "/api/v1/engine/preflight", body={"executionTarget": target}))


def _checks(report):
    rows = report.get("checks")
    if not isinstance(rows, list):
        return {}
    return {row["name"]: row.get("passed") for row in rows if isinstance(row, dict) and isinstance(row.get("name"), str)}


def management_ready(origin: str = MANAGEMENT) -> bool:
    return management_identity(origin) and authentication_ready(origin) and scene_asset_routes_ready(origin)


def scene_asset_routes_ready(origin: str = MANAGEMENT) -> bool:
    """Reject an older platform using public metadata, without reading protected records."""
    # The complete platform schema exceeds the usual small status response budget.
    schema = _request(origin, "/openapi.json", limit=2 * 1024 * 1024)
    paths = schema.get("paths") if isinstance(schema, dict) else None
    required = ("/api/v1/scene-assets/catalog", "/api/v1/scene-assets/resolve")
    return isinstance(paths, dict) and all(
        isinstance(paths.get(path), dict) and isinstance(paths[path].get("get"), dict) for path in required)


def frontend_ready(origin: str = WORKSTATION) -> bool:
    page = _request(origin, "/", html=True)
    if not page or not re.search(r"<title>(?:自动驾驶人工智能在环测试平台|AW-HIL Sim Workstation(?:\s[^<]*)?)</title>", page):
        return False
    if not re.search(r'src="/src/main\.ts(?:\?[^"]*)?"', page):
        return False
    return (_request(origin, "/contracts/aw-hil-braking-1.0.schema.json") or {}).get("$id") == "urn:aw-hil:braking:1.0"


def route_problem(mode: str, gateway_id: str | None = None, ui_origin: str = WORKSTATION,
                  require_ego: bool = True, expected_world: str | None = None) -> str | None:
    """Check the frontend's actual same-origin requests. Return the failing link for diagnostics."""
    if mode != "carla":
        raise ValueError("Unsupported workstation mode")
    target = "carla-gateway"
    report = _preflight(ui_origin, target)
    checks = _checks(report)
    if report.get("executionTarget") != target:
        return "5173 -> 8000: management preflight did not return the requested execution target"
    enabled = checks.get("platform_execution_transport")
    if enabled is not True:
        return "5173 -> 8000: management execution mode does not match the requested mode"
    required = ["gateway_available", "gateway_run_lifecycle"]
    if require_ego:
        required.append("gateway_connected")
    for name in required:
        if checks.get(name) is not True:
            return f"5173 -> 8000 -> 8001: {name} was not confirmed"
    binding = report.get("binding")
    observed = binding.get("gateway") if isinstance(binding, dict) else None
    if not require_ego and observed is None:
        # The engine can be up before its first ego exists. Preflight purposely only binds an
        # ego-confirmed session. The caller separately verifies 2000 and the gateway's RPC connection.
        reply = _data(_request(ui_origin, "/api/v1/engine/gateway"))
        observed = reply.get("session") if reply.get("status") == "available" else None
    if not gateway_id or not isinstance(observed, dict) or observed.get("gatewayId") != gateway_id:
        return "5173 -> 8000 -> 8001: gateway identity differs from the local gateway"
    session = _request(ui_origin, "/engine-api/engine/session", require_platform_proxy=True) or {}
    caps = session.get("capabilities")
    if (session.get("schemaVersion") != "1.0" or session.get("engine") != "carla"
            or type(session.get("connected")) is not bool or (require_ego and not session["connected"])
            or not isinstance(caps, dict)
            or caps.get("runLifecycle") is not True or caps.get("synchronousStep") is not True):
        return "5173 -> 8000 -> 8001: platform-api proxy or connected CARLA execution gateway was not confirmed"
    source = session.get("source")
    if (session.get("gatewayId") != gateway_id or not isinstance(source, dict)
            or set(source) != {"worldId", "egoId", "cameraId"}
            or (expected_world is not None and source.get("worldId") != expected_world)
            or (require_ego and (not source.get("worldId") or not source.get("egoId")))
            or (not session["connected"] and source.get("egoId") is not None)
            or observed.get("source") != source):
        return "5173 -> 8000 -> 8001: gateway/world/ego/camera identities differ from the management route"
    return None


def startup_route_problem(mode: str, ui_origin: str = WORKSTATION) -> str | None:
    """Only probe the safe bootstrap route before a browser user is authenticated."""
    if mode != "carla":
        raise ValueError("Unsupported workstation mode")
    if not authentication_route_ready(ui_origin):
        return "5173 -> 8000: Redis-backed login bootstrap route was not confirmed"
    return None


def verify_routes(mode: str, gateway_id: str | None = None, ui_origin: str = WORKSTATION, require_ego: bool = True) -> bool:
    return route_problem(mode, gateway_id, ui_origin, require_ego) is None
