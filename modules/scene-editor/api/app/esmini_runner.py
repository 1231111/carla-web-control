"""Fail-closed, bounded esmini 3.9.0 runner.

The scene service owns no esmini binary.  Operators install the official,
locked Windows archive outside the checkout, then provide ESMINI_BIN and an
independently recorded ESMINI_BIN_SHA256 until the executable digest is added
to the lock after that exact package has been received.  No path or command
from an XOSC request is executed.
"""
from __future__ import annotations

import hashlib
import csv
import io
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
from functools import wraps
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
LOCK_PATH = ROOT / "tools" / "esmini" / "authoring-3.9.0.lock.json"
MAX_XOSC_BYTES = 4 * 1024 * 1024
MAX_XODR_BYTES = 2 * 1024 * 1024
MAX_OUTPUT_BYTES = 2 * 1024 * 1024
MAX_CSV_BYTES = 16 * 1024 * 1024
MAX_DURATION_S = 3600.0
DEFAULT_TIMEOUT_S = 10.0
_SLOT = threading.BoundedSemaphore(2)


class EsminiError(RuntimeError):
    pass


class EsminiUnavailable(EsminiError):
    pass


class EsminiCancelled(EsminiError):
    pass


class EsminiTimeout(EsminiError):
    pass


def _admitted(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if not _SLOT.acquire(blocking=False):
            raise EsminiUnavailable("esmini 校验执行槽已满")
        try:
            return function(*args, **kwargs)
        finally:
            _SLOT.release()
    return wrapper


def _lock() -> dict:
    try:
        value = json.loads(LOCK_PATH.read_text(encoding="utf8"))
    except (OSError, ValueError) as exc:
        raise EsminiUnavailable("esmini 版本锁不可读") from exc
    if (value.get("version") != "3.9.0" or value.get("build") != "6434"
            or value.get("tag") != "v3.9.0" or value.get("license") != "MPL-2.0"
            or not value.get("archiveSha256")):
        raise EsminiUnavailable("esmini 版本锁不完整")
    return value


def _executable(path: str | os.PathLike[str] | None) -> Path:
    value = str(path or os.environ.get("SCENE_EDITOR_AUTHORING_ESMINI_BIN",
                                       os.environ.get("ESMINI_BIN", ""))).strip()
    if not value:
        raise EsminiUnavailable("SCENE_EDITOR_AUTHORING_ESMINI_BIN 未配置，制作导出 esmini 3.9.0 未接入")
    executable = Path(value)
    if not executable.is_absolute() or executable.is_symlink() or not executable.is_file():
        raise EsminiUnavailable("ESMINI_BIN 必须是存在的绝对可执行文件，不能是链接")
    if any(part.is_symlink() or getattr(part, "is_junction", lambda: False)()
           for part in (executable, *executable.parents)):
        raise EsminiUnavailable("ESMINI_BIN 路径不能经过符号链接或连接点")
    return executable.resolve()


def _digest(path: Path) -> str:
    try:
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    except OSError as exc:
        raise EsminiUnavailable("esmini 可执行文件不可读") from exc


def _environment(root: Path) -> dict:
    # Do not inherit esmini/OSG/plugin or scenario configuration variables.
    # The exact binary receives only OS essentials and its private temp path.
    values = {key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ}
    values.update({"TEMP": str(root), "TMP": str(root), "TMPDIR": str(root)})
    return values


def _expected_digest(lock: dict) -> str:
    expected = lock.get("executableSha256") or os.environ.get("ESMINI_BIN_SHA256", "")
    if not isinstance(expected, str) or len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected.lower()):
        raise EsminiUnavailable("esmini 可执行文件摘要尚未锁定；请设置 ESMINI_BIN_SHA256 后再接入")
    return expected.lower()

def _runtime_files(executable: Path, lock: dict):
    for name, expected in (lock.get("runtimeFiles") or {}).items():
        if name.replace("\\", "/").endswith("/esmini.exe") or name == executable.name:
            continue
        path = executable.parent / Path(name).name
        if path.is_symlink() or not path.is_file() or _digest(path) != expected.lower():
            raise EsminiUnavailable(f"esmini 运行库 {name} 缺失或摘要不符")


def _call(executable: Path, args: list[str], timeout: float) -> str:
    with tempfile.TemporaryDirectory(prefix="aw-hil-esmini-probe-") as directory:
        root = Path(directory); log_path = root / "probe.log"; process = None
        try:
            with log_path.open("wb") as log:
                process = subprocess.Popen([str(executable), *args], stdout=log, stderr=subprocess.STDOUT,
                                           cwd=root, env=_environment(root), start_new_session=os.name != "nt")
                deadline = time.monotonic() + timeout
                while process.poll() is None:
                    if time.monotonic() >= deadline or log_path.stat().st_size > MAX_OUTPUT_BYTES:
                        _stop(process)
                        raise EsminiUnavailable(f"esmini {' '.join(args)} 探测超时或输出超限")
                    time.sleep(.01)
            if process.returncode not in (0, -1, 4294967295):
                raise EsminiUnavailable(f"esmini {' '.join(args)} 被拒绝（退出码 {process.returncode}）")
            if log_path.stat().st_size > MAX_OUTPUT_BYTES:
                raise EsminiUnavailable("esmini 探测输出超过上限")
            return log_path.read_bytes().decode("utf8", "replace")
        except (OSError, subprocess.TimeoutExpired) as exc:
            if process and process.poll() is None:
                _stop(process)
            raise EsminiUnavailable(f"esmini {' '.join(args)} 未完成") from exc


def probe(path: str | os.PathLike[str] | None = None, *, timeout_s: float = 3.0) -> dict:
    """Verify the exact binary and its real CLI before any scenario run."""
    lock = _lock()
    executable = _executable(path)
    expected = _expected_digest(lock)
    actual = _digest(executable)
    if actual != expected:
        raise EsminiUnavailable("esmini 可执行文件摘要与锁定摘要不一致")
    _runtime_files(executable, lock)
    if not math.isfinite(timeout_s) or not 0 < timeout_s <= 10:
        raise ValueError("esmini 探测时限须大于零且不超过 10 秒")
    version = _call(executable, ["--version"], timeout_s / 2)
    help_text = _call(executable, ["--help"], timeout_s / 2)
    required = ("--osc", "--headless", "--fixed_timestep")
    required = (*required, "--csv_logger", "--logfile_path")
    if f"GIT TAG: v{lock['version']}" not in version or f"BUILD VERSION: {lock['build']}" not in version or any(flag not in help_text for flag in required):
        raise EsminiUnavailable("esmini 版本或 headless/OSC 命令参数与锁定能力不符")
    return {"status": "ready", "version": lock["version"], "build": lock["build"],
            "license": lock["license"], "sha256": actual, "executable": str(executable),
            "archiveSha256": lock["archiveSha256"]}


def _validate_xml(xosc: bytes, road: bytes, duration_s: float):
    """The runner only accepts its own two fixed files, never scripts or catalogs."""
    documents = []
    for raw, root_tag in ((xosc, "OpenSCENARIO"), (road, "OpenDRIVE")):
        if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
            raise ValueError("校验原件不接受 DTD 或实体")
        try:
            document = ET.fromstring(raw)
        except ET.ParseError as exc:
            raise ValueError("校验原件不是有效 XML") from exc
        if document.tag != root_tag:
            raise ValueError("校验原件根节点与标准不符")
        for node in document.iter():
            if node.tag in ("CustomCommandAction", "UserDefinedAction", "CatalogReference", "Controller", "Include"):
                raise ValueError("独立校验不接受自定义命令、外部控制器或目录引用")
            for key, value in node.attrib.items():
                if key.lower() in ("filepath", "file", "filename", "model3d"):
                    if not (node.tag == "LogicFile" and key == "filepath" and value == "road.xodr"
                            or node.tag == "SceneGraphFile" and key == "filepath" and value == ""):
                        raise ValueError("独立校验只接受固定的 road.xodr 道路文件")
        documents.append(document)
    scenario = documents[0]
    logic = scenario.findall("./RoadNetwork/LogicFile")
    if len(logic) != 1 or logic[0].get("filepath") != "road.xodr":
        raise ValueError("场景必须绑定本次固定的 road.xodr 原件")
    stops = scenario.findall("./Storyboard/StopTrigger/ConditionGroup/Condition/ByValueCondition/SimulationTimeCondition")
    if len(stops) != 1 or stops[0].get("rule") not in ("greaterThan", "greaterOrEqual", "equalTo"):
        raise ValueError("场景缺少唯一的完整时长停止条件")
    try:
        stop = float(stops[0].get("value", ""))
    except ValueError as exc:
        raise ValueError("场景停止时钟无效") from exc
    if not math.isfinite(stop) or abs(stop - duration_s) > 1e-9:
        raise ValueError("校验时长必须等于场景完整停止时长，不能截短验证")
    entities = [item.get("name") for item in scenario.findall("./Entities/ScenarioObject")]
    if not entities or any(not isinstance(name, str) or not name for name in entities) or len(set(entities)) != len(entities):
        raise ValueError("场景实体名称缺失或重复")
    return entities

def _csv_evidence(path: Path, entities: list[str], duration_s: float):
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= MAX_CSV_BYTES:
        raise EsminiError("esmini 未生成有界逐帧 CSV")
    raw = path.read_bytes(); lines = raw.decode("utf8", "replace").splitlines()
    header_index = next((i for i, line in enumerate(lines) if line.startswith("Index [-],")), None)
    if header_index is None: raise EsminiError("esmini CSV 缺少逐帧表头")
    table = list(csv.reader(lines[header_index:])); headers = [value.strip() for value in table[0]]
    timestamp = headers.index("TimeStamp [s]") if "TimeStamp [s]" in headers else -1
    if timestamp < 0: raise EsminiError("esmini CSV 缺少仿真时钟列")
    columns = {}
    for index, header in enumerate(headers):
        if header.endswith(" Entity_Name [-]"):
            columns[header.split(" ", 1)[0].lstrip("#")] = {"name": index}
        elif header.startswith("#") and " " in header:
            number, field = header.split(" ", 1); columns.setdefault(number.lstrip("#"), {})[field] = index
    rows = []
    for values in table[1:]:
        if len(values) <= timestamp or not values[timestamp].strip(): continue
        try: clock = float(values[timestamp])
        except ValueError as exc: raise EsminiError("esmini CSV 时钟列无效") from exc
        if not math.isfinite(clock): raise EsminiError("esmini CSV 时钟含非有限值")
        if rows and abs(clock - rows[-1][0] - .01) > 1e-6:
            raise EsminiError("esmini CSV 时钟不连续或偏离固定时间步长")
        rows.append((clock, values))
    if not rows or abs(rows[0][0]) > 1e-9:
        raise EsminiError("esmini CSV 未从初始时钟开始")
    by_name = {}
    for indices in columns.values():
        ni = indices.get("name")
        if ni is None or not rows or ni >= len(rows[0][1]): continue
        name = rows[0][1][ni].strip(); samples = []
        for clock, values in rows:
            if ni >= len(values) or values[ni].strip() != name:
                raise EsminiError("esmini CSV 存在缺帧或实体身份变化")
            sample = {"time": clock}
            for key, field in (("speedMps", "Current_Speed [m/s]"), ("x", "World_Position_X [m]"), ("y", "World_Position_Y [m]"), ("z", "World_Position_Z [m]"), ("headingRad", "World_Heading_Angle [rad]")):
                idx = indices.get(field)
                if idx is None or idx >= len(values): raise EsminiError(f"esmini CSV 缺少 {name} 的 {field} 列")
                try: sample[key] = float(values[idx])
                except ValueError as exc: raise EsminiError("esmini CSV 位置或速度无效") from exc
                if not math.isfinite(sample[key]): raise EsminiError("esmini CSV 位置或速度含非有限值")
            samples.append(sample)
        if len(samples) < 2 or samples[-1]["time"] + 1e-9 < duration_s:
            raise EsminiError("esmini CSV 实体缺少完整时钟及至少两帧位置证据")
        if name in by_name: raise EsminiError("esmini CSV 实体列重复")
        by_name[name] = samples
    if set(by_name) != set(entities): raise EsminiError("esmini CSV 实体集合与 XOSC 不一致")
    end = max(sample[-1]["time"] for sample in by_name.values())
    if end + 1e-9 < duration_s: raise EsminiError("esmini CSV 未覆盖完整场景时长")
    return {"simEndTime": end, "rowCount": sum(len(v) for v in by_name.values()),
            "entities": {name: {"rowCount": len(v), "first": v[0], "last": v[-1]} for name, v in by_name.items()},
            "csvSha256": hashlib.sha256(raw).hexdigest(), "csvBytes": len(raw),
            "csvText": raw.decode("utf8", "strict")}


def _stop(process):
    """Stop the owned process tree before a private job directory is removed."""
    if process.poll() is not None:
        return
    try:
        if os.name == "nt":
            result = subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    timeout=3, check=False)
            if result.returncode and process.poll() is None:
                process.kill()
        else:
            import signal
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=3)


def _write(root: Path, name: str, content: bytes, limit: int) -> Path:
    if not isinstance(content, (bytes, bytearray)) or not 0 < len(content) <= limit:
        raise ValueError(f"{name} 原件为空或超过 {limit} 字节")
    path = root / name
    path.write_bytes(content)
    return path


@_admitted
def run(path: str | os.PathLike[str] | None, xosc: bytes, road: bytes, duration_s: float,
        *, cancelled: threading.Event | None = None, timeout_s: float = DEFAULT_TIMEOUT_S) -> dict:
    """Run one fixed-duration scenario in a private directory.

    The XOSC and XODR are written under fixed names, and only the validated
    executable is launched.  esmini's own StopTrigger controls scenario end;
    the watchdog additionally bounds wall time and output.
    """
    if type(duration_s) not in (int, float) or not math.isfinite(duration_s) or not 0 < duration_s <= MAX_DURATION_S:
        raise ValueError("场景时长须为有限正数且不超过 3600 秒")
    if type(timeout_s) not in (int, float) or not math.isfinite(timeout_s) or not 0 < timeout_s <= MAX_DURATION_S:
        raise ValueError("esmini 超时须为有限正数且不超过 3600 秒")
    if not isinstance(xosc, (bytes, bytearray)) or not 0 < len(xosc) <= MAX_XOSC_BYTES:
        raise ValueError("scene.xosc 原件为空或超过 4 MiB")
    if not isinstance(road, (bytes, bytearray)) or not 0 < len(road) <= MAX_XODR_BYTES:
        raise ValueError("road.xodr 原件为空或超过 2 MiB")
    cancelled = cancelled or threading.Event()
    if cancelled.is_set():
        raise EsminiCancelled("esmini 运行已取消")
    entities = _validate_xml(xosc, road, duration_s)
    started = time.monotonic()
    identity = probe(path, timeout_s=min(3.0, timeout_s))
    process: subprocess.Popen[str] | None = None
    with tempfile.TemporaryDirectory(prefix="aw-hil-esmini-") as directory:
        root = Path(directory).resolve()
        xosc_path = _write(root, "scene.xosc", xosc, MAX_XOSC_BYTES)
        xodr_path = _write(root, "road.xodr", road, MAX_XODR_BYTES)
        # The XOSC contract uses the fixed road.xodr basename.  Do not accept
        # a request-provided command, cwd, or output path.
        try:
            if cancelled.is_set():
                raise EsminiCancelled("esmini 运行已取消")
            log_path = root / "esmini.log"
            with log_path.open("wb") as log:
                process = subprocess.Popen(
                    [identity["executable"], "--headless", "--osc", str(xosc_path),
                     "--fixed_timestep", "0.01", "--csv_logger", "trajectory.csv", "--logfile_path", "engine.txt"],
                    cwd=root, env=_environment(root), stdout=log, stderr=subprocess.STDOUT,
                    start_new_session=os.name != "nt",
                )
                deadline = started + timeout_s
                while process.poll() is None:
                    if cancelled.is_set():
                        _stop(process)
                        raise EsminiCancelled("esmini 运行已取消")
                    if time.monotonic() >= deadline:
                        _stop(process)
                        raise EsminiTimeout("esmini 运行超时，未确认结果")
                    if log_path.stat().st_size > MAX_OUTPUT_BYTES:
                        _stop(process)
                        raise EsminiError("esmini 输出超过 2 MiB，已停止")
                    csv_path, engine_path = root / "trajectory.csv", root / "engine.txt"
                    if (csv_path.exists() and csv_path.stat().st_size > MAX_CSV_BYTES
                            or engine_path.exists() and engine_path.stat().st_size > MAX_OUTPUT_BYTES):
                        _stop(process)
                        raise EsminiError("esmini 逐帧轨迹或引擎日志超出上限")
                    time.sleep(.01)
                log.flush()
            if log_path.stat().st_size > MAX_OUTPUT_BYTES:
                raise EsminiError("esmini 输出超过 2 MiB，未确认结果")
            output = log_path.read_bytes()[-MAX_OUTPUT_BYTES:].decode("utf8", "replace")
            elapsed = time.monotonic() - started
            if process.returncode != 0:
                return {"status": "failed", "passed": False, "processSucceeded": False,
                    "detail": "esmini 退出码非零",
                    "exitCode": process.returncode, "durationS": duration_s, "elapsedS": elapsed,
                    "version": identity["version"], "toolSha256": identity["sha256"],
                    "xoscSha256": hashlib.sha256(xosc).hexdigest(), "xodrSha256": hashlib.sha256(road).hexdigest(),
                    "stdoutTail": output[-4096:]}
            evidence = _csv_evidence(root / "trajectory.csv", entities, duration_s)
            engine = root / "engine.txt"
            if not engine.is_file() or engine.is_symlink() or engine.stat().st_size > MAX_OUTPUT_BYTES:
                raise EsminiError("esmini 缺少有界引擎日志")
            engine_raw = engine.read_bytes()
            return {"status": "passed", "passed": True, "processSucceeded": True,
                    "simEndTime": evidence["simEndTime"], "durationS": duration_s,
                    "rowCount": evidence["rowCount"], "entities": evidence["entities"],
                    "csvSha256": evidence["csvSha256"], "csvBytes": evidence["csvBytes"],
                    "csvText": evidence["csvText"], "logSha256": hashlib.sha256(engine_raw).hexdigest(), "logBytes": len(engine_raw),
                    "version": identity["version"], "toolSha256": identity["sha256"],
                    "xoscSha256": hashlib.sha256(xosc).hexdigest(), "xodrSha256": hashlib.sha256(road).hexdigest(),
                    "stdoutTail": output[-4096:]}
        except (OSError, subprocess.TimeoutExpired) as exc:
            if process and process.poll() is None: _stop(process)
            raise EsminiError("esmini 进程无法回收，结果未确认") from exc


def run_esmini(xosc: bytes, xodr: bytes, duration_s: float, *,
               cancelled: threading.Event | None = None, timeout_s: float = DEFAULT_TIMEOUT_S) -> dict:
    return run(None, xosc, xodr, duration_s, cancelled=cancelled, timeout_s=timeout_s)
