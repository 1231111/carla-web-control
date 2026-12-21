"""Exclusive local version handoff, called inside the normal startup lock."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from http.client import HTTPConnection
import json
from pathlib import Path
import uuid

import carla_gateway as gateway
import launcher_runtime as runtime
from shared.config import discover_carla_installations
from infrastructure.carla.ego_preference import SUPPORTED_BLUEPRINTS


def select_version(state_dir, requested=None, switch=False):
    """Choose an SDK before importing carla. Native wheels cannot be swapped in-process."""
    if switch:
        return requested  # stop_previous verifies ownership before any explicit change.
    engines = runtime.port_owners(2000)
    installed = discover_carla_installations()
    if engines:
        if len(engines) != 1:
            raise RuntimeError(f"Ambiguous CARLA listeners on 2000: {sorted(engines)}.")
        pid = next(iter(engines))
        family, _ = _engine_identity(pid, installed)
        if requested and requested != family:
            display = {"1.0": "1.0", "0.9": "0.9.16"}
            raise RuntimeError(f"端口 2000 正在运行 CARLA {display.get(family, family)}（PID {pid}），"
                               f"与所选 CARLA {display.get(requested, requested)} 不一致。"
                               "请先关闭当前引擎，或改选正在运行的版本后重试。")
        print(f"[2000] Detected CARLA {family} (PID {pid}); following the running engine.", flush=True)
        return family
    if requested:
        return requested
    selected = gateway.selected_carla_version(state_dir)
    if selected not in installed and len(installed) == 1:
        available = next(iter(installed))
        print(f"[carla] {selected} not installed with its SDK; using the only available package {available}.",
              flush=True)
        return available
    return selected


def _engine_identity(pid, installations):
    """Match the live 2000 listener to a specific installed package, including UE's child."""
    with runtime._process_handle(pid, 0x1000) as handle:
        size = wintypes.DWORD(32768)
        name = ctypes.create_unicode_buffer(size.value)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        if not kernel.QueryFullProcessImageNameW(wintypes.HANDLE(handle), 0, name, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        image = Path(name.value).resolve()
        for family, package in installations.items():
            game = "CarlaUnreal" if family == "1.0" else "CarlaUE4"
            if image in {package / (game + ".exe"),
                         package / game / "Binaries/Win64" / (game + "-Win64-Shipping.exe")}:
                return family, runtime.ProcessIdentity(pid, runtime._creation_time(handle))
    raise RuntimeError(f"Port 2000 PID {pid} is not a recognized CARLA installation with a matching SDK. "
                       "Check CARLA_ROOT_1_0 / CARLA_ROOT_0_9. No process was stopped.")


def _reserve(key):
    connection = HTTPConnection("127.0.0.1", 8001, timeout=4)
    request_id = str(uuid.uuid4())
    try:
        connection.request("POST", "/api/engine/execution/reserve-version-switch",
                           body=json.dumps({"requestId": request_id}),
                           headers={"Content-Type": "application/json", "X-AIStar-Execution-Key": key})
        response = connection.getresponse()
        content = response.read(2048)
        if response.status != 200:
            raise RuntimeError(f"Gateway could not reserve the idle world for switching (HTTP {response.status}).")
        owner = "version-switch/" + request_id
        if json.loads(content).get("ownerId") != owner:
            raise RuntimeError("Gateway did not confirm the version-switch reservation.")
        return owner
    finally:
        connection.close()


def stop_previous(version, state_dir, root, *, stale_gateway=None):
    """Stop only a checked-out, idle gateway and its verified CARLA listener."""
    engines = runtime.port_owners(2000)
    gateways = runtime.port_owners(8001)
    if not engines and not gateways:
        return
    if len(engines) != 1 or len(gateways) > 1:
        raise RuntimeError("CARLA process ownership is ambiguous; version switch cancelled.")
    installations = discover_carla_installations()
    family, engine = _engine_identity(next(iter(engines)), installations)
    if stale_gateway is not None:
        # An external switch already replaced the engine. Only the gateway is stale.
        old_family, old_id, world_id = stale_gateway
        if family != version or old_family == version or old_family not in installations:
            raise RuntimeError("The running engine changed before gateway replacement.")
        family = old_family
    elif family == version:
        return  # start_all still verifies actual server/client versions and the gateway routes.
    if len(gateways) != 1:
        raise RuntimeError("The running CARLA server has no identifiable platform gateway; close it before switching.")
    gateway_pid = next(iter(gateways))
    interpreters = [state_dir / "carla-python" / family / "Scripts/python.exe",
                    root / ".venv312/Scripts/python.exe", root / ".venv/Scripts/python.exe"]
    process = next((identity for python in interpreters if python.is_file()
                    and (identity := runtime.gateway_process(gateway_pid, (root / "backend", root / "services/simulation-service"), python))), None)
    if not process:
        raise RuntimeError("Could not verify the local gateway process; version switch cancelled.")
    base = "http://127.0.0.1:8001/api/"
    status = runtime.get_json(base + "status")
    runtime_state = runtime.get_json(base + "runtime/status")
    if (Path(status.get("platform", {}).get("data_file") or "").resolve() not in {
            (root / "services/simulation-service/data/platform_state.json").resolve(),
            (root / "backend/data/platform_state.json").resolve()}  # pre-retirement identity
            or Path(runtime_state.get("carla_root") or "").resolve() != installations[family]
            or runtime_state.get("host") not in {"localhost", "127.0.0.1", "::1"}
            or runtime_state.get("port") != 2000):
        raise RuntimeError("Gateway belongs to a different workspace or CARLA installation.")
    session = runtime.get_json(base + "engine/session")
    if not gateway.gateway_is_ours(session):
        raise RuntimeError("Gateway session identity could not be verified.")
    restore = None
    if stale_gateway is not None:
        if session["gatewayId"] != old_id:
            raise RuntimeError("Gateway changed before replacement.")
    elif status.get("ego") is not None or session.get("source", {}).get("egoId") is not None:
        ego = status.get("ego") or {}
        restore = ego.get("type")
        if (session.get("connected") is not True or not ego.get("id")
                or ego["id"] != session["source"].get("egoId") or restore not in SUPPORTED_BLUEPRINTS):
            raise RuntimeError("Cannot identify the current ego for version switching. Existing world retained.")
    key = runtime.execution_key(state_dir)
    def execution():
        return runtime.get_json(base + "engine/execution/status", headers={"X-AIStar-Execution-Key": key})
    current = execution()
    if current.get("enabled") is not True or current.get("inFlight") is not False or current.get("lease") is not None:
        raise RuntimeError("Stop the active CARLA Run and release its lease before switching.")
    queue = status.get("operation_queue") or {}
    def finished(operation):
        return operation is None or operation.get("status") in {"succeeded", "failed", "cancelled"}
    if (queue.get("pending_count") != 0 or not finished(queue.get("current"))
            or any(task.get("status") in {"pending", "queued", "running"}
                   for task in status["platform"].get("tasks", []))):
        raise RuntimeError("A native workstation operation or task is active; finish it before switching.")
    owner = _reserve(key)
    def still_idle():
        current = execution()
        gate = current.get("mutationGate") or {}
        latest = runtime.get_json(base + "engine/session")
        return (gate.get("ownerId") == owner and gate.get("safetyLatched") is False
                and gate.get("legacyInFlight") == 0 and gate.get("executionInFlight") == 0
                and current.get("lease") is None and current.get("inFlight") is False
                and latest.get("gatewayId") == session["gatewayId"] and latest.get("source") == session.get("source")
                and (stale_gateway is None or (
                    _engine_identity(engine.pid, installations) == (version, engine)
                    and gateway.engine_world_id(version, strict=True) == world_id))
                and runtime.port_owners(2000) == engines and runtime.port_owners(8001) == gateways)
    runtime.stop_gateway(process, still_idle)
    if stale_gateway is None:
        runtime.stop_gateway(engine, lambda: not runtime.port_owners(8001) and runtime.port_owners(2000) == engines)
    return restore
