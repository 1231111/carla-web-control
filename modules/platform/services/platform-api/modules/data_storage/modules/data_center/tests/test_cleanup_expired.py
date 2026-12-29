"""Expired archive cleanup against an isolated temporary server."""
from .test_data_center import (
    BASE_EXPIRED,
    SEED_SCENARIO,
    TEST_PORT_EXPIRED,
    _PLATFORM_ROOT,
    http,
    json,
    os,
    subprocess,
    sys,
    tempfile,
    time,
    unittest,
)

class TestHttpCleanupExpired(unittest.TestCase):
    """Pre-seeded expired archive: cleanup must delete it and nothing else."""

    dc_dir = proc = None
    _dirs = ()

    @classmethod
    def setUpClass(cls):
        cls.dc_dir = tempfile.TemporaryDirectory()
        os.makedirs(os.path.join(cls.dc_dir.name, "archives"), exist_ok=True)
        archive = {
            "format": "aw-hil-data-center-file", "formatVersion": 1,
            "kind": "archives",
            "record": {
                "id": "arch-old", "runId": "run-old",
                "policyId": None, "taskId": None, "scenarioId": SEED_SCENARIO,
                "archivedAt": "2020-01-01T00:00:00+00:00",
                "retainUntil": "2020-04-01T00:00:00+00:00",
                "retentionDays": 90, "items": [], "status": "archived",
                "createdBy": "admin",
            },
        }
        with open(os.path.join(cls.dc_dir.name, "archives", "arch-old.json"),
                  "w", encoding="utf-8") as fh:
            json.dump(archive, fh)
        # All stores on temp dirs: this server must never touch the repo's
        # real data (cleanup deletes files — it must only ever see temp data).
        cls._dirs = tuple(tempfile.TemporaryDirectory() for _ in range(4))
        scen_dir, mgmt_dir, replay_dir, eval_dir = cls._dirs
        env = dict(os.environ,
                   AW_HIL_SCENARIO_DIR=scen_dir.name,
                   AW_HIL_MANAGEMENT_DIR=mgmt_dir.name,
                   AW_HIL_REPLAY_DIR=replay_dir.name,
                   AW_HIL_EVALUATION_DIR=eval_dir.name,
                   AW_HIL_DATA_CENTER_DIR=cls.dc_dir.name)
        cls.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app",
             "--port", str(TEST_PORT_EXPIRED), "--host", "127.0.0.1"],
            cwd=str(_PLATFORM_ROOT),
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                code, _ = http("GET", "/health", base=BASE_EXPIRED)
                if code == 200:
                    break
            except OSError:
                pass
            time.sleep(0.3)
        else:
            raise RuntimeError("test server did not start")

    @classmethod
    def tearDownClass(cls):
        if cls.proc is not None:
            cls.proc.terminate()
            try:
                cls.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                cls.proc.kill()
        if cls.dc_dir is not None:
            cls.dc_dir.cleanup()
        for d in cls._dirs:
            d.cleanup()

    def test_expired_archive_is_deleted_and_originals_survive(self):
        code, dry = http("POST", "/api/v1/data-center/cleanup", {},
                         base=BASE_EXPIRED)
        self.assertEqual(code, 200, dry)
        self.assertEqual(dry["data"]["archives"]["count"], 1)
        self.assertEqual(dry["data"]["archives"]["ids"], ["arch-old"])
        code, done = http("POST", "/api/v1/data-center/cleanup",
                          {"confirm": True}, base=BASE_EXPIRED)
        self.assertEqual(code, 200, done)
        self.assertEqual(done["data"]["deletedArchives"], 1)
        code, lst = http("GET", "/api/v1/data-center/archives",
                         base=BASE_EXPIRED)
        self.assertEqual(lst["data"]["archives"], [])
        # Seed scenarios (originals) are untouched by cleanup.
        code, scs = http("GET", "/api/v1/scenarios", base=BASE_EXPIRED)
        self.assertEqual(code, 200, scs)
        self.assertGreaterEqual(len(scs["data"]["scenarios"]), 3)
