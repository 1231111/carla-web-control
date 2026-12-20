"""Copy one confirmed Run from C1 to L1. No listener or service launcher."""
import argparse
import os
from pathlib import Path
import sys

_HERE = Path(__file__).resolve().parent
if not (_HERE / "cluster_runtime").is_dir():
    if _HERE.name != "replication-service" or _HERE.parent.name != "services":
        raise RuntimeError("Missing packaged cluster_runtime")
    sys.path.insert(0, str(_HERE.parents[1]))
sys.path.insert(0, str(_HERE))

from cluster_runtime.archive_reader import RemoteArchiveReader
from cluster_runtime.raw_contracts import canonical_uuid, encode_json
from cluster_runtime.transport import Endpoint
from replication.application import replicate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True, type=canonical_uuid)
    args = parser.parse_args()
    hot = RemoteArchiveReader(Endpoint.from_env("AW_HIL_REPLICATION_SOURCE"), "ingest")
    writer = Endpoint.from_env("AW_HIL_ARCHIVE")
    cold = RemoteArchiveReader(Endpoint.from_env("AW_HIL_ARCHIVE_VERIFY"), "archive")
    try:
        result = replicate(args.run_id, hot, writer, cold, os.environ["AW_HIL_REPLICATION_RECEIPTS"])
        print(encode_json(result).decode("ascii"))
    finally:
        for endpoint in (hot.endpoint, writer, cold.endpoint):
            endpoint.close()


if __name__ == "__main__":
    main()
