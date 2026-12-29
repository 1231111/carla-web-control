"""Persist native protocol fixture receipts for business-route integration tests."""

# Tests and fixtures use their owning module; subprocesses retain the platform
# source root so deployment checks do not select a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_PLATFORM_ROOT = _REPOSITORY_ROOT / "modules/platform/services/platform-api"
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


from app.carla_run_archive import CarlaRunArchive
from app.replay_store import JsonFileReplayStore
from modules.data_storage.modules.replay.tests.test_carla_run_archive import run_fixture, step_receipt


def save_native_replay(directory, *, frame_count=40, scenario_id=None, version_id=None):
    record, start = run_fixture()
    if scenario_id is not None:
        record["scenarioId"] = scenario_id
    if version_id is not None:
        record["executionBinding"]["scene"]["versionId"] = version_id
    store = JsonFileReplayStore(directory)
    archive = CarlaRunArchive(store, record, start)
    for step in range(1, frame_count + 1):
        archive.append(step_receipt(record, frame=start["frame"] + step,
                                    simulation_time=start["simulationTime"] + .05 * step))
    return archive.finish("fixture provider stop", "2026-12-11T00:00:00Z")
