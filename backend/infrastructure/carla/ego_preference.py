"""Remember only the last verified blueprint across CARLA world changes."""
from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

SUPPORTED_BLUEPRINTS = frozenset(("vehicle.tesla.model3", "vehicle.nissan.patrol"))
PREFERENCE_NAME = "last-ego.json"
CHECKPOINT_NAME = "session-resume.json"


def _supported(value: object) -> str:
    if type(value) is not str or value not in SUPPORTED_BLUEPRINTS:
        raise ValueError(f"Unsupported or invalid ego blueprint: {value!r}")
    return value


def _read(path: Path) -> dict | None:
    try:
        with path.open("rb") as source:
            data = source.read(65537)
        if len(data) > 65536:
            raise ValueError(f"Oversized ego preference or resume file: {path}")
        value = json.loads(data.decode("utf-8-sig"))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid ego preference or resume file: {path}") from exc
    if type(value) is not dict or type(value.get("version")) is not int or value["version"] != 1:
        raise ValueError(f"Invalid ego preference or resume schema: {path}")
    return value


def _store(directory: Path, blueprint: str) -> str:
    path = Path(directory) / PREFERENCE_NAME
    raw = (json.dumps({"version": 1, "blueprint": blueprint}, separators=(",", ":")) + "\n").encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.stat().st_size == len(raw) and path.read_bytes() == raw:
        return blueprint
    draft = NamedTemporaryFile(dir=path.parent, prefix=".last-ego-", suffix=".tmp", delete=False)
    try:
        with draft:
            draft.write(raw)
            draft.flush()
            os.fsync(draft.fileno())
        os.replace(draft.name, path)
    finally:
        Path(draft.name).unlink(missing_ok=True)
    return blueprint


def remember_blueprint(state_dir: Path, blueprint: str) -> str:
    """Called by the launcher after matching a committed creation receipt."""
    return _store(state_dir, _supported(blueprint))


def remember_verified_manifest(path: Path, manifest: dict) -> None:
    """Called only after native actor validation and successful publication."""
    path = Path(path)
    if path.name == CHECKPOINT_NAME and manifest.get("ego") is not None:
        # A valid native actor may be outside the recreation allowlist. Keep its
        # exact name so a future startup refuses to substitute a different car.
        _store(path.parent, manifest["ego"]["type_id"])


def _checkpoint_blueprint(state_dir: Path) -> str | None:
    manifest = _read(Path(state_dir) / CHECKPOINT_NAME)
    if manifest is None:
        return None
    mode = manifest.get("mode", "ego")
    ego = manifest.get("ego")
    if mode == "spectator" and "ego" in manifest and ego is None:
        return None
    if (mode != "ego" or type(ego) is not dict or type(ego.get("id")) is not int
            or ego["id"] <= 0):
        raise ValueError("Invalid ego in the previous CARLA checkpoint")
    return _supported(ego.get("type_id"))


def preserve_checkpoint(state_dir: Path) -> str | None:
    """Migrate the last ego before an older gateway's checkpoint is replaced."""
    blueprint = _checkpoint_blueprint(state_dir)
    return remember_blueprint(state_dir, blueprint) if blueprint else None


def preferred_blueprint(state_dir: Path) -> str | None:
    """Read without updating either file. Never guess a model for a new user."""
    record = _read(Path(state_dir) / PREFERENCE_NAME)
    if record is None:
        return _checkpoint_blueprint(state_dir)
    if set(record) != {"version", "blueprint"}:
        raise ValueError("Invalid ego preference schema")
    return _supported(record["blueprint"])
