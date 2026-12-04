"""Exercise the import router with a temporary scenario library and no engine."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from urllib.parse import urlencode
from unittest.mock import Mock

from fastapi import FastAPI, HTTPException

from app.standard_scene_files import StandardSceneFiles, create_standard_scene_router, inspect_xml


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
        self.app = FastAPI()
        self.app.include_router(create_standard_scene_router(self.directory, lambda data: data, self.permission, self.audit))
        self.url = "/api/v1/scenarios/source-files"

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
