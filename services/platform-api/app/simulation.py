"""Shared native CARLA engine contract constants.

The in-process Demo adapter and synthetic simulation were removed. The
management service observes and controls the native CARLA gateway instead.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

DT = 0.05
WEATHERS = {"clear", "cloudy", "rain", "snow", "fog", "dust", "night", "dawn", "dusk"}
TIMES_OF_DAY = {"day", "night", "dawn", "dusk", "morning", "afternoon", "evening"}
CONTROL_MODES = {"Autonomous", "Local", "Remote", "Stop"}
CARLA_CAPABILITIES = {"camera": False, "lidar": False, "radar": False,
                      "sync": False, "step": False, "friction": False,
                      "weather": False, "carla": False, "available": False,
                      "reason": "CARLA not connected"}
CARLA_UNAVAILABLE = "CARLA gateway is not connected"


class SimulatorAdapter(ABC):
    """Native engine contract retained for the CARLA adapter."""

    @abstractmethod
    async def get_status(self): ...

    @abstractmethod
    async def connect(self, config): ...

    @abstractmethod
    async def disconnect(self): ...

    @abstractmethod
    async def get_capabilities(self): ...

    @abstractmethod
    async def load_map(self, map_id): ...

    @abstractmethod
    async def load_scenario(self, scenario): ...

    @abstractmethod
    async def spawn_actor(self, config): ...

    @abstractmethod
    async def destroy_actor(self, actor_id): ...

    @abstractmethod
    async def set_environment(self, config): ...

    @abstractmethod
    async def start_run(self, config): ...

    async def pause_run(self): ...

    @abstractmethod
    async def resume_run(self): ...

    @abstractmethod
    async def stop_run(self): ...

    @abstractmethod
    async def step(self): ...

    @abstractmethod
    async def apply_vehicle_control(self, control): ...

    @abstractmethod
    async def subscribe_state(self, callback): ...

    @abstractmethod
    async def subscribe_sensor(self, sensor_id, callback): ...
