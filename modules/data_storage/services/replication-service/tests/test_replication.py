from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

project = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(project), str(project.parents[3])]
from replication.domain import confirmed_manifest
from replication.infrastructure import record_receipt
from cluster_runtime.transport import ServiceUnavailable


class ReplicationTests(unittest.TestCase):
    def test_unconfirmed_or_failed_seal_is_ineligible(self):
        run = str(uuid4())
        with self.assertRaises(ValueError):
            confirmed_manifest(run, {"runId": run, "status": "failed"}, {})
        with self.assertRaises(ServiceUnavailable):
            confirmed_manifest(run, {"runId": run, "status": "complete"}, {})

    def test_existing_receipts_are_never_overwritten(self):
        run = str(uuid4())
        with TemporaryDirectory() as temp:
            original = {"runId": run, "verifiedPackets": 2}
            record_receipt(temp, run, original)
            record_receipt(temp, run, original)
            with self.assertRaises(FileExistsError):
                record_receipt(temp, run, {**original, "verifiedPackets": 3})
            self.assertEqual(len(list(Path(temp).iterdir())), 1)
