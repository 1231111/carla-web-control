"""Stage-4 data-plane aggregation: degradation, ordering, no writes."""

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_data_plane.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

import sys
from pathlib import Path
from unittest import TestCase
from uuid import uuid4

sys.path.insert(0, str(Path(_LEGACY_FILE).resolve().parent))
from app.data_plane import DataPlane  # noqa: E402


class FakeEndpoint:
    def __init__(self, *, manifest=None, fail=None):
        self.manifest, self.fail, self.calls = manifest, fail, []

    def verify(self, service, timeout=None):
        if self.fail:
            raise self.fail
        return {"service": service, "ready": True,
                "contractVersion": "aw-hil.cluster/1", "productionAccepted": False}

    def ensure_role(self, service):
        if self.fail:
            raise self.fail

    def json(self, method, path, **options):
        self.calls.append((method, path))
        assert method == "GET", "data plane aggregation must never write"
        if self.manifest is None:
            raise FileNotFoundError(path)
        return self.manifest


def plane(endpoints):
    env = {f"AW_HIL_DATA_{name.upper()}_URL": f"https://{name}:1"
           for name in endpoints}
    by_prefix = {f"AW_HIL_DATA_{name.upper()}": ep for name, ep in endpoints.items()}
    return DataPlane(environ=env, endpoint_factory=by_prefix.__getitem__)


class DataPlaneTest(TestCase):
    def test_unconfigured_degrades(self):
        status = DataPlane(environ={}).status()
        self.assertEqual(status["ingest"]["state"], "not-configured")
        self.assertEqual(status["replicate"]["state"], "worker-no-http-surface")
        self.assertIsNone(DataPlane(environ={}).run_manifest(str(uuid4())))

    def test_status_ready_and_unavailable(self):
        p = plane({"ingest": FakeEndpoint(),
                   "archive": FakeEndpoint(fail=ConnectionError("partition"))})
        status = p.status()
        self.assertTrue(status["ingest"]["ready"])
        self.assertEqual(status["archive"]["state"], "unavailable")
        self.assertEqual(status["replay"]["state"], "not-configured")

    def test_manifest_order_and_404_fallthrough(self):
        run = str(uuid4())
        p = plane({"replay": FakeEndpoint(),
                   "archive": FakeEndpoint(manifest={"runId": run}),
                   "ingest": FakeEndpoint(manifest={"runId": "wrong"})})
        result = p.run_manifest(run)
        self.assertEqual(result["source"], "archive")
        self.assertEqual(result["manifest"], {"runId": run})

    def test_manifest_all_unavailable_is_not_absent(self):
        p = plane({"replay": FakeEndpoint(fail=TimeoutError())})
        result = p.run_manifest(str(uuid4()))
        self.assertIsNone(result["source"])
        self.assertIn("replay", result["errors"])

    def test_manifest_rejects_noncanonical_id(self):
        with self.assertRaises(ValueError):
            plane({}).run_manifest("not-a-uuid")


class WriterGuardTest(TestCase):
    def test_default_local_allows(self):
        DataPlane(environ={}).require_local_writer("replay delete")

    def test_data_plane_refuses_local_write(self):
        p = DataPlane(environ={"AW_HIL_DATA_WRITER": "data-plane"})
        with self.assertRaises(PermissionError):
            p.require_local_writer("replay delete")
        self.assertEqual(p.status()["writer"], "data-plane")

    def test_unknown_mode_fails_closed(self):
        p = DataPlane(environ={"AW_HIL_DATA_WRITER": "both"})
        with self.assertRaises(ValueError):
            p.require_local_writer("archive create")
        self.assertEqual(p.status()["writer"], "invalid")
