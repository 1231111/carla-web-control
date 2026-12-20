from __future__ import annotations

import json
import os
import sys
import sysconfig
from dataclasses import dataclass
from pathlib import Path


PACKAGE_1_0 = "Carla-1.0-Win64-Shipping"
DEFAULT_CARLA_ROOT = rf"U:\tool\{PACKAGE_1_0}"
CARLA_VERSIONS = ("1.0", "0.9")
# 1.0（Unreal Engine 5）把引擎改名成 CarlaUnreal.exe，0.9.x（UE4）是 CarlaUE4.exe。
ENGINE_NAMES = ("CarlaUnreal.exe", "CarlaUE4.exe")
# UE5 包的目录形如 Carla-1.0-Win64-Shipping，UE4 包叫 WindowsNoEditor。
SHIPPING_DIR_SUFFIX = "-Shipping"
LEGACY_PACKAGE_DIR = "WindowsNoEditor"


def require_carla_version(client, family: str | None = None) -> str:
    """Check the small version RPC before decoding release-specific world data."""
    sdk = client.get_client_version()
    server = client.get_server_version()
    if (not isinstance(sdk, str) or not sdk or server != sdk or
            (family and sdk != family and not sdk.startswith((family + ".", family + "-")))):
        raise ValueError(f"CARLA SDK {sdk!r} and server {server!r} must match"
                         + (f" the selected family {family}" if family else "")
                         + ". Run start_all.bat to select the matching gateway.")
    return sdk


# 渲染档位：引擎画质级别 + 离屏窗口尺寸 + 目标帧率，都在这里定义。
# 三个启动入口（一键启动器、执行网关、后端自带启动）都从这里取参数，
# 不再各写一份，避免出现“启动器是 Epic 1280×720、后端是 Epic 640×360”
# 这种同一台机器上两种画质的情况。
#
# 注意：resolution 是引擎离屏窗口的大小，不是传感器出图分辨率；传感器
# 分辨率由相机 blueprint 的 image_size_x/image_size_y 决定（前端“视频流
# 质量”那一档）。所以这里降档只影响光影/反射/阴影的采样质量，不会让
# 感知画面变模糊。
RENDER_PROFILES: dict[str, dict[str, object]] = {
    "low": {"quality_level": "Low", "resolution": (640, 360), "fps": 30},
    "medium": {"quality_level": "Medium", "resolution": (960, 540), "fps": 30},
    "high": {"quality_level": "High", "resolution": (1280, 720), "fps": 30},
    "epic": {"quality_level": "Epic", "resolution": (1280, 720), "fps": 30},
    "cinematic": {"quality_level": "Cinematic", "resolution": (1280, 720), "fps": 30},
}
# 默认取 medium：本机 2026-12-05 的实测里，epic 档空载就占 9478/10240 MiB 显存，
# 只余 576 MiB，连上世界并创建传感器后触发 D3D12 "Out of video memory"
# （Saved/Crashes 有对应 OutOfMemory 转储）；medium 档满载稳定在 7.0-8.9 GB。
# 机器显存足够时用 --render epic 或 CARLA_RENDER_PROFILE=epic 切回。
DEFAULT_RENDER_PROFILE = "medium"
QUALITY_LEVELS = ("Low", "Medium", "High", "Epic", "Cinematic")


def package_dirs(root: Path) -> list[Path]:
    """列出可能放着引擎的目录，root 既可以指包目录本身，也可以指它的父目录。"""
    candidates = [root, root / LEGACY_PACKAGE_DIR]
    if root.is_dir():
        candidates += sorted(path for path in root.iterdir()
                             if path.is_dir() and path.name.endswith(SHIPPING_DIR_SUFFIX))
    return candidates


def resolve_carla_executable(root: Path) -> Path:
    """定位引擎可执行文件，找不到时返回目标路径供报错提示使用。

    1.0 的 Windows 包是 Carla-1.0-Win64-Shipping/CarlaUnreal.exe，0.9.x 是
    CARLA_0.9.x/WindowsNoEditor/CarlaUE4.exe。两种布局都认，升级时不用再改这份逻辑。
    """
    candidates = package_dirs(root)
    for name in ENGINE_NAMES:
        for base in candidates:
            executable = base / name
            if executable.is_file():
                return executable
    return root / ENGINE_NAMES[0]


def windows_install_candidates():
    """Probe only common package locations on fixed disks, without a recursive drive scan."""
    yield Path(DEFAULT_CARLA_ROOT)
    if os.name == "nt":
        from ctypes import windll

        for drive in os.listdrives():
            if windll.kernel32.GetDriveTypeW(drive) != 3:  # DRIVE_FIXED
                continue
            for folder in ("CARLA", "tool", "tools", ""):
                parent = Path(drive) / folder
                yield parent / PACKAGE_1_0
                yield parent / "CARLA_0.9.16"
                if folder == "CARLA":
                    yield parent


def carla_client_wheel(package: Path, version: str) -> Path | None:
    tag = f"cp{sys.version_info.major}{sys.version_info.minor}"
    platform_tag = sysconfig.get_platform().replace("-", "_")
    dist = package / "PythonAPI/carla/dist"
    for wheel in sorted(dist.glob(f"carla-*-{tag}-{tag}-{platform_tag}.whl")):
        if ".".join(wheel.name.split("-")[1].split(".")[:2]) == version:
            return wheel
    return None


def discover_carla_installations() -> dict[str, Path]:
    """Return package folders containing an engine and a matching release's Python wheel."""
    configured = [os.environ.get(k) for k in ("CARLA_ROOT_1_0", "CARLA_ROOT_0_9", "CARLA_ROOT")]
    result = {}
    candidates = [Path(p).expanduser() for p in configured if p]
    for parent in dict.fromkeys([*candidates, *windows_install_candidates()]):
        if not parent.is_dir():
            continue
        for package in package_dirs(parent):
            for family, name in zip(CARLA_VERSIONS, ENGINE_NAMES):
                if family in result or not (package / name).is_file():
                    continue
                if carla_client_wheel(package, family):
                    result[family] = package.resolve()
    return result


def selected_carla_version(state_dir: Path) -> str:
    path = state_dir / "carla-version.json"
    if not path.is_file():
        return "1.0"
    state = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(state, dict) or state.get("version") not in CARLA_VERSIONS:
        raise ValueError(f"Invalid CARLA version selection in {path}")
    return state["version"]


def resolve_carla_root(root: Path | None = None, *, version: str | None = None) -> Path:
    if root is not None:
        return resolve_carla_executable(Path(root)).parent.resolve()
    configured = os.environ.get("CARLA_ROOT")
    if configured and version is None:
        return resolve_carla_executable(Path(configured).expanduser()).parent.resolve()
    family = version or "1.0"
    if family not in CARLA_VERSIONS:
        raise ValueError(f"Unsupported CARLA version: {family}")
    override = os.environ.get("CARLA_ROOT_" + family.replace(".", "_"))
    if override:
        return resolve_carla_executable(Path(override).expanduser()).parent.resolve()
    if configured:
        custom = resolve_carla_executable(Path(configured).expanduser())
        matches = custom.name == ("CarlaUnreal.exe" if family == "1.0" else "CarlaUE4.exe")
        if matches or not custom.is_file():
            return custom.parent.resolve()
    known = discover_carla_installations()
    if family in known:
        return known[family]
    if configured:  # The launcher reports missing or mismatched packages at this path.
        return resolve_carla_executable(Path(configured).expanduser()).parent.resolve()
    return Path(DEFAULT_CARLA_ROOT if family == "1.0" else r"D:\CARLA\CARLA_0.9.16")


def canonical_quality_level(value: str) -> str:
    """把用户输入的画质级别规范成 UE5 认的写法，拼错时直接报错而不是静默降级。"""
    text = value.strip()
    for level in QUALITY_LEVELS:
        if level.lower() == text.lower():
            return level
    raise ValueError(f"quality level must be one of {', '.join(QUALITY_LEVELS)}; got {value!r}")


def parse_resolution(value: str) -> tuple[int, int]:
    """解析 1280x720 这种写法，也接受 1280*720 / 1280,720。"""
    parts = value.strip().lower().replace("*", "x").replace(",", "x").split("x")
    if len(parts) != 2:
        raise ValueError(f"resolution must look like 1280x720; got {value!r}")
    try:
        width, height = int(parts[0]), int(parts[1])
    except ValueError as exc:
        raise ValueError(f"resolution must look like 1280x720; got {value!r}") from exc
    if width < 320 or height < 240:
        raise ValueError(f"resolution must be at least 320x240; got {value!r}")
    return width, height


@dataclass(frozen=True)
class RenderProfile:
    """一次引擎启动实际使用的渲染参数。

    参数顺序就是命令行顺序：画质级别、RPC 端口、离屏/静音/benchmark 开关、
    帧率、离屏窗口尺寸。离屏渲染是为了让服务器窗口不占用额外的 GPU 绘制，
    传感器画面仍然由各相机 blueprint 独立渲染。
    """

    name: str
    quality_level: str
    width: int
    height: int
    fps: int
    offscreen: bool = True
    sound: bool = False
    benchmark: bool = True
    # 实测（2026-12-06 00:22 启动，`-log` 在参数里）：shipping 包不往 stdout 写
    # 任何东西，carla.log 仍是 0 字节；-log 唯一可见的效果是引擎自己 AllocConsole
    # 弹出一个空的 ConsoleWindowClass 窗口（标题为 exe 路径，内容全黑）。取证靠
    # Saved/Crashes 的 CrashContext.runtime-xml，所以默认关闭；需要时用
    # CARLA_ENGINE_LOG=1 手动打开。
    log: bool = False

    def engine_args(self, rpc_port: int) -> tuple[str, ...]:
        args = [f"-quality-level={self.quality_level}", f"-carla-rpc-port={rpc_port}"]
        if self.offscreen:
            args.append("-RenderOffScreen")
        if not self.sound:
            args.append("-nosound")
        if self.benchmark:
            args.append("-benchmark")
        if self.log:
            args.append("-log")
        args += [f"-fps={self.fps}", f"-ResX={self.width}", f"-ResY={self.height}"]
        return tuple(args)

    def as_dict(self) -> dict[str, object]:
        return {"profile": self.name, "quality_level": self.quality_level, "width": self.width,
                "height": self.height, "fps": self.fps, "offscreen": self.offscreen, "log": self.log}


def load_render_profile() -> RenderProfile:
    """按环境变量解析渲染档位。

    CARLA_RENDER_PROFILE  档位名（low/medium/high/epic/cinematic），默认 epic
    CARLA_QUALITY_LEVEL   单独覆盖画质级别，比如档位是 epic 但只想降到 High
    CARLA_RENDER_RES      单独覆盖离屏窗口尺寸，如 1280x720
    CARLA_RENDER_FPS      单独覆盖目标帧率
    CARLA_ENGINE_LOG      置 1/true/on 打开引擎 -log（默认关闭：该参数在 shipping
                          包上不产生日志，只会弹一个空白控制台窗口）

    分项覆盖是为了不用为了改一个分辨率而新增档位；档位仍作为一组默认值。
    """
    name = os.environ.get("CARLA_RENDER_PROFILE", DEFAULT_RENDER_PROFILE).strip().lower()
    if name not in RENDER_PROFILES:
        raise ValueError(f"CARLA_RENDER_PROFILE must be one of {', '.join(RENDER_PROFILES)}; got {name!r}")
    spec = RENDER_PROFILES[name]
    width, height = spec["resolution"]  # type: ignore[misc]
    quality_level = canonical_quality_level(str(os.environ.get("CARLA_QUALITY_LEVEL") or spec["quality_level"]))
    if os.environ.get("CARLA_RENDER_RES"):
        width, height = parse_resolution(os.environ["CARLA_RENDER_RES"])
    fps = int(os.environ.get("CARLA_RENDER_FPS") or spec["fps"])  # type: ignore[arg-type]
    if not 1 <= fps <= 240:
        raise ValueError(f"CARLA_RENDER_FPS must be within 1..240; got {fps}")
    log = os.environ.get("CARLA_ENGINE_LOG", "0").strip().lower() in {"1", "true", "on", "yes"}
    return RenderProfile(name=name, quality_level=quality_level, width=width, height=height, fps=fps, log=log)


@dataclass(frozen=True)
class CarlaSettings:
    """CARLA 基础设施配置，供各类适配器共享。

    领域层不直接读取环境变量，端口和路径统一收口到这里，排查配置问题时不用到处找。
    server_args 由 render 档位生成，是引擎启动参数的唯一来源。
    """

    root: Path
    host: str
    rpc_port: int
    traffic_manager_port: int
    executable: Path
    server_args: tuple[str, ...]
    render: RenderProfile


def load_carla_settings(root: Path | None = None) -> CarlaSettings:
    root = resolve_carla_root(root)
    rpc_port = int(os.environ.get("CARLA_PORT", "2000"))
    traffic_manager_port = int(os.environ.get("CARLA_TM_PORT", "8100"))
    if not 1 <= traffic_manager_port <= 65535 or traffic_manager_port in {8000, 8001}:
        raise ValueError("CARLA_TM_PORT must be a valid port other than platform 8000 and gateway 8001")
    render = load_render_profile()
    return CarlaSettings(
        root=root,
        host=os.environ.get("CARLA_HOST", "127.0.0.1"),
        rpc_port=rpc_port,
        traffic_manager_port=traffic_manager_port,
        executable=resolve_carla_executable(root),
        server_args=render.engine_args(rpc_port),
        render=render,
    )
