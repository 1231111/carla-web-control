"""Real mTLS on ephemeral loopback listeners. No running deployment is used."""

import sys as _sys
from pathlib import Path as _Path
_ROOT = _Path(__file__).resolve().parents[2]
_sys.path.extend([str(_ROOT / 'modules/simulation/services/simulation-service'), str(_ROOT / 'modules/simulation/services/simulation-service/tests'), str(_ROOT / 'modules/simulation/services/simulation-service/tools')])
from contextlib import closing
import hashlib
import http.client
import json
import os
from pathlib import Path
import ssl
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_tls_helpers import TestTLS, service_entry
from application.runtime.brake_service_client import RemoteBrakePlugin
from application.runtime.braking_contract import CLUSTER_BRAKING_PATH, CONTRACT_VERSION
from test_braking_contract import request as brake_request
from test_raw_archive_storage import MANIFEST, PACKET, ROW
from cluster_runtime.transport import Endpoint, ServiceUnavailable


class ServiceTLSTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.tls = TestTLS(self.root)

    def test_ingest_mutual_authentication_grants_and_sealed_readback(self):
        writer = self.tls.token_file("ingest-writer")
        reader = self.tls.token_file("ingest-reader")
        env = {"AW_HIL_INGEST_DIR": self.root / "private", "AW_HIL_INGEST_TOKEN_FILE": writer,
               "AW_HIL_INGEST_READ_TOKEN_FILE": reader}
        url = self.enterContext(self.tls.service(service_entry("ingest"), "ingest", env, writer))
        target = urlsplit(url)
        # A valid application credential cannot replace the client certificate.
        no_identity = ssl.create_default_context(cafile=str(self.tls.path / "ca.crt"))
        with closing(http.client.HTTPSConnection(target.hostname, target.port, context=no_identity, timeout=3)) as conn:
            with self.assertRaises((ssl.SSLError, ConnectionError, http.client.RemoteDisconnected)):
                conn.request("GET", "/internal/v1/capabilities",
                             headers={"Authorization": "Bearer " + Path(writer).read_text(encoding="ascii")})
                conn.getresponse()
        # A caller with no trust anchor must not accept this private server.
        no_trust = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        no_trust.load_cert_chain(self.tls.path / "client.crt", self.tls.path / "client.key")
        with closing(http.client.HTTPSConnection(target.hostname, target.port, context=no_trust, timeout=3)) as conn:
            with self.assertRaises(ssl.SSLCertVerificationError):
                conn.connect()
        write = self.enterContext(closing(self.tls.endpoint(url, writer)))
        read = self.enterContext(closing(self.tls.endpoint(url, reader)))
        other = self.enterContext(closing(self.tls.endpoint(url, self.tls.token_file("other"))))
        with self.assertRaisesRegex(ServiceUnavailable, "HTTP 401"):
            other.verify("ingest")
        with self.assertRaises(ServiceUnavailable):
            read.verify("archive")
        self.assertFalse(read.verify("ingest")["productionAccepted"])
        doc = json.loads(MANIFEST)
        run = doc["runId"]
        path = "/internal/v1/runs/" + run
        start = {"binding": {key: doc[key] for key in ("runId", "gatewayId", "recordId", "source")},
                 "startFrame": doc["startFrame"], "diskReserveBytes": 0,
                 "sensors": [{key: sensor[key] for key in ("kind", "sensorId", "parentId", "generation")}
                             | {"everyFrame": True} for sensor in doc["sensors"]]}
        with self.assertRaisesRegex(ServiceUnavailable, "HTTP 401"):
            read.json("POST", path + "/bind-start", start)
        self.assertEqual(write.json("GET", path + "/watermarks"), {"exists": False})
        receipt = write.json("POST", path + "/bind-start", start)
        self.assertEqual(receipt["runId"], run)
        headers = {"X-Run-Grant": receipt["grant"]}
        sample = path + "/streams/camera/packets/101"
        with self.assertRaisesRegex(ServiceUnavailable, "HTTP 403"):
            write.json("PUT", sample, PACKET, headers={"X-Run-Grant": "unrelated"})
        self.assertEqual(write.json("PUT", sample, PACKET, headers=headers), json.loads(ROW))
        staged = write.json("POST", path + "/raw-stage", MANIFEST, headers=headers)
        self.assertEqual(staged, {"manifestSha256": hashlib.sha256(MANIFEST).hexdigest()})
        with self.assertRaises(FileNotFoundError):
            read.json("GET", path + "/raw-manifest")
        sealed = write.json("POST", path + "/raw-seal", {**staged, "deadlineAt": time.time() + 5,
                                                        "stageBudgetSeconds": 5}, headers=headers)
        self.assertEqual(sealed, {"runId": run, **staged, "productionAccepted": False})
        with self.assertRaises(FileNotFoundError):
            read.json("GET", path + "/receipt")
        with self.assertRaisesRegex(ServiceUnavailable, "HTTP 403"):
            write.json("POST", path + "/receipt", staged, headers={"X-Run-Grant": "wrong"})
        write.json("POST", path + "/receipt", staged, headers=headers)
        self.assertEqual(read.json("GET", path + "/receipt"), {"runId": run, **staged})
        with self.assertRaisesRegex(ServiceUnavailable, "HTTP 401"):
            write.json("GET", path + "/raw-manifest")
        self.assertEqual(read.request("GET", path + "/raw-manifest"), MANIFEST)
        self.assertEqual(read.request("GET", sample, accept="application/octet-stream"), PACKET)

    def test_brake_plugin_over_verified_https_and_reject_wrong_token(self):
        token = self.tls.token_file("brake")
        url = self.enterContext(self.tls.service(service_entry("algorithm-runtime"), "algorithm-runtime",
                                                  {"AW_HIL_ALGORITHM_TOKEN_FILE": token}, token))
        env = self.tls.client_env("AW_HIL_ALGORITHM", url, token)
        env["AW_HIL_BRAKE_SERVICE_ORIGINS"] = url
        self.enterContext(patch.dict(os.environ, env))
        invalid = self.enterContext(closing(self.tls.endpoint(url, self.tls.token_file("not-brake"))))
        with self.assertRaisesRegex(ServiceUnavailable, "HTTP 401"):
            invalid.json("POST", CLUSTER_BRAKING_PATH, brake_request(time.time()))
        client = self.enterContext(closing(Endpoint.from_env("AW_HIL_ALGORITHM")))
        with self.assertRaisesRegex(ServiceUnavailable, "HTTP 422"):
            client.json("POST", CLUSTER_BRAKING_PATH, brake_request(time.time() - 10))
        config = {"params": {"brakePlugin": {"transport": "rest", "contractVersion": CONTRACT_VERSION,
                                               "endpoint": url + CLUSTER_BRAKING_PATH}}}
        plugin = self.enterContext(closing(RemoteBrakePlugin.from_snapshot(config)))
        for mandatory, expected in [(False, 0.), (True, 1.)]:
            payload = {**brake_request(time.time()), "mandatoryBrake": mandatory}
            result = plugin(payload)
            self.assertEqual(result["brake"], expected)
            for key in ("source", "requestId", "algorithmVersionId", "frame", "simulationTime"):
                self.assertEqual(result[key], payload[key])


if __name__ == "__main__":
    unittest.main()
