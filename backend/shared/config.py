from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CarlaSettings:
    """CARLA 基础设施配置，供各类适配器共享。

    领域层不直接读取环境变量，端口和路径统一收口到这里，排查配置问题时不用到处找。
    """

    root: Path
    host: str
    rpc_port: int
    traffic_manager_port: int
    executable: Path
    server_args: tuple[str, ...]


def load_carla_settings() -> CarlaSettings:
    root = Path(os.environ.get("CARLA_ROOT", r"D:\CARLA\CARLA_0.9.16")).resolve()
    rpc_port = int(os.environ.get("CARLA_PORT", "2000"))
    traffic_manager_port = int(os.environ.get("CARLA_TM_PORT", "8100"))
    if not 1 <= traffic_manager_port <= 65535 or traffic_manager_port in {8000, 8001}:
        raise ValueError("CARLA_TM_PORT must be a valid port other than platform 8000 and gateway 8001")
    return CarlaSettings(
        root=root,
        host=os.environ.get("CARLA_HOST", "127.0.0.1"),
        rpc_port=rpc_port,
        traffic_manager_port=traffic_manager_port,
        executable=root / "CarlaUE4.exe",
        server_args=(
            "-quality-level=Low",
            f"-carla-rpc-port={rpc_port}",
            "-RenderOffScreen",
            "-nosound",
            "-benchmark",
            "-fps=30",
            "-ResX=640",
            "-ResY=360",
        ),
    )
