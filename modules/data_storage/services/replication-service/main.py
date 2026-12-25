"""Copy one confirmed Run from C1 to L1. No listener or service launcher."""
import argparse
import os
from pathlib import Path
import sys

_HERE = Path(__file__).resolve().parent
def _process_layout():
    import importlib.util
    _spec = importlib.util.spec_from_file_location('_aw_replication_service_layout', Path(__file__).resolve().parent / "source_layout.py")
    _module = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_module)
    return _module


sys.path.insert(0, str(_process_layout().shared_root().parent))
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
