"""P15 回放记录的文件 JSON 存储。

复用 P12 的存储抽象思路（JsonFileScenarioStorage）：每 Run 一个文件，
原子写（tmp + os.replace），目录 modules/platform/services/platform-api/data/replays/，
环境变量 AW_HIL_REPLAY_DIR 可覆盖。

文件格式：{"format": "aw-hil-replay-file", "formatVersion": 1, "record": {...}}
record 即 ReplayRecord（runId/scenarioId/version/snapshotHash/sampleRateHz/
frames/events/gaps/createdAt 等）。
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from modules._shared.locations import DATA_SERVICE_DIR
from tempfile import NamedTemporaryFile
from typing import Any, Protocol

from modules.simulation.api.ports import checkpoint_timing
from modules.platform.modules.tasks.contracts import simulation_snapshot
from modules.simulation.api.ports import dynamics_evidence as _port_simulation_dynamics_evidence
validate_replay_dynamics = _port_simulation_dynamics_evidence.validate_replay_dynamics
from modules.simulation.api.ports import sensor_fault_evidence as _port_simulation_sensor_fault_evidence
fault_coverage = _port_simulation_sensor_fault_evidence.fault_coverage
from modules.simulation.api.ports import run_traffic as _port_simulation_run_traffic
traffic_coverage = _port_simulation_run_traffic.traffic_coverage

logger = logging.getLogger("app.replay_store")

from modules.data_storage.modules.replay.contracts.storage import REPLAY_FILE_FORMAT, REPLAY_FILE_FORMAT_VERSION, ReplayStore

# P15：回放列表只读记录头，不读帧数组时仍需解析整个 JSON（单文件上限
# 约 3 MB，列表规模可控），故 list() 直接 load 全记录后取摘要字段。


def default_replay_dir() -> Path:
    env = os.environ.get("AW_HIL_REPLAY_DIR")
    if env:
        return Path(env)
    return DATA_SERVICE_DIR / "data" / "replays"




def replay_summary(record: dict) -> dict:
    """从完整记录抽取列表摘要（不含 frames/events，体积小）。"""
    result = {
        "runId": record.get("runId"),
        "recordId": record.get("recordId"),
        "scenarioId": record.get("scenarioId"),
        "scenarioName": record.get("scenarioName"),
        "version": record.get("version"),
        "engine": record.get("engine"),
        "terminalState": record.get("terminalState"),
        "terminalReason": record.get("terminalReason"),
        "sampleRateHz": record.get("sampleRateHz"),
        "frameCount": len(record.get("frames") or []),
        "durationSec": record.get("durationSec"),
        "truncated": bool(record.get("truncated")),
        "gapCount": len(record.get("gaps") or []),
        # P18（additive）：事件数，供数据中心编目 Event 类别计数；
        # list() 本来就全量加载记录，不新增 IO。
        "eventCount": len(record.get("events") or []),
        "createdAt": record.get("createdAt"),
    }
    if record.get("recording") is not None:
        result["recording"] = record["recording"]
        if "simulationSnapshotHash" in record["recording"]:
            result["simulationSnapshotHash"] = record["recording"]["simulationSnapshotHash"]
    return result


def write_replay_json(path: Path, payload: dict, *, max_bytes: int | None = None,
                      create_parent: bool = True) -> None:
    """Commit one bounded checkpoint or stream a full replay atomically."""
    encoded = None
    if max_bytes is not None:
        # Avoid json.dump's per-token writes on the synchronous Run path.
        encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) > max_bytes:
            raise ValueError("CARLA replay evidence exceeds the storage limit")
    checkpoint_timing.mark("encode")
    if create_parent and not path.parent.is_dir():
        path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with NamedTemporaryFile(mode="wb" if encoded is not None else "w",
                                encoding=None if encoded is not None else "utf-8", dir=path.parent,
                                prefix=f".{path.name}.", suffix=".tmp", delete=False) as out:
            tmp = Path(out.name)
            checkpoint_timing.mark("openTemp")
            if encoded is not None:
                out.write(encoded)
            else:
                # Stream directly to the underlying text file. json.dump
                # calls write for every token in a full replay.
                json.dump(payload, out.file, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            out.flush()
            checkpoint_timing.mark("writeFlush")
            os.fsync(out.fileno())
            checkpoint_timing.mark("fileSync")
        checkpoint_timing.mark("closeTemp")
        os.replace(tmp, path)
        checkpoint_timing.mark("replace")
        tmp = None
        if os.name != "nt":
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
            checkpoint_timing.mark("directorySync")
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


class JsonFileReplayStore:
    """文件 JSON 回放存储：每 Run 一个 <runId>.json。"""

    def __init__(self, directory: str | Path | None = None):
        self.directory = Path(directory) if directory else default_replay_dir()

    def _path(self, run_id: str) -> Path:
        safe = run_id.replace("/", "_").replace("\\", "_")
        return self.directory / f"{safe}.json"

    def revision(self, run_id: str) -> tuple[int, ...]:
        """Invalidate cached task summaries when an archive changes or disappears."""
        info = self._path(run_id).stat()
        return info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size

    def save(self, record: dict) -> None:
        simulation_snapshot.verify_replay(record)
        validate_replay_dynamics(record)
        fault_coverage(record)
        traffic_coverage(record)
        payload = {
            "format": REPLAY_FILE_FORMAT,
            "formatVersion": REPLAY_FILE_FORMAT_VERSION,
            "record": record,
        }
        path = self._path(str(record.get("runId")))
        write_replay_json(path, payload)

    def load(self, run_id: str) -> dict:
        path = self._path(run_id)
        if not path.exists():
            raise FileNotFoundError(f"replay record not found: {run_id}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise ValueError(f"replay record is corrupt: {run_id}") from exc
        if not isinstance(data, dict) or data.get("format") != REPLAY_FILE_FORMAT:
            raise ValueError(f"replay record is corrupt: {run_id}")
        record = data.get("record")
        if not isinstance(record, dict) or record.get("runId") != run_id:
            raise ValueError(f"replay record is corrupt: {run_id}")
        simulation_snapshot.verify_replay(record)
        validate_replay_dynamics(record)
        fault_coverage(record)
        traffic_coverage(record)
        return record

    def list(self) -> list[dict]:
        if not self.directory.exists():
            return []
        summaries: list[dict] = []
        for path in sorted(self.directory.glob("*.json")):
            try:
                record = self.load(path.stem)
            except (FileNotFoundError, ValueError) as exc:
                # 损坏文件跳过并记日志，不破坏列表（与 P12 场景存储同款）。
                logger.warning("Skipping replay file %s: %s", path.name, exc)
                continue
            summaries.append(replay_summary(record))
        summaries.sort(key=lambda s: s.get("createdAt") or "", reverse=True)
        return summaries

    def delete(self, run_id: str) -> bool:
        path = self._path(run_id)
        if not path.exists():
            return False
        path.unlink()
        return True


def make_replay_store(directory: str | Path | None = None) -> JsonFileReplayStore:
    return JsonFileReplayStore(directory)
