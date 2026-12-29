"""Exclusive local version handoff, called inside the normal startup lock."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import secrets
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


def _batch_key(state):
    """Read the already-provisioned execution key without creating or changing it."""
    raw = runtime._read_key_bytes(Path(state) / "execution-key.txt")
    if len(raw) > 4098:
        raise ValueError("Invalid execution key file length")
    key = runtime._valid_key(raw.decode("ascii").rstrip("\r\n"))
    configured = os.environ.get("AW_HIL_CARLA_EXECUTION_KEY")
    if configured is not None and not secrets.compare_digest(runtime._valid_key(configured), key):
        raise ValueError("Configured execution key and the existing local key file differ")
    return key


def _batch_gateway_process(pid, state, root, family):
    interpreters = [state / "carla-python" / family / "Scripts/python.exe",
                    root / ".venv312/Scripts/python.exe", root / ".venv/Scripts/python.exe"]
    process = next((identity for python in interpreters if python.is_file()
                    and (identity := runtime.gateway_process(pid,
                        (root / "backend", root / "modules/simulation/services/simulation-service"), python))), None)
    if not process:
        raise RuntimeError("Could not verify the local gateway process; version switch cancelled.")
    return process


def _batch_gateway_readback(state, root, family, installations, native, reservation_owner=None):
    base = "http://127.0.0.1:8001/api/"
    status = runtime.get_json(base + "status")
    config = runtime.get_json(base + "runtime/status")
    if (Path(status.get("platform", {}).get("data_file") or "").resolve()
            != gateway.gateway_data_dir(root) / "platform_state.json"
            or Path(config.get("carla_root") or "").resolve() != installations[family]
            or config.get("host") not in {"localhost", "127.0.0.1", "::1"} or config.get("port") != 2000):
        raise RuntimeError("Gateway belongs to a different workspace or CARLA installation.")
    session = runtime.get_json(base + "engine/session")
    if (not gateway.gateway_is_ours(session) or session["source"].get("worldId") != native["worldId"]):
        raise RuntimeError("Gateway source and native world identity could not be verified.")
    restore = None
    if status.get("ego") is not None or session["source"].get("egoId") is not None:
        ego = status.get("ego") or {}
        restore = ego.get("type")
        if (session.get("connected") is not True or type(ego.get("id")) is not int or ego["id"] <= 0
                or ego["id"] != session["source"].get("egoId") or restore not in SUPPORTED_BLUEPRINTS):
            raise RuntimeError("Cannot identify the current ego for version switching. Existing world retained.")
    current = runtime.get_json(base + "engine/execution/status", headers={"X-AIStar-Execution-Key": _batch_key(state)})
    gate = current.get("mutationGate")
    if (current.get("enabled") is not True or current.get("inFlight") is not False or current.get("lease") is not None
            or not isinstance(gate, dict) or gate.get("owned") is not (reservation_owner is not None)
            or gate.get("ownerId") != reservation_owner or gate.get("safetyLatched") is not False
            or gate.get("executionInFlight") != 0 or gate.get("legacyInFlight") != 0):
        raise RuntimeError("Stop the active CARLA Run and release its lease/control owner before switching.")
    manual = runtime.get_json(base + "manual-driving/traffic-review")
    if not isinstance(manual, dict) or manual.get("active") is not False:
        raise RuntimeError("Manual driving is active or unconfirmed; version switch cancelled.")
    queue = status.get("operation_queue") or {}
    def finished(operation):
        return operation is None or isinstance(operation, dict) and operation.get("status") in {"succeeded", "failed", "cancelled"}
    if (queue.get("pending_count") != 0 or not finished(queue.get("current"))
            or queue.get("waiting") != [] or not finished(status.get("operation"))
            or status.get("autopilot_enabled") is not False or (status.get("ai_loop") or {}).get("enabled") is not False
            or (status.get("safety") or {}).get("emergency_stop") is not False
            or any(task.get("status") in {"pending", "queued", "running"}
                   for task in status["platform"].get("tasks", []))):
        raise RuntimeError("A native workstation operation or task is active; finish it before switching.")
    return session, restore


def _batch_native(state, family):
    native = gateway.probe_native(state, family, persist=False)
    if native.get("async") is not True or native.get("synchronousMode") is not False:
        raise RuntimeError("CARLA has an existing synchronous owner; version switch cancelled.")
    return native


def prepare_batch_switch(target, state, root):
    """Read-only explicit switch plan. BAT owns reservation, stop and launch."""
    target = gateway._family(target)
    root, state = Path(root).resolve(), Path(state).resolve()
    installations = discover_carla_installations()
    if target not in installations:
        raise RuntimeError("The target CARLA executable and matching SDK wheel are not installed.")
    engines, gateways = runtime.port_owners(2000), runtime.port_owners(8001)
    plan = {"contractVersion": "aw-hil.windows-carla-switch-plan/1", "root": str(root), "state": str(state),
            "fromVersion": None, "targetVersion": target, "worldId": None, "engine": None, "gateway": None,
            "gatewayId": None, "gatewaySource": None, "restoreBlueprint": None,
            "requiresSwitch": False, "reservationOwner": None}
    if not engines and not gateways:
        return plan
    if len(engines) != 1 or len(gateways) > 1:
        raise RuntimeError("CARLA process ownership is ambiguous; version switch cancelled.")
    family, engine = _engine_identity(next(iter(engines)), installations)
    plan.update(fromVersion=family, engine={"pid": engine.pid, "created": engine.created})
    if family == target:
        return plan
    if len(gateways) != 1:
        raise RuntimeError("The running CARLA server has no identifiable platform gateway; close it before switching.")
    process = _batch_gateway_process(next(iter(gateways)), state, root, family)
    native = _batch_native(state, family)
    session, restore = _batch_gateway_readback(state, root, family, installations, native)
    if (runtime.port_owners(2000) != engines or runtime.port_owners(8001) != gateways
            or _engine_identity(engine.pid, installations) != (family, engine)):
        raise RuntimeError("CARLA process identity changed during switch preparation.")
    if _batch_gateway_process(process.pid, state, root, family) != process:
        raise RuntimeError("Gateway process identity changed during switch preparation.")
    plan.update(worldId=native["worldId"], gateway={"pid": process.pid, "created": process.created},
                gatewayId=session["gatewayId"], gatewaySource=session["source"], restoreBlueprint=restore,
                requiresSwitch=True)
    return plan


def verify_batch_switch(plan, phase, state, root):
    """One read-only identity/idle verification; never reserve or stop a process."""
    root, state = Path(root).resolve(), Path(state).resolve()
    if (not isinstance(plan, dict) or plan.get("contractVersion") != "aw-hil.windows-carla-switch-plan/1"
            or plan.get("root") != str(root) or plan.get("state") != str(state)
            or plan.get("requiresSwitch") is not True or plan.get("fromVersion") not in gateway.CARLA_VERSIONS
            or plan.get("targetVersion") not in gateway.CARLA_VERSIONS
            or plan["fromVersion"] == plan["targetVersion"]
            or phase not in {"before-stop", "after-gateway-stop"}):
        raise ValueError("Invalid BAT CARLA switch plan or phase")
    for name in ("engine", "gateway"):
        value = plan.get(name)
        if (not isinstance(value, dict) or set(value) != {"pid", "created"}
                or type(value["pid"]) is not int or value["pid"] <= 0
                or type(value["created"]) is not int or value["created"] <= 0):
            raise ValueError("Invalid pinned CARLA switch process identity")
    owner = plan.get("reservationOwner")
    if not isinstance(owner, str) or not owner.startswith("version-switch/"):
        raise ValueError("BAT engine switch requires a confirmed version-switch reservation owner")
    parsed_owner = uuid.UUID(owner.removeprefix("version-switch/"))
    if owner != "version-switch/" + str(parsed_owner):
        raise ValueError("Invalid canonical version-switch reservation owner")
    receipt = gateway._read(state / "last-gateway-drain.json")
    reservation = receipt.get("reservation") if isinstance(receipt, dict) else None
    if (not isinstance(receipt, dict) or receipt.get("status") not in {"idle", "exam-released"} or not isinstance(reservation, dict)
            or reservation.get("status") != "reserved" or reservation.get("ownerId") != owner):
        raise RuntimeError("The saved gateway drain does not confirm this version-switch reservation.")
    installations = discover_carla_installations()
    if plan["targetVersion"] not in installations or plan["fromVersion"] not in installations:
        raise RuntimeError("The pinned CARLA installation/SDK pair changed before switching.")
    engine = runtime.ProcessIdentity(**plan["engine"])
    engines, gateways = runtime.port_owners(2000), runtime.port_owners(8001)
    if (engines != {engine.pid} or _engine_identity(engine.pid, installations) != (plan["fromVersion"], engine)):
        raise RuntimeError("The original CARLA PID, creation time or installation changed; engine retained.")
    if phase == "after-gateway-stop":
        if gateways:
            raise RuntimeError("The gateway port is occupied after stop; original engine retained.")
    elif gateways != {plan["gateway"]["pid"]} or _batch_gateway_process(
            plan["gateway"]["pid"], state, root, plan["fromVersion"]) != runtime.ProcessIdentity(**plan["gateway"]):
        raise RuntimeError("Gateway process identity changed before switch stop.")
    native = _batch_native(state, plan["fromVersion"])
    if native["worldId"] != plan.get("worldId"):
        raise RuntimeError("The pinned native CARLA world changed; original engine retained.")
    if phase == "before-stop":
        session, restore = _batch_gateway_readback(state, root, plan["fromVersion"], installations, native, owner)
        if (session["gatewayId"] != plan.get("gatewayId") or session["source"] != plan.get("gatewaySource")
                or restore != plan.get("restoreBlueprint")):
            raise RuntimeError("Gateway source or ego ownership changed before switch stop.")
    if (runtime.port_owners(2000) != engines or runtime.port_owners(8001) != gateways
            or _engine_identity(engine.pid, installations) != (plan["fromVersion"], engine)):
        raise RuntimeError("Native process or listener changed during switch verification.")
    return True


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
                    and (identity := runtime.gateway_process(gateway_pid, (root / "backend", root / "modules/simulation/services/simulation-service"), python))), None)
    if not process:
        raise RuntimeError("Could not verify the local gateway process; version switch cancelled.")
    base = "http://127.0.0.1:8001/api/"
    status = runtime.get_json(base + "status")
    runtime_state = runtime.get_json(base + "runtime/status")
    if (Path(status.get("platform", {}).get("data_file") or "").resolve()
            != gateway.gateway_data_dir(root) / "platform_state.json"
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
