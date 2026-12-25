"""Scenario persistence (P12, total spec §6 / §12).

Storage abstraction for scenarios + their published versions, with a
JSON-file backend as the default (A85 — our proposal, not the spec
book; the database choice in A22 is still open for P16/P18, and this
interface is what a database backend would implement instead).

Layout: one file per scenario under the data dir
    <data-dir>/<scenario-id>.json
    {"format": "aw-hil-scenario-file", "formatVersion": 1,
     "scenario": {...}, "versions": [...]}

Writes are atomic (write to `<id>.json.tmp`, then os.replace).
Reads skip corrupt files with a warning instead of crashing startup;
a skipped file never deletes the in-memory seed for that id.

The data dir is `AW_HIL_SCENARIO_DIR` when set, otherwise
`<modules/platform/services/platform-api>/data/scenarios`.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from modules._shared.locations import DATA_SERVICE_DIR
from typing import Any, Protocol

logger = logging.getLogger("app.storage")

SCENARIO_FILE_FORMAT = "aw-hil-scenario-file"
SCENARIO_FILE_FORMAT_VERSION = 1


def default_scenario_dir() -> Path:
    """Data dir: env override, else modules/platform/services/platform-api/data/scenarios."""
    env = os.environ.get("AW_HIL_SCENARIO_DIR")
    if env:
        return Path(env)
    return DATA_SERVICE_DIR / "data" / "scenarios"


class ScenarioStorage(Protocol):
    """Persistence interface for scenarios + versions (A85).

    A database backend (P16/P18 decision) implements the same three
    methods; callers in main.py only use this interface."""

    def load_all(self) -> dict[str, dict[str, Any]]:
        """scenario_id -> {"scenario": dict, "versions": [dict]}."""
        ...

    def save(self, scenario_id: str, scenario: dict, versions: list[dict]) -> None:
        """Persist one scenario + its version list (atomic)."""
        ...


class JsonFileScenarioStorage:
    """JSON-file backend: one file per scenario (see module docstring)."""

    def __init__(self, data_dir: Path | str | None = None):
        self.data_dir = Path(data_dir) if data_dir is not None else default_scenario_dir()

    def _path_for(self, scenario_id: str) -> Path:
        return self.data_dir / f"{scenario_id}.json"

    def load_all(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        if not self.data_dir.is_dir():
            return out
        for path in sorted(self.data_dir.glob("*.json")):
            scenario_id = path.stem
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                logger.warning("P12 storage: skipping unreadable file %s: %s", path, exc)
                continue
            if not isinstance(payload, dict):
                logger.warning("P12 storage: skipping non-object file %s", path)
                continue
            scenario = payload.get("scenario")
            versions = payload.get("versions", [])
            if not isinstance(scenario, dict) or scenario.get("id") != scenario_id:
                logger.warning(
                    "P12 storage: skipping %s (id mismatch: file %s, scenario %r)",
                    path, scenario_id,
                    scenario.get("id") if isinstance(scenario, dict) else None)
                continue
            if not isinstance(versions, list):
                logger.warning("P12 storage: %s has non-list versions, using []", path)
                versions = []
            out[scenario_id] = {"scenario": scenario, "versions": versions}
        return out

    def save(self, scenario_id: str, scenario: dict, versions: list[dict]) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "format": SCENARIO_FILE_FORMAT,
            "formatVersion": SCENARIO_FILE_FORMAT_VERSION,
            "scenario": scenario,
            "versions": versions,
        }
        path = self._path_for(scenario_id)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(self.data_dir), prefix=f"{scenario_id}.", suffix=".tmp")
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
