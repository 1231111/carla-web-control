"""OpenDRIVE admission and job receipts with no live CARLA or background startup."""
from __future__ import annotations

import asyncio
import hashlib
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
import uuid

from fastapi import FastAPI

from backend.application.runtime.execution_kernel import ExecutionError
from backend.application.runtime.opendrive_loads import (
    MAX_OPENDRIVE_BYTES, OpenDriveLoads, inspect_opendrive, replace_generated_world,
)
from backend.interfaces.http.engine_execution_controller import create_engine_execution_router


MAP = (b'<OpenDRIVE><header revMajor="1" revMinor="4"/><road id="1" length="40" junction="-1">'
       b'<planView><geometry s="0" x="0" y="0" hdg="0" length="40"><line/></geometry></planView>'
       b'<lanes><laneSection s="0"><center><lane id="0" type="none" level="false"/></center>'
       b'</laneSection></lanes></road></OpenDRIVE>')
SHA = hashlib.sha256(MAP).hexdigest()
KEY = "isolated-test-execution-credential-32"


class OpenDriveLoadTests(unittest.TestCase):
    def setUp(self):
        self.expected = {"gatewayId": str(uuid.uuid4()),
                         "source": {"worldId": "18446744073709551615", "egoId": 4, "cameraId": 17},
                         "sensors": [{"kind": "camera", "sensorId": 17, "parentId": 4, "generation": 2}]}
        self.request_id = str(uuid.uuid4())
        self.world = {"worldId": "21", "mapName": "OpenDriveMap", "opendriveSha256": SHA}
        self.replace = Mock(return_value=self.world)
        self.operation = {"id": "op-original", "status": "queued", "result": None}
        self.job = None

        def enqueue(name, _detail, job):
            self.assertEqual(name, "opendrive")
            self.job = job
            return {"operation": self.operation}

        self.enqueue = Mock(side_effect=enqueue)
        self.loads = OpenDriveLoads(lambda: {**self.expected, "connected": self.expected["source"]["egoId"] is not None},
                                    self.enqueue, self.replace)

    def complete(self):
        self.operation["status"] = "running"
        self.assertEqual(self.loads.get(self.request_id, SHA)["status"], "running")
        self.operation["result"] = self.job()
        self.operation["status"] = "succeeded" if self.operation["result"]["ok"] else "failed"

    def test_idempotency_and_no_write_receipt_survive_source_replacement(self):
        admitted = self.loads.submit(self.request_id, SHA, MAP, self.expected)
        self.assertEqual(admitted, {"requestId": self.request_id, "operationId": "op-original", "sha256": SHA,
                                    "status": "pending", "code": None, "world": None})
        self.assertEqual(self.loads.submit(self.request_id, SHA, MAP, self.expected), admitted)
        self.complete()
        original_source = self.expected
        self.expected = {**original_source, "source": {"worldId": "21", "egoId": None, "cameraId": None}, "sensors": []}
        receipt = self.loads.get(self.request_id, SHA)
        self.assertEqual((receipt["status"], receipt["world"]), ("succeeded", self.world))
        self.assertEqual(self.loads.submit(self.request_id, SHA, MAP, original_source), receipt)
        with self.assertRaisesRegex(ExecutionError, "already used"):
            self.loads.submit(self.request_id, SHA, MAP, self.expected)
        self.enqueue.assert_called_once()
        self.replace.assert_called_once()

    def test_changed_sensor_generation_is_rejected_while_queued(self):
        self.loads.submit(self.request_id, SHA, MAP, self.expected)
        self.expected["sensors"][0]["generation"] += 1
        self.complete()
        receipt = self.loads.get(self.request_id, SHA)
        self.assertEqual((receipt["status"], receipt["code"], receipt["world"]), ("rejected", "source_changed", None))
        self.replace.assert_not_called()

    def test_ambiguous_native_replacement_keeps_read_only_receipt_and_blocks_retries(self):
        self.replace.return_value = None
        self.loads.submit(self.request_id, SHA, MAP, self.expected)
        self.complete()
        self.assertEqual(self.loads.get(self.request_id, SHA)["status"], "unknown")
        self.assertEqual(self.loads.submit(self.request_id, SHA, MAP, self.expected)["status"], "unknown")
        with self.assertRaisesRegex(ExecutionError, "Reconcile"):
            self.loads.submit(str(uuid.uuid4()), SHA, MAP, self.expected)
        self.replace.assert_called_once()

    def test_spectator_source_is_supported_but_only_when_identity_matches(self):
        self.expected["source"].update(egoId=None, cameraId=9)
        self.expected["sensors"] = [{"kind": "camera", "sensorId": None, "parentId": None, "generation": None}]
        self.loads.submit(self.request_id, SHA, MAP, self.expected)
        self.complete()
        self.assertEqual(self.loads.get(self.request_id, SHA)["status"], "succeeded")

    def test_validate_input_xml_and_semantic_digest(self):
        text, digest = inspect_opendrive(MAP)
        self.assertEqual(text.encode("utf-8"), MAP)
        self.assertEqual(digest, inspect_opendrive(MAP.replace(b"><", b">\n  <"))[1])
        for malformed in (b'<!DOCTYPE map SYSTEM "x"><OpenDRIVE/>', MAP.replace(b'revMajor="1"', b'revMajor="2"'),
                          MAP.replace(b'length="40"', b'length="nan"'),
                          MAP.replace(b'<line/>', b'<unknown/>'), MAP[:-1],
                          b'<OpenSCENARIO/>', b'\x80', b'x' * (MAX_OPENDRIVE_BYTES + 1)):
            with self.subTest(length=len(malformed)), self.assertRaises(ExecutionError):
                inspect_opendrive(malformed)

    def test_native_requires_same_world_and_readback_map_equivalence(self):
        old = SimpleNamespace(id=1, get_settings=lambda: SimpleNamespace(synchronous_mode=False))
        xml, semantic = inspect_opendrive(MAP)
        server_bytes = MAP.replace(b"><", b">\n  <")
        new = SimpleNamespace(id=2, get_settings=old.get_settings,
                              get_map=lambda: SimpleNamespace(name="native", to_opendrive=server_bytes.decode))
        adopted = Mock()
        client = SimpleNamespace(get_world=Mock(side_effect=(old, new)), generate_opendrive_world=Mock(return_value=new))
        result = replace_generated_world(client, old, xml, SHA, semantic, adopted)
        self.assertEqual(result, {"worldId": "2", "mapName": "native",
                                  "opendriveSha256": hashlib.sha256(server_bytes).hexdigest()})
        client.generate_opendrive_world.assert_called_once_with(xml)
        adopted.assert_called_once_with(new, "native")
        # A stale precheck must not submit the generation at all.
        client.get_world.reset_mock(side_effect=True)
        client.get_world.return_value = new
        client.generate_opendrive_world.reset_mock()
        with self.assertRaisesRegex(ExecutionError, "changed before"):
            replace_generated_world(client, old, xml, SHA, semantic, adopted)
        client.generate_opendrive_world.assert_not_called()

    def test_native_timeout_quarantines_old_handles(self):
        old = SimpleNamespace(id=1, get_settings=lambda: SimpleNamespace(synchronous_mode=False))
        xml, semantic = inspect_opendrive(MAP)
        adopted = Mock()
        client = SimpleNamespace(get_world=Mock(return_value=old),
                                 generate_opendrive_world=Mock(side_effect=TimeoutError))
        self.assertIsNone(replace_generated_world(client, old, xml, SHA, semantic, adopted))
        adopted.assert_called_once_with(None, None)

    def test_unsubscribe_not_attempted_until_all_native_prechecks_succeed(self):
        for mode in ("synchronous", "new-world", "lost-owner"):
            with self.subTest(mode=mode):
                old = SimpleNamespace(id=1, get_settings=lambda: SimpleNamespace(synchronous_mode=mode == "synchronous"))
                current = SimpleNamespace(id=2) if mode == "new-world" else old
                client = SimpleNamespace(get_world=Mock(return_value=current), generate_opendrive_world=Mock())
                prepare, adopt = Mock(), Mock()
                guard = Mock(side_effect=ExecutionError("source_changed", "lost") if mode == "lost-owner" else None)
                with self.assertRaises(ExecutionError):
                    replace_generated_world(client, old, MAP.decode(), SHA, "unused", adopt,
                                            guard=guard, prepare_streams=prepare)
                prepare.assert_not_called()
                client.generate_opendrive_world.assert_not_called()
                adopt.assert_not_called()

    def test_partial_unsubscribe_cannot_generate_or_retry(self):
        for mode in ("timeout", "ownership", "native-world"):
            with self.subTest(mode=mode):
                old = SimpleNamespace(id=1, get_settings=lambda: SimpleNamespace(synchronous_mode=False))
                client = SimpleNamespace(get_world=Mock(return_value=old), generate_opendrive_world=Mock())
                first, second, guard, adopt = Mock(is_listening=True), Mock(is_listening=True), Mock(), Mock()
                def stop():
                    first.is_listening = False
                    if mode == "timeout":
                        raise TimeoutError()
                    if mode == "ownership":
                        guard.side_effect = ExecutionError("source_changed", "lost")
                    if mode == "native-world":
                        client.get_world.return_value = SimpleNamespace(id=2)
                first.stop.side_effect = stop
                self.assertIsNone(replace_generated_world(client, old, MAP.decode(), SHA, "unused", adopt,
                                  guard=guard, prepare_streams=lambda current: [first, second]))
                first.stop.assert_called_once_with()
                second.stop.assert_not_called()
                client.generate_opendrive_world.assert_not_called()
                adopt.assert_called_once_with(None, None)

    def test_http_uses_service_auth_and_bounded_raw_body(self):
        app = FastAPI()
        app.include_router(create_engine_execution_router(Mock(), execution_key=KEY, enabled=True,
                                                          opendrive_loads=self.loads))
        path = f"/api/engine/execution/maps/opendrive/{SHA}/{self.request_id}"
        credential = {"X-AIStar-Execution-Key": KEY}
        headers = {**credential, "X-AIStar-Expected-Gateway": json.dumps(self.expected), "Content-Type": "application/xml"}
        async def call(method, sent_headers, content=b""):
            messages = []
            async def receive():
                return {"type": "http.request", "body": content, "more_body": False}
            async def send(message):
                messages.append(message)
            await app({"type": "http", "method": method, "path": path, "query_string": b"",
                       "headers": [(key.lower().encode(), value.encode()) for key, value in sent_headers.items()]},
                      receive, send)
            return messages[0]["status"], json.loads(messages[1]["body"])
        self.assertEqual(asyncio.run(call("POST", {}, MAP))[0], 401)
        self.assertEqual(asyncio.run(call("GET", credential))[0], 404)
        self.assertEqual(asyncio.run(call("POST", headers, MAP + b"x"))[1]["code"], "opendrive_digest_mismatch")
        self.assertEqual(asyncio.run(call("POST", headers, b"x" * (MAX_OPENDRIVE_BYTES + 1)))[0], 413)
        status, response = asyncio.run(call("POST", headers, MAP))
        self.assertEqual((status, response["status"]), (200, "pending"))
        self.assertEqual(asyncio.run(call("GET", credential)), (200, response))


if __name__ == "__main__":
    unittest.main()
