"""Persist native protocol fixture receipts for business-route integration tests."""

from app.carla_run_archive import CarlaRunArchive
from app.replay_store import JsonFileReplayStore
from test_carla_run_archive import run_fixture, step_receipt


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
