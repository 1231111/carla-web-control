"""Write-once receipts on the replication job's private volume."""
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from cluster_runtime.raw_contracts import canonical_uuid, encode_json


def record_receipt(directory, run_id, receipt):
    directory = Path(directory)
    if not directory.is_absolute():
        raise ValueError("Expected a private absolute receipt directory")
    directory.mkdir(parents=True, exist_ok=True)
    dest = directory / (canonical_uuid(run_id) + ".json")
    encoded = encode_json(receipt)
    with NamedTemporaryFile(dir=directory, delete=False) as tmp:
        candidate = Path(tmp.name)
        try:
            tmp.write(encoded)
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            tmp.close()
            candidate.unlink(missing_ok=True)
            raise
    try:
        try:
            os.link(candidate, dest)
        except FileExistsError:
            if dest.read_bytes() != encoded:
                raise FileExistsError("Conflicting replication receipt") from None
        if os.name == "posix":
            fd = os.open(directory, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        candidate.unlink(missing_ok=True)
