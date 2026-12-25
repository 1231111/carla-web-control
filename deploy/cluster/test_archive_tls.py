"""Use the gateway recorder and independent loopback services with offline fixtures only."""

import sys as _sys
from pathlib import Path as _Path
_ROOT = _Path(__file__).resolve().parents[2]
_sys.path.extend([str(_ROOT / 'modules/simulation/services/simulation-service'), str(_ROOT / 'modules/simulation/services/simulation-service/tests'), str(_ROOT / 'modules/simulation/services/simulation-service/tools')])
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_tls_helpers import TestTLS, service_entry
from application.runtime.data_client import RemoteArchiveReader, remote_storage_from_env, run_path
from application.runtime.raw_archive_contracts import encode_json
from application.runtime.raw_sensor_archive import RawSensorRecorder
from cluster_runtime.raw import FORMATS
from cluster_runtime.transport import ServiceUnavailable


class ArchiveNetworkTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.tls = TestTLS(self.root)
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("AW_HIL_", "AISTAR_", "AW_CLOUD_"))}

    def start_storage(self, service):
        writer = self.tls.token_file(service + "_writer")
        reader = self.tls.token_file(service + "_reader")
        prefix = "AW_HIL_" + service.upper()
        env = {prefix + "_DIR": self.root / service, prefix + "_TOKEN_FILE": writer,
               prefix + "_READ_TOKEN_FILE": reader}
        url = self.enterContext(self.tls.service(service_entry(service), service, env, writer))
        return url, writer, reader

    def test_gateway_to_replay_and_verified_replication(self):
        env = self.tls.client_env
        hot, hw, hr = self.start_storage("ingest")
        cold, cw, cr = self.start_storage("archive")
        token = self.tls.token_file("replay")
        replay = self.enterContext(self.tls.service(service_entry("replay"), "replay",
            {**env("AW_HIL_REPLAY_SOURCE", hot, hr), "AW_HIL_REPLAY_TOKEN_FILE": token}, token))
        with patch.dict(os.environ, {**self.env, "AW_HIL_RAW_ARCHIVE_MODE": "remote",
                        **env("AW_HIL_INGEST", hot, hw), **env("AW_HIL_REPLAY", replay, token)}, clear=True):
            storage = remote_storage_from_env()
        self.addCleanup(storage.ingest.close)
        self.addCleanup(storage.reader.endpoint.close)
        self.assertTrue(storage.reader.ready())
        with closing(self.tls.endpoint(hot, hr)) as unexpected:
            with self.assertRaises(ServiceUnavailable):
                RemoteArchiveReader(unexpected, "archive").manifest(str(uuid4()))
        recorder = RawSensorRecorder(storage)
        self.addCleanup(recorder.shutdown)
        kinds = ("camera", "lidar", "radar")
        payloads = (b"BGRA", bytes(range(16)), bytes(range(16, 32)))
        run = str(uuid4())
        binding = {"runId": run, "runRecordId": str(uuid4()), "gatewayId": str(uuid4()),
                   "source": {"worldId": "123", "egoId": 7, "cameraId": 8},
                   "sensors": [{"kind": kind, "sensorId": i + 8, "parentId": 7, "generation": 2}
                               for i, kind in enumerate(kinds)]}
        self.assertTrue(recorder.begin(binding, 100, step_seconds=.05, sensor_ticks=dict.fromkeys(kinds, .05)))
        with self.assertRaises(FileNotFoundError):
            storage.reader.manifest(run)
        with self.assertRaises(FileNotFoundError):
            storage.reader.endpoint.json("POST", run_path(run) + "/abandon")
        for i, kind in enumerate(kinds):
            self.assertTrue(recorder.ingest(kind, ("123", i + 8, 7, 2), 101, 5.05, payloads[i],
                                            {"format": FORMATS[kind]}))
        recorder.confirm(101, simulation_time=5.05)
        self.assertEqual(recorder.finish(timeout=.75)["status"], "complete")
        self.assertFalse(recorder.begin(binding, 100))
        doc = storage.reader.manifest(run)
        self.assertEqual(doc["status"], "complete")
        for kind, expected in zip(kinds, payloads):
            self.assertEqual(storage.reader.read_sample(run, kind, 101)[1], expected)
        if os.environ.get("AW_TEST_RELEASE_ROOT"):
            # Start no HTTP listener. Assemble the actual packaged gateway and
            # read the hot evidence through its configured, read-only client.
            gateway = Path(os.environ["AW_TEST_RELEASE_ROOT"]) / "gateway"
            isolated = {k: v for k, v in self.env.items() if not k.startswith(("CARLA_", "PYTHON"))}
            isolated.update(AISTAR_AUTO_START_CARLA="0", AISTAR_AUTO_CONNECT_CARLA="0",
                            AISTAR_DATA_DIR=str(self.root / "gateway-state"),
                            CARLA_ROOT=str(self.root / "no-engine"), AW_HIL_RAW_ARCHIVE_MODE="remote")
            isolated.update(env("AW_HIL_INGEST", hot, hw))
            isolated.update(env("AW_HIL_REPLAY", replay, token))
            probe = """
from pathlib import Path
import sys
sys.path.insert(0, str(Path.cwd()))
import main, bootstrap
assert 'backend' not in sys.modules
reader = bootstrap.raw_archive_storage.reader
try:
    assert reader.manifest(sys.argv[1])['status'] == 'complete'
    assert reader.read_sample(sys.argv[1], 'camera', 101)[1] == b'BGRA'
finally:
    reader.endpoint.close()
assert not (bootstrap.DATA_DIR / 'raw-sensor-archives').exists()
"""
            result = subprocess.run([sys.executable, "-IB", "-X", "utf8", "-c", probe, run],
                                    cwd=gateway, env=isolated, capture_output=True, encoding="utf-8", timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
        receipt_dir = self.root / "receipts"
        worker_env = {k: v for k, v in self.env.items() if not k.upper().startswith(("PYTHON", "SSLKEYLOGFILE"))}
        worker_env.update({**env("AW_HIL_REPLICATION_SOURCE", hot, hr),
                           **env("AW_HIL_ARCHIVE", cold, cw), **env("AW_HIL_ARCHIVE_VERIFY", cold, cr),
                           "AW_HIL_REPLICATION_RECEIPTS": str(receipt_dir), "PYTHONNOUSERSITE": "1"})

        def copy_once():
            return subprocess.run([sys.executable, "-B", str(service_entry("replicate")),
                                   "--run-id", run], env=worker_env, cwd=self.root, timeout=30,
                                  text=True, capture_output=True)

        # A readable seal alone is insufficient when the gateway's receipt is uncertain.
        proof = self.root / "ingest" / run / "receipt.sha256"
        original = proof.read_bytes()
        proof.write_bytes(b"0" * 64)
        try:
            self.assertNotEqual(copy_once().returncode, 0)
            self.assertFalse((receipt_dir / f"{run}.json").exists())
            self.assertFalse((self.root / "archive" / run).exists())
        finally:
            proof.write_bytes(original)
        for _ in range(2):
            result = copy_once()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), {"runId": run, "verifiedPackets": 3,
                "manifestSha256": hashlib.sha256(encode_json(doc)).hexdigest(),
                "status": "complete", "productionAccepted": False})
            self.assertEqual(json.loads((receipt_dir / f"{run}.json").read_bytes()), json.loads(result.stdout))
        cold_token = self.tls.token_file("cold-replay")
        with self.tls.service(service_entry("replay"), "replay",
                {**env("AW_HIL_REPLAY_SOURCE", cold, cr), "AW_HIL_REPLAY_TOKEN_FILE": cold_token,
                 "AW_HIL_REPLAY_TIER": "archive"}, cold_token) as cold_url:
            with closing(self.tls.endpoint(cold_url, cold_token)) as endpoint:
                reader = RemoteArchiveReader(endpoint)
                self.assertEqual(reader.manifest(run), doc)
                self.assertEqual(reader.read_sample(run, "radar", 101)[1], payloads[-1])
        with closing(self.tls.endpoint(cold, cr)) as endpoint:
            archive = RemoteArchiveReader(endpoint, "archive")
            self.assertEqual(archive.manifest(run), doc)
            self.assertEqual(archive.read_sample(run, "camera", 101)[1], b"BGRA")
            packet = next((self.root / "archive" / run).glob("camera-*.packet"))
            packet.write_bytes(packet.read_bytes()[:-1])
            with self.assertRaises(ServiceUnavailable):
                archive.read_sample(run, "camera", 101)
        worker_env["AW_HIL_REPLICATION_RECEIPTS"] = str(self.root / "second-copy")
        self.assertNotEqual(copy_once().returncode, 0)
        self.assertFalse((self.root / "second-copy" / f"{run}.json").exists())
        self.assertEqual(storage.reader.read_sample(run, "camera", 101)[1], b"BGRA")

    def test_configuration_fails_closed(self):
        with patch.dict(os.environ, self.env, clear=True):
            self.assertIsNone(remote_storage_from_env())
            os.environ["AW_HIL_INGEST_URL"] = "https://127.0.0.1:1"
            with self.assertRaises(ValueError):
                remote_storage_from_env()
            os.environ["AW_HIL_RAW_ARCHIVE_MODE"] = "remote"
            with self.assertRaises(ValueError):
                remote_storage_from_env()
            token = self.tls.token_file("reused")
            os.environ.update(self.tls.client_env("AW_HIL_INGEST", "https://127.0.0.1:1", token))
            os.environ.update(self.tls.client_env("AW_HIL_REPLAY", "https://127.0.0.1:2", token))
            with self.assertRaises(ValueError):
                remote_storage_from_env()
