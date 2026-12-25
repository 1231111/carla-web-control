"""One signed four-VUT frame over real, temporary loopback mTLS. No CARLA."""

import sys as _sys
from pathlib import Path as _Path
_ROOT = _Path(__file__).resolve().parents[2]
_sys.path.extend([str(_ROOT / 'modules/simulation/services/simulation-service'), str(_ROOT / 'modules/simulation/services/simulation-service/tests'), str(_ROOT / 'modules/simulation/services/simulation-service/tools')])
from contextlib import closing, contextmanager
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import subprocess
import sys
import sysconfig
from tempfile import TemporaryDirectory
import time
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_tls_helpers import ROOT, TestTLS
from application.runtime.cloud_fleet_client import CloudClient, IDS


@contextmanager
def cloud_listener(tls, credentials):
    # Cloud control keeps its signed /health protocol on both release and source paths.
    release = os.environ.get("AW_TEST_RELEASE_ROOT")
    directory = Path(release) / "cloud-control" if release else ROOT / "modules/cloud_control/services/cloud-control-service"
    script = (directory / "main.py").resolve(strict=True)
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("AW_HIL_", "AW_CLOUD_", "PYTHON", "SSLKEYLOGFILE"))}
    env.update(credentials, AW_CLOUD_MODE="production", AW_CLOUD_DATA_DIR=str(tls.path / "journal"),
               AW_HIL_BIND_HOST="127.0.0.1", AW_HIL_BIND_PORT="0",
               AW_HIL_TLS_CA_FILE=str(tls.path / "ca.crt"), AW_HIL_TLS_CERT_FILE=str(tls.path / "server.crt"),
               AW_HIL_TLS_KEY_FILE=str(tls.path / "server.key"), PYTHONUTF8="1", PYTHONNOUSERSITE="1")
    executable = sys.executable
    if os.name == "nt" and sys.prefix != sys.base_prefix:
        # Own the actual server PID rather than a Windows virtualenv launcher.
        executable = sys._base_executable
        env["PYTHONPATH"] = os.pathsep.join(dict.fromkeys(
            sysconfig.get_path(name) for name in ("purelib", "platlib")))
    log = tls.path / "cloud.log"
    with log.open("xb") as output:
        child = subprocess.Popen([executable, "-B", "-u", str(script)],
                                 cwd=script.parent, env=env,
                                 stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            deadline = time.monotonic() + 20
            while child.poll() is None and time.monotonic() < deadline:
                text = log.read_text(encoding="utf-8", errors="replace")
                match = re.search(r"Uvicorn running on https://127\.0\.0\.1:([1-9]\d*)", text)
                if match:
                    yield int(match[1])
                    return
                time.sleep(.025)
            raise RuntimeError("Cloud fixture did not start: " + log.read_text(encoding="utf-8", errors="replace")[-1200:])
        finally:
            if child.poll() is None:
                child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=5)


class CloudTLSTests(unittest.TestCase):
    def test_signed_single_frame_and_authenticated_query(self):
        root = self.enterContext(TemporaryDirectory())
        tls = TestTLS(root)
        keys = {f"AW_CLOUD_{role}_KEY": secrets.token_hex(24) for role in ("ADMIN", *IDS)}
        port = self.enterContext(cloud_listener(tls, keys))
        env = {**keys, "AW_CLOUD_MODE": "isolated", "AW_CLOUD_URL": f"https://127.0.0.1:{port}",
               "AW_HIL_CLOUD_CA_FILE": str(tls.path / "ca.crt"),
               "AW_HIL_CLOUD_CERT_FILE": str(tls.path / "client.crt"),
               "AW_HIL_CLOUD_KEY_FILE": str(tls.path / "client.key")}
        admin = {"Authorization": "Bearer " + keys["AW_CLOUD_ADMIN_KEY"]}
        context = ssl.create_default_context(cafile=env["AW_HIL_CLOUD_CA_FILE"])
        with closing(http.client.HTTPSConnection("127.0.0.1", port, context=context, timeout=3)) as anonymous:
            with self.assertRaises((ssl.SSLError, ConnectionError, http.client.RemoteDisconnected)):
                anonymous.request("GET", "/health", headers=admin)
                anonymous.getresponse()

        context.load_cert_chain(env["AW_HIL_CLOUD_CERT_FILE"], env["AW_HIL_CLOUD_KEY_FILE"])
        query = self.enterContext(closing(http.client.HTTPSConnection("127.0.0.1", port, context=context, timeout=3)))

        def get(path, headers=admin, expected=200):
            query.request("GET", path, headers=headers)
            with query.getresponse() as response:
                self.assertEqual(response.status, expected)
                return json.loads(response.read(65537))

        get("/health", {}, 401)
        get("/health", {**admin, "X-Forwarded-For": "127.0.0.1"}, 403)
        self.assertIs(get("/health")["productionAccepted"], False)
        run = str(uuid4())
        path = "/v1/runs/" + run
        client = self.enterContext(closing(CloudClient(run, env=env)))
        client.verify()
        messages = [{"vutId": v, "frame": 100, "timestampMs": 1050, "seq": 1, "x": i * 30,
                     "y": 1., "speedMps": 0., "yawDeg": 0} for i, v in enumerate(IDS)]
        # A valid client certificate and admin key cannot replace the VUT's signature.
        with closing(CloudClient(run, env={**env, "AW_CLOUD_V1_KEY": secrets.token_hex(24)})) as wrong:
            with self.assertRaisesRegex(RuntimeError, "no retry"):
                wrong.schedule(100, 1050, messages, None)
        get(path, expected=404)
        result = client.schedule(100, 1050, messages, None)
        self.assertIsNone(result["injection"])
        self.assertEqual([cmd["vutId"] for cmd in result["commands"]], list(IDS))
        acks = [{k: cmd[k] for k in ("vutId", "frame", "commandId")} | {"applied": True, "speedMps": 0.}
                for cmd in result["commands"]]
        client.acknowledge(100, acks)
        receipt = get(path)
        self.assertEqual((receipt["runId"], receipt["frame"], receipt["step"]), (run, 100, 1))
        self.assertEqual(receipt["mode"], "production")
        self.assertIs(receipt["pendingAck"], False)
        self.assertEqual(receipt["commands"], result["commands"])
        self.assertEqual(receipt["acks"], acks)
        self.assertEqual([row["lastTrustedBsm"] for row in receipt["vuts"]], messages)
        self.assertEqual(receipt["events"], {"schedule": 1, "ack": 1})
        self.assertRegex(receipt["auditHash"], r"^[0-9a-f]{64}$")


if __name__ == "__main__":
    unittest.main()
