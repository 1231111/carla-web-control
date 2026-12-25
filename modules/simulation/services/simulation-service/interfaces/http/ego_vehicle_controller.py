from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable

from fastapi import APIRouter
from pydantic import BaseModel, Field

from application.ego_vehicle_control_service import EgoVehicleControlService
from application.runtime.mutation_gate import MutationDenied
from domain.simulation_entity.models import ManualEgoVehicleControlCommand


logger = logging.getLogger("aistar.backend.ego_vehicle_controller")
router = APIRouter(prefix="/api", tags=["被测车辆"])


class ManualEgoVehicleControlRequest(BaseModel):
    throttle: float = Field(0.0, ge=0.0, le=1.0)
    steer: float = Field(0.0, ge=-1.0, le=1.0)
    brake: float = Field(0.0, ge=0.0, le=1.0)
    reverse: bool = False
    hand_brake: bool = False


class KeyboardControlRequest(ManualEgoVehicleControlRequest):
    world_id: str = Field(pattern=r"^\d{1,24}$")
    ego_id: int = Field(gt=0, strict=True)
    connected_at: float = Field(gt=0, allow_inf_nan=False)
    session_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{8,80}$")
    seq: int = Field(gt=0, le=2**53 - 1, strict=True)
    release: bool = False


@dataclass
class EgoVehicleControllerDependencies:
    """被测车辆控制器依赖。

    控制器只负责 HTTP 参数转换，不直接持有 CARLA 全局状态。需要访问运行态时，
    通过启动编排模块注入的函数完成，方便后续继续拆小。
    """

    ego_vehicle_control_service: EgoVehicleControlService
    get_carla_module: Callable[[], Any | None]
    get_ego_vehicle: Callable[[], Any | None]
    is_ego_vehicle_autopilot_enabled: Callable[[], bool]
    get_traffic_manager_port: Callable[[], int]
    set_last_error: Callable[[str | None], None]
    build_actor_snapshot: Callable[[Any | None], dict | None]
    submit_keyboard: Callable[..., dict] | None = None


ego_vehicle_controller_dependencies: EgoVehicleControllerDependencies | None = None


def configure_dependencies(value: EgoVehicleControllerDependencies):
    """由启动入口注入依赖，避免控制器反向导入启动编排模块。"""

    global ego_vehicle_controller_dependencies
    ego_vehicle_controller_dependencies = value


def require_ego_vehicle_controller_dependencies() -> EgoVehicleControllerDependencies:
    if ego_vehicle_controller_dependencies is None:
        raise RuntimeError("被测车辆控制器依赖未初始化")
    return ego_vehicle_controller_dependencies


@router.post("/control")
def control_ego_vehicle_manually(command: ManualEgoVehicleControlRequest):
    """被测车辆手动控制接口。"""

    controller_dependencies = require_ego_vehicle_controller_dependencies()
    carla_module = controller_dependencies.get_carla_module()
    if not controller_dependencies.get_ego_vehicle() or carla_module is None:
        return {"ok": False, "error": "请先生成被测车辆"}
    try:
        result = controller_dependencies.ego_vehicle_control_service.apply_manual_ego_vehicle_control(
            ManualEgoVehicleControlCommand(
                throttle=command.throttle,
                steer=command.steer,
                brake=command.brake,
                reverse=command.reverse,
                hand_brake=command.hand_brake,
            ),
            carla_module,
        )
        if not result.ok:
            controller_dependencies.set_last_error(result.error)
            return {"ok": False, "error": result.error}
        controller_dependencies.set_last_error(None)
        return {
            "ok": True,
            "ego": controller_dependencies.build_actor_snapshot(controller_dependencies.get_ego_vehicle()),
        }
    except MutationDenied:
        raise
    except Exception as exc:
        logger.exception("被测车辆手动控制失败")
        controller_dependencies.set_last_error(str(exc))
        return {"ok": False, "error": str(exc)}


@router.post("/keyboard-control")
def control_keyboard(command: KeyboardControlRequest):
    controller_dependencies = require_ego_vehicle_controller_dependencies()
    if controller_dependencies.submit_keyboard is None:
        return {"ok": False, "error": "键盘控制未接入。"}
    try:
        return controller_dependencies.submit_keyboard(
            (command.world_id, command.ego_id, command.connected_at), command.session_id, command.seq,
            ManualEgoVehicleControlCommand(
                throttle=command.throttle, steer=command.steer, brake=command.brake,
                reverse=command.reverse, hand_brake=command.hand_brake,
            ), release=command.release,
        )
    except MutationDenied:
        raise
    except Exception:
        logger.exception("键盘控制回执失败")
        return {"ok": False, "error": "引擎未确认键盘指令，键盘控制将制动退出。"}


@router.post("/autopilot/{enabled}")
def set_ego_vehicle_autopilot(enabled: bool):
    """被测车辆自动驾驶开关接口。"""

    controller_dependencies = require_ego_vehicle_controller_dependencies()
    if not controller_dependencies.get_ego_vehicle():
        return {"ok": False, "error": "请先生成被测车辆"}
    try:
        if enabled:
            result = controller_dependencies.ego_vehicle_control_service.enable_ego_vehicle_autopilot()
        else:
            result = controller_dependencies.ego_vehicle_control_service.disable_ego_vehicle_autopilot()
        if not result.ok:
            controller_dependencies.set_last_error(result.error)
            return {"ok": False, "error": result.error}
        controller_dependencies.set_last_error(None)
        return {
            "ok": True,
            "enabled": controller_dependencies.is_ego_vehicle_autopilot_enabled(),
            "traffic_manager_port": controller_dependencies.get_traffic_manager_port(),
        }
    except MutationDenied:
        raise
    except Exception as exc:
        logger.exception("被测车辆自动驾驶设置失败")
        controller_dependencies.set_last_error(str(exc))
        return {"ok": False, "error": str(exc)}
