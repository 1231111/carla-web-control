"""P17 evaluation storage — file JSON (user decision A22: keep file JSON).

Same pattern as P12 (scenarios) / P15 (replays) / P16 (management):
a small Protocol + a JsonFile implementation, atomic writes (tmp +
os.replace), one file per record, data dir overridable with
AW_HIL_EVALUATION_DIR. Collections: metrics, evaluation-rules,
evaluations. The storage abstraction can be swapped for a database
backend later without touching the engine or the endpoints.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from modules._shared.locations import DATA_SERVICE_DIR
from typing import Protocol

logger = logging.getLogger("aw-hil.evaluation_store")

EVALUATION_FILE_FORMAT = "aw-hil-evaluation-file"
EVALUATION_FILE_FORMAT_VERSION = 1


def default_evaluation_dir() -> Path:
    env = os.environ.get("AW_HIL_EVALUATION_DIR")
    if env:
        return Path(env)
    return DATA_SERVICE_DIR / "app" / "data" / "evaluations"


class EvaluationStore(Protocol):
    def save(self, kind: str, record: dict) -> None: ...
    def load(self, kind: str, record_id: str) -> dict: ...
    def list(self, kind: str) -> list[dict]: ...
    def delete(self, kind: str, record_id: str) -> bool: ...


class JsonFileEvaluationStore:
    """One JSON file per record: <dir>/<kind>/<id>.json.

    File shape: {"format": ..., "formatVersion": 1, "kind": ...,
    "record": {...}}. A corrupt file is skipped in list() (logged) and
    rejected with ValueError on load() so the endpoint can answer 400.
    """

    def __init__(self, base_dir: str | Path | None = None):
        self.base_dir = Path(base_dir) if base_dir else default_evaluation_dir()

    def _dir(self, kind: str) -> Path:
        return self.base_dir / kind

    def _path(self, kind: str, record_id: str) -> Path:
        return self._dir(kind) / f"{record_id}.json"

    def save(self, kind: str, record: dict) -> None:
        directory = self._dir(kind)
        directory.mkdir(parents=True, exist_ok=True)
        payload = {
            "format": EVALUATION_FILE_FORMAT,
            "formatVersion": EVALUATION_FILE_FORMAT_VERSION,
            "kind": kind,
            "record": record,
        }
        target = self._path(kind, record["id"])
        fd, tmp = tempfile.mkstemp(
            dir=str(directory), prefix=f".{target.name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, target)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def load(self, kind: str, record_id: str) -> dict:
        path = self._path(kind, record_id)
        if not path.exists():
            raise FileNotFoundError(f"evaluation {kind} {record_id} not found")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"corrupt evaluation file {path}: {exc}") from exc
        record = data.get("record") if isinstance(data, dict) else None
        if not isinstance(record, dict) or record.get("id") != record_id:
            raise ValueError(f"corrupt evaluation file {path}: id mismatch")
        return record

    def list(self, kind: str) -> list[dict]:
        directory = self._dir(kind)
        if not directory.exists():
            return []
        out: list[dict] = []
        for path in sorted(directory.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                logger.warning("evaluation store: skip corrupt file %s: %s",
                               path, exc)
                continue
            record = data.get("record") if isinstance(data, dict) else None
            if isinstance(record, dict) and record.get("id"):
                out.append(record)
            else:
                logger.warning("evaluation store: skip malformed file %s", path)
        return out

    def delete(self, kind: str, record_id: str) -> bool:
        path = self._path(kind, record_id)
        if not path.exists():
            return False
        path.unlink()
        return True


def make_evaluation_store(base_dir: str | Path | None = None) -> JsonFileEvaluationStore:
    return JsonFileEvaluationStore(base_dir)
