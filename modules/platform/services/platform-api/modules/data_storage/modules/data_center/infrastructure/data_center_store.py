"""P18 数据中心的文件 JSON 存储。

复用 P12（app/storage.py）/ P15（app/replay_store.py）/ P16
（app/management_store.py）/ P17（app/evaluation_store.py）的存储抽象思路：
协议 + JsonFile 实现、原子写（tmp + os.replace）、环境变量
AW_HIL_DATA_CENTER_DIR 覆盖数据目录
（默认 modules/platform/services/platform-api/data/data-center/）。

文件格式：{"format": "aw-hil-data-center-file", "formatVersion": 1,
"kind": "<collection>", "record": {...}}

集合（kind）：archive-policies / archives / export-jobs。导出作业的
生成文件是二进制/文本载荷，不进 JSON 记录，另存为同目录下的
<jobId>.payload（save_payload / load_payload / delete_payload）。
存储抽象保留，日后可替换为数据库后端（A22：用户 2026-12-01 决定
继续文件 JSON，不装数据库）。

选择说明（A127）：新建 data_center_store.py，不复用
management_store.py——数据中心的归档/导出作业含载荷文件与保留
期语义，与管理实体的纯记录语义不同；P17 测评 store 已有
“每域一 store”的先例。
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from modules._shared.locations import DATA_SERVICE_DIR
from typing import Protocol

logger = logging.getLogger("app.data_center_store")

DATA_CENTER_FILE_FORMAT = "aw-hil-data-center-file"
DATA_CENTER_FILE_FORMAT_VERSION = 1

DATA_CENTER_KINDS = ("archive-policies", "archives", "export-jobs")


def default_data_center_dir() -> Path:
    env = os.environ.get("AW_HIL_DATA_CENTER_DIR")
    if env:
        return Path(env)
    return DATA_SERVICE_DIR / "data" / "data-center"


class DataCenterStore(Protocol):
    """数据中心存储抽象（P12 ScenarioStorage 的同款思路）。"""

    def save(self, kind: str, record: dict) -> None: ...

    def load(self, kind: str, record_id: str) -> dict: ...

    def list(self, kind: str) -> list[dict]: ...

    def delete(self, kind: str, record_id: str) -> bool: ...

    def save_payload(self, job_id: str, content: bytes) -> None: ...

    def load_payload(self, job_id: str) -> bytes: ...

    def delete_payload(self, job_id: str) -> bool: ...


class JsonFileDataCenterStore:
    """文件 JSON 数据中心存储：每集合一个目录，每记录一个 <id>.json。"""

    def __init__(self, base_dir: str | Path | None = None):
        self.base_dir = Path(base_dir) if base_dir else default_data_center_dir()

    def _dir(self, kind: str) -> Path:
        return self.base_dir / kind

    def _path(self, kind: str, record_id: str) -> Path:
        safe = str(record_id).replace("/", "_").replace("\\", "_")
        return self._dir(kind) / f"{safe}.json"

    def _payload_path(self, job_id: str) -> Path:
        safe = str(job_id).replace("/", "_").replace("\\", "_")
        return self._dir("export-jobs") / f"{safe}.payload"

    def save(self, kind: str, record: dict) -> None:
        directory = self._dir(kind)
        directory.mkdir(parents=True, exist_ok=True)
        payload = {
            "format": DATA_CENTER_FILE_FORMAT,
            "formatVersion": DATA_CENTER_FILE_FORMAT_VERSION,
            "kind": kind,
            "record": record,
        }
        path = self._path(kind, str(record.get("id")))
        fd, tmp_name = tempfile.mkstemp(
            dir=str(directory), prefix=f"{path.stem}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
            os.replace(tmp_name, path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def load(self, kind: str, record_id: str) -> dict:
        path = self._path(kind, record_id)
        if not path.exists():
            raise FileNotFoundError(f"{kind} record not found: {record_id}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise ValueError(f"{kind} record is corrupt: {record_id}") from exc
        if not isinstance(data, dict) or data.get("format") != DATA_CENTER_FILE_FORMAT:
            raise ValueError(f"{kind} record is corrupt: {record_id}")
        record = data.get("record")
        if not isinstance(record, dict) or record.get("id") != record_id:
            raise ValueError(f"{kind} record is corrupt: {record_id}")
        return record

    def list(self, kind: str) -> list[dict]:
        directory = self._dir(kind)
        if not directory.is_dir():
            return []
        out: list[dict] = []
        for path in sorted(directory.glob("*.json")):
            try:
                out.append(self.load(kind, path.stem))
            except (FileNotFoundError, ValueError) as exc:
                # 损坏文件跳过并记日志，不破坏列表（与 P12/P15 同款）。
                logger.warning("Skipping %s file %s: %s", kind, path.name, exc)
                continue
        return out

    def delete(self, kind: str, record_id: str) -> bool:
        path = self._path(kind, record_id)
        if not path.exists():
            return False
        path.unlink()
        return True

    def save_payload(self, job_id: str, content: bytes) -> None:
        directory = self._dir("export-jobs")
        directory.mkdir(parents=True, exist_ok=True)
        path = self._payload_path(job_id)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(directory), prefix=f"{path.stem}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(content)
            os.replace(tmp_name, path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def load_payload(self, job_id: str) -> bytes:
        path = self._payload_path(job_id)
        if not path.exists():
            raise FileNotFoundError(f"export payload not found: {job_id}")
        return path.read_bytes()

    def delete_payload(self, job_id: str) -> bool:
        path = self._payload_path(job_id)
        if not path.exists():
            return False
        path.unlink()
        return True

    def file_size(self, kind: str, record_id: str) -> int | None:
        """记录文件的实测字节数（清理汇总用；不存在/读不到为 None）。"""
        try:
            return self._path(kind, record_id).stat().st_size
        except OSError:
            return None


def make_data_center_store(base_dir: str | Path | None = None) -> JsonFileDataCenterStore:
    return JsonFileDataCenterStore(base_dir)
