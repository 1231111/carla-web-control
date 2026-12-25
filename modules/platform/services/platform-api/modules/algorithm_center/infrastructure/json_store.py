"""Atomic JSON repository owned exclusively by algorithm-center."""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import hashlib
import tempfile
import threading

from ..domain import MODULE_ROOT


logger = logging.getLogger(__name__)
FILE_FORMAT = "aw-hil-management-file"
FILE_VERSION = 1


class AlgorithmRepositoryBusy(RuntimeError):
    """A second process attempted to own the same algorithm catalog directory."""


def default_algorithm_dir() -> Path:
    configured = os.environ.get("AW_HIL_ALGORITHM_CENTER_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    # Preserve isolated platform integration tests that explicitly override
    # the former shared management root.
    legacy_root = os.environ.get("AW_HIL_MANAGEMENT_DIR")
    if legacy_root:
        legacy_path = Path(legacy_root).expanduser().resolve()
        suffix = hashlib.sha256(str(legacy_path).encode("utf-8")).hexdigest()[:16]
        return (legacy_path.parent / "algorithm-center" / suffix / "algorithms").resolve()
    # Source ownership moved into this process without moving the existing
    # catalog. The explicit checkout anchor is data-only compatibility; code
    # always loads from this service's own modules tree. Flat releases have no
    # checkout anchor and use their own configured/default writable directory.
    service_dir = MODULE_ROOT.parents[1]
    candidate = service_dir.parents[3] if len(service_dir.parents) > 3 else None
    if (candidate is not None and service_dir == candidate / "modules/platform/services/platform-api"
            and (candidate / "PRODUCT_SPEC.md").is_file() and (service_dir / "run.sh").is_file()):
        return candidate / "modules/algorithm_center/data/algorithms"
    return MODULE_ROOT / "data" / "algorithms"


class JsonAlgorithmRepository:
    def __init__(self, directory: str | Path | None = None, *, legacy_directory: str | Path | None = None):
        self.directory = Path(directory) if directory else default_algorithm_dir()
        self.legacy_directory = Path(legacy_directory) if legacy_directory else None
        self._lock = threading.RLock()
        self.directory.mkdir(parents=True, exist_ok=True)
        self._owner_lock = (self.directory / ".catalog-owner.lock").open("a+b")
        try:
            if os.name == "nt":
                import msvcrt
                self._owner_lock.seek(0)
                if self._owner_lock.read(1) == b"":
                    self._owner_lock.seek(0); self._owner_lock.write(b"\0"); self._owner_lock.flush()
                self._owner_lock.seek(0)
                msvcrt.locking(self._owner_lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._owner_lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (OSError, BlockingIOError) as exc:
            self._owner_lock.close()
            raise AlgorithmRepositoryBusy("algorithm catalog directory is already owned by another process") from exc
        self._migrate_legacy_once()

    def close(self):
        """Release the single-writer lease on service shutdown."""
        lock = getattr(self, "_owner_lock", None)
        if lock is not None and not lock.closed:
            try:
                if os.name == "nt":
                    import msvcrt
                    lock.seek(0); msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
            finally:
                lock.close()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

    def _path(self, algorithm_id: str) -> Path:
        safe = str(algorithm_id).replace("/", "_").replace("\\", "_")
        return self.directory / f"{safe}.json"

    @staticmethod
    def _read(path: Path, algorithm_id: str) -> dict:
        try:
            envelope = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise ValueError(f"algorithm record is corrupt: {algorithm_id}") from exc
        record = envelope.get("record") if isinstance(envelope, dict) else None
        if (not isinstance(envelope, dict) or envelope.get("format") != FILE_FORMAT
                or envelope.get("formatVersion") != FILE_VERSION or envelope.get("kind") != "algorithms"
                or not isinstance(record, dict) or record.get("id") != algorithm_id):
            raise ValueError(f"algorithm record is corrupt: {algorithm_id}")
        return record

    def _migrate_legacy_once(self):
        source = self.legacy_directory
        if source is None or source.resolve() == self.directory.resolve() or not source.is_dir():
            return
        self.directory.mkdir(parents=True, exist_ok=True)
        marker = self.directory / ".legacy-management-migration-v1.json"
        with self._lock:
            paths = sorted(source.glob("*.json"))
            digest = hashlib.sha256()
            for path in paths:
                digest.update(path.name.encode("utf-8")); digest.update(b"\0")
                digest.update(path.read_bytes()); digest.update(b"\0")
            source_digest = digest.hexdigest()
            if marker.exists():
                try:
                    record = json.loads(marker.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    raise ValueError("algorithm legacy migration marker is corrupt") from exc
                if (not isinstance(record, dict) or record.get("schemaVersion") != "aw-hil.algorithm-migration/1"
                        or record.get("sourceSha256") != source_digest):
                    raise ValueError("legacy algorithm directory changed after algorithm-center migration")
                return
            for path in paths:
                old = self._read(path, path.stem)
                target = self._path(path.stem)
                if target.exists():
                    current = self._read(target, path.stem)
                    if current != old:
                        raise ValueError(f"algorithm migration conflict for {path.stem}; both copies retained")
                    continue
                self.save(old, must_not_exist=True)
            temporary = marker.with_suffix(".tmp")
            temporary.write_text(json.dumps({"schemaVersion": "aw-hil.algorithm-migration/1",
                                             "sourceSha256": source_digest}, sort_keys=True) + "\n",
                                 encoding="utf-8")
            with temporary.open("r+b") as stream:
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, marker)

    def save(self, record: dict, *, must_not_exist: bool = False) -> None:
        if not isinstance(record, dict) or not isinstance(record.get("id"), str) or not record["id"]:
            raise ValueError("algorithm record id is required")
        self.directory.mkdir(parents=True, exist_ok=True)
        payload = {"format": FILE_FORMAT, "formatVersion": FILE_VERSION, "kind": "algorithms", "record": record}
        target = self._path(record["id"])
        fd, temp_name = tempfile.mkstemp(dir=self.directory, prefix=f"{target.stem}.", suffix=".tmp")
        published = False
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False, indent=2, allow_nan=False)
                stream.write("\n"); stream.flush(); os.fsync(stream.fileno())
            if must_not_exist:
                os.link(temp_name, target)
                published = True
                os.unlink(temp_name)
            else:
                os.replace(temp_name, target)
        except BaseException:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise
        if published and os.name != "nt":
            directory_fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)

    def get(self, algorithm_id: str) -> dict | None:
        path = self._path(algorithm_id)
        if not path.exists():
            return None
        return self._read(path, algorithm_id)

    def list(self) -> list[dict]:
        if not self.directory.is_dir():
            return []
        rows = []
        for path in sorted(self.directory.glob("*.json")):
            if path.name.startswith("."):
                continue
            try:
                rows.append(self._read(path, path.stem))
            except ValueError as exc:
                logger.warning("Skipping corrupt algorithm file %s: %s", path.name, exc)
        return rows

    def delete(self, algorithm_id: str) -> bool:
        target = self._path(algorithm_id)
        if not target.exists():
            return False
        target.unlink()
        return True
