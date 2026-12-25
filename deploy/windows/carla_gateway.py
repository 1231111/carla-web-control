"""Windows launcher CARLA probes, read-only handoff planning and service configuration."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "modules/simulation/services/simulation-service"))
from infrastructure.carla.existing_session import resolve_existing_session, save_manifest
from shared.config import (CARLA_VERSIONS, RENDER_PROFILES, load_render_profile, require_carla_version,
                           resolve_carla_executable, resolve_carla_root, selected_carla_version)

__all__ = ["CARLA_VERSIONS", "RENDER_PROFILES", "engine_command", "engine_ready", "engine_world_id", "render_profile",
           "resolve_carla_root", "selected_carla_version"]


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
