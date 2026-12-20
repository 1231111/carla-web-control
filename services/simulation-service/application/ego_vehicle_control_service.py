from __future__ import annotations

import logging
from functools import wraps
from typing import Any, Callable

from domain.simulation_entity.models import ManualEgoVehicleControlCommand
from shared.result import AppResult


logger = logging.getLogger("aistar.backend.ego_vehicle_control_service")


def _guarded(method):
    @wraps(method)
    def guarded(self, *args, **kwargs):
        with self._mutation_gate.legacy():
            return method(self, *args, **kwargs)
    return guarded


class EgoVehicleControlService:
    """被测车辆控制应用服务。

    这里承载“手动控制被测车辆”和“切换被测车辆自动驾驶”的用例逻辑。
    应用服务只依赖回调和适配器，不直接依赖 FastAPI，后续可以单独测试业务流程。
    """

    def __init__(
        self,
        get_traffic_manager: Callable[[], Any | None],
        get_traffic_manager_port: Callable[[], int],
        get_ego_vehicle: Callable[[], Any | None],
        set_autopilot_state: Callable[[bool], None],
        get_autopilot_state: Callable[[], bool],
        get_emergency_stop: Callable[[], dict] | None = None,
        *, mutation_gate,
        enforce_emergency_stop: Callable[[str], Any] | None = None,
    ):
        self._get_traffic_manager = get_traffic_manager
        self._get_traffic_manager_port = get_traffic_manager_port
        self._get_ego_vehicle = get_ego_vehicle
        self._set_autopilot_state = set_autopilot_state
        self._get_autopilot_state = get_autopilot_state
        self._get_emergency_stop = get_emergency_stop or (lambda: {"active": False, "reason": ""})
        self._mutation_gate = mutation_gate
        self._enforce_emergency_stop = enforce_emergency_stop

    @_guarded
    def enable_ego_vehicle_autopilot(self) -> AppResult[dict]:
        ego_vehicle = self._get_ego_vehicle()
        if ego_vehicle is None:
            return AppResult.failure("请先生成被测车辆")
        emergency_stop = self._get_emergency_stop()
        if emergency_stop.get("active"):
            return AppResult.failure(emergency_stop.get("reason") or "安全停车已触发，请重置场景后继续")
        traffic_manager = self._get_traffic_manager()
        if traffic_manager is None:
            return AppResult.failure("Traffic Manager 不可用")
        try:
            traffic_manager_port = self._get_traffic_manager_port()
            ego_vehicle.set_autopilot(True, traffic_manager_port)
            self._set_autopilot_state(True)
            return AppResult.success({"enabled": True, "traffic_manager_port": traffic_manager_port})
        except Exception as exc:
            logger.exception("开启被测车辆自动驾驶失败")
            return AppResult.failure(str(exc))

    @_guarded
    def disable_ego_vehicle_autopilot(self) -> AppResult[dict]:
        ego_vehicle = self._get_ego_vehicle()
        if ego_vehicle is None:
            return AppResult.failure("请先生成被测车辆")
        try:
            emergency_stop = self._get_emergency_stop()
            if emergency_stop.get("active"):
                if self._enforce_emergency_stop is not None:
                    self._enforce_emergency_stop(emergency_stop.get("reason") or "安全停车已触发")
                return AppResult.failure(emergency_stop.get("reason") or "安全停车已触发，请重置场景后继续")
            if self._get_autopilot_state():
                ego_vehicle.set_autopilot(False, self._get_traffic_manager_port())
            self._set_autopilot_state(False)
            return AppResult.success({"enabled": False})
        except Exception as exc:
            logger.exception("关闭被测车辆自动驾驶失败")
            return AppResult.failure(str(exc))

    @_guarded
    def apply_manual_ego_vehicle_control(
        self,
        command: ManualEgoVehicleControlCommand,
        carla_module: Any,
    ) -> AppResult[dict]:
        """必要时先关闭自动驾驶，再应用手动控制指令。"""

        ego_vehicle = self._get_ego_vehicle()
        if ego_vehicle is None:
            return AppResult.failure("请先生成被测车辆")
        emergency_stop = self._get_emergency_stop()
        if emergency_stop.get("active") and not self._mutation_gate.manual_collision_override():
            if self._enforce_emergency_stop is not None:
                self._enforce_emergency_stop(emergency_stop.get("reason") or "安全停车已触发")
            return AppResult.failure(emergency_stop.get("reason") or "安全停车已触发，请重置场景后继续")
        try:
            if self._get_autopilot_state():
                ego_vehicle.set_autopilot(False, self._get_traffic_manager_port())
                self._set_autopilot_state(False)
            carla_control = carla_module.VehicleControl(
                throttle=command.throttle,
                steer=command.steer,
                brake=command.brake,
                reverse=command.reverse,
                hand_brake=command.hand_brake,
            )
            ego_vehicle.apply_control(carla_control)
            return AppResult.success({"ego_vehicle": ego_vehicle})
        except Exception as exc:
            logger.exception("应用被测车辆手动控制失败")
            return AppResult.failure(str(exc))
