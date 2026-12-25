"""Copy one stopped Run's verified native sensor packets into its object store.

Administrative offline tool. Requires filesystem access to both archives.
No platform startup, CARLA native client, network requests or source writes.
"""
import argparse
import json
from pathlib import Path
import sys
import uuid

ROOT = Path(__file__).resolve().parents[5]
sys.path[:0] = [str(ROOT), str(ROOT / "modules/platform/services/platform-api")]

from application.runtime.raw_sensor_archive import RawSensorArchive
from app.run_repository import RunRepository


def publish(repository, raw, run_id):
    if str(uuid.UUID(run_id)) != run_id:
        raise ValueError("Expected a canonical Run UUID")
    root, raw = Path(repository).resolve(strict=True), Path(raw).resolve(strict=True)
    if not (root / "runs.sqlite3").is_file() or not (raw / run_id / "manifest.json").is_file():
        raise ValueError("Index the Run first and provide the original sealed packet directory")
    if root == raw or root in raw.parents or raw in root.parents:
        raise ValueError("Source and target must be independent directories")
    directory = raw / run_id
    if directory.resolve() != directory or any(p.resolve() != p for p in directory.iterdir()):
        raise ValueError("A sealed raw archive must not contain redirected paths")
    return RunRepository(root).ingest_sensors(run_id, RawSensorArchive(raw))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True, type=Path, help="Existing platform run-repository directory")
    parser.add_argument("--raw", required=True, type=Path, help="Directory containing raw sensor Run directories")
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(publish(args.repository, args.raw, args.run_id), sort_keys=True))
    except (ValueError, KeyError, OSError) as exc:
        parser.error(str(exc))
