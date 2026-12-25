"""Exercise the import router with a temporary scenario library and no engine."""

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_standard_scene_files.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from urllib.parse import urlencode
from unittest.mock import ANY, AsyncMock, Mock, patch
import uuid
from zipfile import ZipFile

from fastapi import FastAPI, HTTPException

from app.standard_scene_files import StandardSceneFiles, create_standard_scene_router, inspect_xml
from app.engine_gateway import EngineGatewayError, GatewayMapRejected, GatewayOutcomeUnknown, MAX_OPENDRIVE_EXECUTION_BYTES
from app import main


ROAD = b'<?xml version="1.0"?>\r\n<OpenDRIVE><header revMajor="1" revMinor="04"/><road id="1"/><junction id="2"/></OpenDRIVE>'
SCENARIO = (b'<OpenSCENARIO><FileHeader revMajor="1" revMinor="2"/>'
            b'<RoadNetwork><LogicFile filepath="town.xodr"/></RoadNetwork>'
            b'<Entities><ScenarioObject name="walker"/></Entities><Storyboard><Story name="crossing"/></Storyboard></OpenSCENARIO>')


class SourceFilesTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.audit = Mock()
        self.permission = Mock(return_value={"id": "operator"})
        self.map_request = AsyncMock()
        self.current_map_source = AsyncMock()
        self.app = FastAPI()
        self.app.include_router(create_standard_scene_router(self.directory, lambda data: data, self.permission, self.audit,
            map_request=self.map_request, current_map_source=self.current_map_source))
        self.url = "/api/v1/scenarios/source-files"
        self.request_id = str(uuid.uuid4())
        self.source_id = hashlib.sha256(ROAD).hexdigest()
        self.expected = {"gatewayId": str(uuid.uuid4()), "source": {"worldId": "1844674407370955161", "egoId": None,
            "cameraId": None}, "sensors": []}
        self.current_map_source.return_value = {"gatewayId": self.expected["gatewayId"], "worldId": "22"}

    async def request(self, method, path="", *, name=None, raw=b""):
        messages = []
        async def receive():
            return {"type": "http.request", "body": raw, "more_body": False}
        async def send(message):
            messages.append(message)
        await self.app({"type": "http", "http_version": "1.1", "method": method, "scheme": "http",
                        "path": self.url + path, "query_string": urlencode({"name": name}).encode() if name else b"",
                        "headers": [], "client": ("test", 80), "server": ("test", 80)}, receive, send)
        status = messages[0]["status"]
        body = b"".join(row.get("body", b"") for row in messages[1:])
        headers = dict(messages[0]["headers"])
        return status, body if "original" in path else json.loads(body), headers

    async def test_import_restart_list_download_exact_original_and_duplicate(self):
        status, summary, _ = await self.request("POST", name="测试.xodr", raw=ROAD)
        self.assertEqual(status, 200, summary)
        self.assertEqual((summary["roads"], summary["junctions"], summary["revision"]), (1, 1, "1.4"))
        self.assertEqual(summary["id"], hashlib.sha256(ROAD).hexdigest())
        self.assertEqual(StandardSceneFiles(self.directory).list(), [summary])
        _, duplicate, _ = await self.request("POST", name="other.xodr", raw=ROAD)
        self.assertEqual(duplicate, summary)
        self.assertEqual((await self.request("GET"))[1]["files"], [summary])
        _, downloaded, headers = await self.request("GET", "/" + summary["id"] + "/original")
        self.assertEqual(downloaded, ROAD)
        self.assertIn(b"attachment;", headers[b"content-disposition"])
        self.assertEqual(self.audit.call_count, 2)

    async def test_xosc_reports_file_reference_entities_and_stories(self):
        status, summary, _ = await self.request("POST", name="crossing.xosc", raw=SCENARIO)
        self.assertEqual(status, 200)
        self.assertEqual((summary["mapReference"], summary["entities"], summary["stories"]), ("town.xodr", 1, 1))

    def load_path(self, source_id=None):
        return f"/{source_id or self.source_id}/load-opendrive"

    def load_body(self):
        return json.dumps({"requestId": self.request_id, "expectedGateway": self.expected}).encode()

    def engine_receipt(self, status="pending"):
        return {"requestId": self.request_id, "operationId": "op-abcde01234", "sha256": self.source_id,
                "status": status, "code": None, "world": None}

    async def test_executing_open_drive_reads_original_sha_and_only_explicit_post_writes(self):
        await self.request("POST", name="testing.xodr", raw=ROAD)
        await self.request("GET")
        self.map_request.assert_not_awaited()
        self.map_request.return_value = self.engine_receipt()
        status, response, _ = await self.request("POST", self.load_path(), raw=self.load_body())
        self.assertEqual((status, response["status"]), (200, "pending"))
        self.map_request.assert_awaited_once_with("POST", self.source_id, self.request_id, body=ROAD,
                                                  expected_gateway=self.expected)
        self.permission.assert_called_with(ANY, "write")
        terminal = {**response, "status": "succeeded", "world": {"worldId": "22", "mapName": "OpenDriveMap",
            "opendriveSha256": "a" * 64}}
        self.map_request.return_value = terminal
        status, response, headers = await self.request("GET", f"{self.load_path()}/{self.request_id}")
        self.assertEqual((status, response), (200, terminal))
        self.assertEqual(headers[b"cache-control"], b"no-store")
        self.map_request.assert_awaited_with("GET", self.source_id, self.request_id)

    async def test_success_requires_new_and_current_world_and_never_reposts(self):
        await self.request("POST", name="testing.xodr", raw=ROAD)
        receipt = {**self.engine_receipt("succeeded"), "world": {"worldId": self.expected["source"]["worldId"],
            "mapName": "OpenDriveMap", "opendriveSha256": "a" * 64}}
        self.map_request.return_value = receipt
        for actual in (self.expected["source"]["worldId"], "22"):
            self.current_map_source.return_value = {"gatewayId": self.expected["gatewayId"], "worldId": actual}
            if actual != self.expected["source"]["worldId"]:
                receipt["world"]["worldId"] = "21"
            status, response, _ = await self.request("POST", self.load_path(), raw=self.load_body())
            self.assertEqual((status, response["requestId"], response["status"], response["world"]),
                             (200, self.request_id, "unknown", None))
        self.current_map_source.side_effect = EngineGatewayError("gateway_unreachable", "read timed out")
        path = f"{self.load_path()}/{self.request_id}"
        status, response, _ = await self.request("GET", path)
        self.assertEqual((status, response["requestId"], response["code"], response["world"]),
                         (200, self.request_id, "opendrive_world_unconfirmed", None))
        self.current_map_source.side_effect = None
        self.current_map_source.return_value["worldId"] = "21"
        status, response, _ = await self.request("GET", path)
        self.assertEqual((status, response), (200, receipt))
        self.assertEqual([call.args[0] for call in self.map_request.await_args_list], ["POST", "POST", "GET", "GET"])

    async def test_direct_success_from_a_different_gateway_is_unconfirmed(self):
        await self.request("POST", name="testing.xodr", raw=ROAD)
        self.map_request.return_value = {**self.engine_receipt("succeeded"),
            "world": {"worldId": "22", "mapName": "OpenDriveMap", "opendriveSha256": "a" * 64}}
        self.current_map_source.return_value["gatewayId"] = str(uuid.uuid4())
        status, response, _ = await self.request("POST", self.load_path(), raw=self.load_body())
        self.assertEqual((status, response["status"], response["code"]), (200, "unknown", "opendrive_world_unconfirmed"))

    async def test_separate_archive_limit_and_no_xosc_or_tampered_source_write(self):
        large = ROAD.replace(b"</OpenDRIVE>", b"<!--" + b" " * MAX_OPENDRIVE_EXECUTION_BYTES + b"--></OpenDRIVE>")
        status, archive, _ = await self.request("POST", name="large.xodr", raw=large)
        self.assertEqual(status, 200)
        status, _, _ = await self.request("POST", self.load_path(archive["id"]), raw=self.load_body())
        self.assertEqual(status, 413)
        _, xosc, _ = await self.request("POST", name="offline.xosc", raw=SCENARIO)
        status, _, _ = await self.request("POST", self.load_path(xosc["id"]), raw=self.load_body())
        self.assertEqual(status, 400)
        _, original, _ = await self.request("POST", name="valid.xodr", raw=ROAD)
        with ZipFile(self.directory / (self.source_id + ".zip"), "w") as tampered:
            tampered.writestr("summary.json", json.dumps(original))
            tampered.writestr("original", ROAD.replace(b'id="1"', b'id="3"'))
        status, _, _ = await self.request("POST", self.load_path(), raw=self.load_body())
        self.assertEqual(status, 400)
        self.map_request.assert_not_awaited()

    async def test_unknown_receipt_preserves_operation_id_and_known_rejections_stay_known(self):
        await self.request("POST", name="testing.xodr", raw=ROAD)
        self.map_request.side_effect = GatewayOutcomeUnknown()
        status, response, _ = await self.request("POST", self.load_path(), raw=self.load_body())
        self.assertEqual((status, response["requestId"], response["status"]), (200, self.request_id, "unknown"))
        self.map_request.side_effect = GatewayMapRejected("opendrive_operation_not_found", 404)
        status, response, _ = await self.request("GET", f"{self.load_path()}/{self.request_id}")
        self.assertEqual((status, response["detail"]), (404, "opendrive_operation_not_found"))
        self.map_request.side_effect = GatewayMapRejected("source_changed", 409)
        status, response, _ = await self.request("POST", self.load_path(), raw=self.load_body())
        self.assertEqual((status, response["detail"]), (409, "source_changed"))

    async def test_invalid_identity_and_missing_permissions_never_forward(self):
        await self.request("POST", name="testing.xodr", raw=ROAD)
        self.expected["source"]["egoId"] = True
        status, _, _ = await self.request("POST", self.load_path(), raw=self.load_body())
        self.assertEqual(status, 400)
        self.permission.side_effect = HTTPException(403, "forbidden")
        status, _, _ = await self.request("POST", self.load_path(), raw=self.load_body())
        self.assertEqual(status, 403)
        self.map_request.assert_not_awaited()

    async def test_management_run_or_version_guard_blocks_post_while_read_only_reconciliation_remains_available(self):
        manager = main.EngineManager()
        upstream = AsyncMock()
        with patch.object(main, "manager", manager), patch.object(main.gateway_client, "opendrive_request", upstream), \
                patch.object(main, "gateway_execution_enabled", return_value=True):
            for record in ({"state": "RUNNING"}, {"state": "STOPPED", "gatewayExecution": {"lease": {}}},
                           {"state": "CREATED", "gatewayOutcomeUnknown": True}):
                manager.run_record = record
                with self.assertRaises(HTTPException) as error:
                    await main._request_opendrive_operation("POST", self.source_id, self.request_id)
                self.assertEqual(error.exception.status_code, 409)
            upstream.assert_not_awaited()
            await main._request_opendrive_operation("GET", self.source_id, self.request_id)
            upstream.assert_awaited_once_with("GET", self.source_id, self.request_id)

    async def test_invalid_file_and_forbidden_write_do_not_persist_or_audit(self):
        for name, raw in [("test.xosc", ROAD), ("test.xodr", b"<OpenDRIVE>"), ("test.xosc", b"<OpenSCENARIO/>")]:
            status, _, _ = await self.request("POST", name=name, raw=raw)
            self.assertEqual(status, 400)
        self.permission.side_effect = HTTPException(403, "forbidden")
        status, _, _ = await self.request("POST", name="file.xodr", raw=ROAD)
        self.assertEqual(status, 403)
        self.assertEqual(list(self.directory.iterdir()), [])
        self.audit.assert_not_called()

    async def test_empty_road_duplicate_header_and_dtd_rejected(self):
        for data in [b'<OpenDRIVE><header revMajor="1" revMinor="2"/></OpenDRIVE>',
                     ROAD.replace(b'<road id="1"/>', b'<header revMajor="1" revMinor="4"/><road id="1"/>'),
                     b'<!DOCTYPE OpenDRIVE><OpenDRIVE/>']:
            with self.assertRaises(ValueError):
                inspect_xml("test.xodr", data)
