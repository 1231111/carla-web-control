
# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_carla_versions.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

import asyncio
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException, Request
from app import carla_versions as versions


def request(origin="http://127.0.0.1:5173"):
    return Request({"type": "http", "method": "POST", "path": "/", "headers": [(b"origin", origin.encode())],
                    "scheme": "http", "query_string": b"", "server": ("127.0.0.1", 8000),
                    "client": ("127.0.0.1", 1234)})


class VersionsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.service = versions.LocalCarlaVersions()
        self.run_active = Mock(return_value=False)
        self.permission = Mock(return_value={"id": "operator"})
        self.audit = Mock()
        routes = versions.create_version_router(lambda value: value, self.permission,
                                              self.run_active, self.audit, self.service).routes
        self.select = routes[1].endpoint
        self.manifest = patch.object(versions, "_manifest", return_value=({"0.9": Path("installed")}, "1.0", Path("state")))
        self.manifest.start()
        self.addCleanup(self.manifest.stop)

    async def test_list_uses_native_version_and_keeps_preference_separate(self):
        with patch.object(versions, "running_version", return_value="0.9.16"):
            value = self.service.status()
        self.assertEqual(value["selectedVersion"], "1.0")
        self.assertEqual(value["runningVersion"], "0.9.16")
        self.assertEqual(value["versions"], [{"version": "1.0", "installed": False}, {"version": "0.9", "installed": True}])
        self.assertIsNone(value["operation"])

    async def test_reject_uninstalled_active_and_foreign_origin_without_launch(self):
        for family, active, origin, status in [("1.0", False, "http://localhost:5173", 409),
                ("0.9", True, "http://localhost:5173", 409), ("0.9", False, "https://foreign.invalid", 403)]:
            self.run_active.return_value = active
            with self.subTest(family=family, active=active, origin=origin), self.assertRaises(HTTPException) as err:
                await self.select(versions.Selection(version=family), request(origin))
            self.assertEqual(err.exception.status_code, status)
        self.assertIsNone(self.service.task)
        self.audit.assert_not_called()

    async def test_switch_is_single_flight_and_reports_failure(self):
        done = asyncio.Event()
        async def wait(*args):
            await done.wait()
        with patch.object(self.service, "_switch", AsyncMock(side_effect=wait)), patch.object(versions, "running_version", return_value=None):
            value = await self.select(versions.Selection(version="0.9"), request())
            self.assertEqual(value["operation"]["state"], "switching")
            with self.assertRaises(HTTPException) as err:
                await self.select(versions.Selection(version="0.9"), request())
            self.assertEqual(err.exception.status_code, 409)
            done.set()
            await self.service.task
        self.audit.assert_called_once()
        with patch.object(self.service, "_launch", side_effect=RuntimeError("active native lease")):
            self.service.submit("0.9", Path("state"))
            await self.service.task
        self.assertEqual(self.service.operation, {"state": "failed", "targetVersion": "0.9", "message": "active native lease"})
