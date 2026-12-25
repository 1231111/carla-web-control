"""P16 管理业务的文件 JSON 存储。

复用 P12（app/storage.py）与 P15（app/replay_store.py）的存储抽象思路：
每实体一个目录，每条记录一个 JSON 文件，原子写（tmp + os.replace），
环境变量 AW_HIL_MANAGEMENT_DIR 覆盖数据目录
（默认 modules/platform/services/platform-api/data/management/）。

文件格式：{"format": "aw-hil-management-file", "formatVersion": 1,
"kind": "<collection>", "record": {...}}

集合（kind）：projects / resources / algorithms / test-plans /
test-tasks / users / audit-logs。存储抽象保留，日后可替换为数据库
后端（A22：用户 2026-12-01 决定继续文件 JSON，不装数据库）。
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from modules._shared.locations import DATA_SERVICE_DIR
from typing import Any, Protocol

logger = logging.getLogger("app.management_store")


class ManagementPublicationUnknown(OSError):
    """A record was published but the final local cleanup was not confirmed."""

MANAGEMENT_FILE_FORMAT = "aw-hil-management-file"
MANAGEMENT_FILE_FORMAT_VERSION = 1

MANAGEMENT_KINDS = (
    "projects", "resources", "algorithms", "test-plans",
    "test-tasks", "users", "audit-logs",
    "requirements", "defects", "acceptances",
)


def default_management_dir() -> Path:
    env = os.environ.get("AW_HIL_MANAGEMENT_DIR")
    if env:
        return Path(env)
    return DATA_SERVICE_DIR / "data" / "management"


class ManagementStore(Protocol):
    """管理实体存储抽象（P12 ScenarioStorage 的同款思路）。"""

    def save(self, kind: str, record: dict, *, must_not_exist: bool = False) -> None: ...

    def load(self, kind: str, record_id: str) -> dict: ...

    def list(self, kind: str) -> list[dict]: ...

    def delete(self, kind: str, record_id: str) -> bool: ...


class JsonFileManagementStore:
    """文件 JSON 管理存储：每集合一个目录，每记录一个 <id>.json。"""

    def __init__(self, base_dir: str | Path | None = None):
        self.base_dir = Path(base_dir) if base_dir else default_management_dir()

    def _dir(self, kind: str) -> Path:
        return self.base_dir / kind

    def _path(self, kind: str, record_id: str) -> Path:
        safe = str(record_id).replace("/", "_").replace("\\", "_")
        return self._dir(kind) / f"{safe}.json"

    def save(self, kind: str, record: dict, *, must_not_exist: bool = False) -> None:
        directory = self._dir(kind)
        directory.mkdir(parents=True, exist_ok=True)
        payload = {
            "format": MANAGEMENT_FILE_FORMAT,
            "formatVersion": MANAGEMENT_FILE_FORMAT_VERSION,
            "kind": kind,
            "record": record,
        }
        path = self._path(kind, str(record.get("id")))
        fd, tmp_name = tempfile.mkstemp(
            dir=str(directory), prefix=f"{path.stem}.", suffix=".tmp")
        published = False
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
                fh.flush()
                os.fsync(fh.fileno())
            if must_not_exist:
                # Publish without replacing even a corrupt/reserved identity.
                os.link(tmp_name, path)
                published = True
                os.unlink(tmp_name)
            else:
                os.replace(tmp_name, path)
        except BaseException as exc:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            if published and isinstance(exc, Exception):
                raise ManagementPublicationUnknown("record published; cleanup result unknown") from exc
            raise

    def load(self, kind: str, record_id: str) -> dict:
        path = self._path(kind, record_id)
        if not path.exists():
            raise FileNotFoundError(f"{kind} record not found: {record_id}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise ValueError(f"{kind} record is corrupt: {record_id}") from exc
        if not isinstance(data, dict) or data.get("format") != MANAGEMENT_FILE_FORMAT:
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


def make_management_store(base_dir: str | Path | None = None) -> JsonFileManagementStore:
    return JsonFileManagementStore(base_dir)
