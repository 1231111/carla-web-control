"""JSONP legacy endpoints (extracted verbatim from bootstrap).

Handlers delegate to the existing controllers; platform_snapshot, autopilot
and apply_vehicle_control_payload stay in bootstrap and are injected via
bind() (provider lookup, so rebinding stays visible). Route paths and
payloads unchanged.
"""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import Response

from interfaces.http import (
    ego_vehicle_controller, map_controller, peripheral_controller,
    platform_controller, runtime_controller, task_controller,
)

router = APIRouter(tags=["JSONP"])

_provider = None


def bind(provider):
    global _provider
    _provider = provider


def platform_snapshot():
    return _provider("platform_snapshot")()


def autopilot(enabled):
    return _provider("autopilot")(enabled)


def apply_vehicle_control_payload(payload):
    return _provider("apply_vehicle_control_payload")(payload)


def jsonp(callback: str, payload: dict):
    import json

    safe_callback = "".join(ch for ch in callback if ch.isalnum() or ch in "._$") or "callback"
    return Response(
        content=f"{safe_callback}({json.dumps(payload, ensure_ascii=False)});",
        media_type="application/javascript; charset=utf-8",
    )


@router.get("/api/jsonp/status")
def jsonp_status(callback: str = "__CARLA_JSONP__"):
    return jsonp(callback, runtime_controller.status())


@router.get("/api/jsonp/platform")
def jsonp_platform(callback: str = "__CARLA_JSONP__"):
    return jsonp(callback, platform_snapshot())


@router.get("/api/jsonp/connect")
def jsonp_connect(callback: str = "__CARLA_JSONP__"):
    return jsonp(callback, runtime_controller.api_connect())


@router.get("/api/jsonp/spawn")
def jsonp_spawn(callback: str = "__CARLA_JSONP__", autopilot: bool = False, blueprint_filter: str = "vehicle.tesla.model3"):
    return jsonp(callback, task_controller.spawn_ego_vehicle(task_controller.SpawnEgoVehicleRequest(blueprint_filter=blueprint_filter, autopilot=autopilot)))


@router.get("/api/jsonp/map")
def jsonp_map(town: str, callback: str = "__CARLA_JSONP__"):
    return jsonp(callback, map_controller.load_map(map_controller.LoadMapRequest(town=town)))


@router.get("/api/jsonp/reset")
def jsonp_reset(callback: str = "__CARLA_JSONP__"):
    return jsonp(callback, map_controller.reset_world())


@router.get("/api/jsonp/weather")
def jsonp_weather(preset: str, callback: str = "__CARLA_JSONP__"):
    return jsonp(callback, map_controller.set_weather(map_controller.SetWeatherRequest(preset=preset)))


@router.get("/api/jsonp/autopilot")
def jsonp_autopilot(enabled: bool, callback: str = "__CARLA_JSONP__"):
    return jsonp(callback, ego_vehicle_controller.set_ego_vehicle_autopilot(enabled))


@router.get("/api/jsonp/control")
def jsonp_control(
    callback: str = "__CARLA_JSONP__",
    throttle: float = 0.0,
    steer: float = 0.0,
    brake: float = 0.0,
    reverse: bool = False,
    hand_brake: bool = False,
):
    return jsonp(
        callback,
        ego_vehicle_controller.control_ego_vehicle_manually(
            ego_vehicle_controller.ManualEgoVehicleControlRequest(throttle=throttle, steer=steer, brake=brake, reverse=reverse, hand_brake=hand_brake)
        ),
    )


@router.get("/api/jsonp/bsm")
def jsonp_bsm(
    callback: str = "__CARLA_JSONP__",
    target: str = "VUT-01",
    x: float = 0.0,
    y: float = 0.0,
    speed: float = 0.0,
    heading: float = 0.0,
):
    return jsonp(callback, platform_controller.inject_bsm(platform_controller.BsmInjectionRequest(target=target, x=x, y=y, speed=speed, heading=heading)))


@router.get("/api/jsonp/ai")
def jsonp_ai(
    callback: str = "__CARLA_JSONP__",
    name: str = "Default AI Endpoint",
    mode: str = "online",
    protocol: str = "REST",
    endpoint: str = "http://127.0.0.1:9000/infer",
    enabled: bool = True,
):
    return jsonp(callback, platform_controller.upsert_ai_endpoint(platform_controller.AiEndpointRequest(name=name, mode=mode, protocol=protocol, endpoint=endpoint, enabled=enabled)))


@router.get("/api/jsonp/sensor")
def jsonp_sensor(
    callback: str = "__CARLA_JSONP__",
    sensor_type: str = "camera",
    enabled: bool = True,
    noise: float = 0.0,
    dropout: float = 0.0,
    fault: str = "none",
):
    return jsonp(callback, peripheral_controller.configure_sensor(peripheral_controller.ConfigureSensorRequest(sensor_type=sensor_type, enabled=enabled, noise=noise, dropout=dropout, fault=fault)))


@router.get("/api/jsonp/task")
def jsonp_task(
    callback: str = "__CARLA_JSONP__",
    name: str = "Untitled test",
    scenario: str = "Town10HD_Opt",
    batch_count: int = 1,
    description: str = "",
):
    return jsonp(callback, platform_controller.create_task(platform_controller.CreateTestTaskRequest(name=name, scenario=scenario, batch_count=batch_count, description=description)))


@router.get("/api/jsonp/scenario")
def jsonp_scenario(
    callback: str = "__CARLA_JSONP__",
    name: str = "Scenario",
    map_name: str = "Town10HD_Opt",
    weather: str = "ClearNoon",
    vehicles: int = 4,
    notes: str = "",
):
    return jsonp(callback, platform_controller.save_scenario(platform_controller.SaveScenarioTemplateRequest(name=name, map_name=map_name, weather=weather, vehicles=vehicles, notes=notes)))


@router.get("/api/jsonp/user")
def jsonp_user(callback: str = "__CARLA_JSONP__", username: str = "tester", role: str = "tester"):
    return jsonp(callback, platform_controller.add_user(platform_controller.ConfigureUserRequest(username=username, role=role)))


@router.get("/api/jsonp/stream")
def jsonp_stream(callback: str = "__CARLA_JSONP__", preset: str = "balanced"):
    return jsonp(callback, peripheral_controller.configure_video_stream(peripheral_controller.ConfigureVideoStreamRequest(preset=preset)))


@router.get("/api/jsonp/runtime_status")
def jsonp_runtime_status(callback: str = "__CARLA_JSONP__"):
    return jsonp(callback, runtime_controller.api_runtime_status())


@router.get("/api/jsonp/runtime_start")
def jsonp_runtime_start(callback: str = "__CARLA_JSONP__"):
    return jsonp(callback, runtime_controller.api_runtime_start())


@router.get("/api/jsonp/runtime_stop")
def jsonp_runtime_stop(callback: str = "__CARLA_JSONP__"):
    return jsonp(callback, runtime_controller.api_runtime_stop())


@router.get("/api/jsonp/runtime_restart")
def jsonp_runtime_restart(callback: str = "__CARLA_JSONP__"):
    return jsonp(callback, runtime_controller.api_runtime_restart())
