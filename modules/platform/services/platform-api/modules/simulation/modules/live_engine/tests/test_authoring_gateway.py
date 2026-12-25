"""Preparation/staging wire boundaries; no native calls or listening services."""

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_authoring_gateway.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

from copy import deepcopy
from hashlib import sha256
import json
import unittest
from unittest.mock import AsyncMock, patch
import uuid

from app.engine_gateway import (EngineGatewayClient, EngineGatewayError, GatewayOutcomeUnknown,
                                validate_preparation_source, encode_execution_body)
from app.authoring_execution import SUPPORT, plan_hash


def preparation():
    value = {"schemaVersion": "aw-hil.authoring-preparation-source/1", "gatewayId": str(uuid.uuid4()),
        "worldConnected": True, "source": {"worldId": "12345678901234567890", "egoId": None, "cameraId": None},
        "sensors": [], "clock": {"frame": 12, "simulationTime": .6},
        "map": {"name": "fixture-map", "opendriveSha256": "b" * 64}, "inventorySha256": "a" * 64,
        "ownedStreamIds": [], "capabilities": {"authoringPreparation": True, "runLifecycle": True,
            "synchronousStep": True, "pause": True, "support": deepcopy(SUPPORT)}}
    value["evidenceSha256"] = plan_hash(value)
    return value


class SourceBoundaryTests(unittest.TestCase):
    def test_world_without_ego_uses_separate_protocol(self):
        value = preparation()
        self.assertEqual(value, validate_preparation_source(value))
        self.assertNotIn("connected", value)
        self.assertIsNone(value["source"]["egoId"])

    def test_bad_source_hash_types_and_duplicate_streams_fail_closed(self):
        changes = [lambda value: value.update(evidenceSha256="0" * 64),
            lambda value: value["source"].update(egoId=True),
            lambda value: value["source"].update(worldId=123),
            lambda value: value.update(ownedStreamIds=[1, 1]),
            lambda value: value.update(ownedStreamIds=[{}]),
            lambda value: value["clock"].update(frame=False),
            lambda value: value["capabilities"].update(authoringPreparation=1)]
        for change in changes:
            with self.subTest(change=change):
                value = preparation()
                change(value)
                if value.get("evidenceSha256") != "0" * 64:
                    value["evidenceSha256"] = plan_hash({key: item for key, item in value.items() if key != "evidenceSha256"})
                with self.assertRaises(EngineGatewayError):
                    validate_preparation_source(value)

    def test_normal_command_budget_stays_64_kib(self):
        with self.assertRaises(EngineGatewayError):
            encode_execution_body({"body": "x" * 65536})

    def test_optional_segmented_domain_is_exact_and_uniform_source_stays_readable(self):
        from app.authoring_run_contract_v1 import SEGMENTED_AUTHORING_SUPPORT
        value = preparation()
        self.assertEqual(value, validate_preparation_source(value))
        value["capabilities"]["segmentedAuthoringSupport2"] = deepcopy(SEGMENTED_AUTHORING_SUPPORT)
        value["evidenceSha256"] = plan_hash({key: item for key, item in value.items() if key != "evidenceSha256"})
        self.assertEqual(value, validate_preparation_source(value))
        value["capabilities"]["segmentedAuthoringSupport2"]["segmentedRoadMu"] = False
        value["evidenceSha256"] = plan_hash({key: item for key, item in value.items() if key != "evidenceSha256"})
        with self.assertRaises(EngineGatewayError): validate_preparation_source(value)


class InputBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_preparation_reader_calls_only_fixed_empty_read_protocol(self):
        client = EngineGatewayClient("http://fixture.invalid")
        source = preparation()
        with patch.object(client, "execute_request", AsyncMock(return_value=source)) as wire:
            self.assertEqual(source, await client.preparation_source())
        wire.assert_awaited_once_with("POST", "/api/engine/execution/preparation-source", {})

    async def test_large_plan_stages_through_separate_bounded_put(self):
        client = EngineGatewayClient("http://fixture.invalid")
        raw = json.dumps({"fixture": "x" * 70000}).encode()
        digest = sha256(raw).hexdigest()
        lease = str(uuid.uuid4())
        receipt = {"kind": "plan", "sha256": digest, "bytes": len(raw), "stored": True, "replayed": False}
        with patch.object(client, "_execution_request", AsyncMock(return_value=receipt)) as wire:
            self.assertEqual(receipt, await client.stage_authoring_input(lease, 2, digest, "plan", raw))
        wire.assert_awaited_once_with("PUT", f"/api/engine/execution/authoring-inputs/{lease}/2/{digest}?kind=plan", raw, authoring_kind="plan")

    async def test_invalid_stage_digest_kind_fence_and_size_never_send(self):
        client = EngineGatewayClient("http://fixture.invalid")
        raw = b"<OpenDRIVE/>"
        digest = sha256(raw).hexdigest()
        lease = str(uuid.uuid4())
        cases = [(lease, 2, "0" * 64, "road", raw), (lease, True, digest, "road", raw),
            (lease, 2, digest, "script", raw), ("not-a-uuid", 2, digest, "road", raw),
            (lease, 2, digest, "road", b"x" * (2 * 1024 * 1024 + 1))]
        with patch.object(client, "_execution_request", AsyncMock()) as wire:
            for args in cases:
                with self.subTest(args=args[:4]), self.assertRaises(EngineGatewayError):
                    await client.stage_authoring_input(*args)
            wire.assert_not_awaited()

    async def test_unconfirmed_staging_ack_never_authorizes_initialize(self):
        client = EngineGatewayClient("http://fixture.invalid")
        raw = b"<OpenDRIVE/>"
        digest = sha256(raw).hexdigest()
        receipt = {"kind": "road", "sha256": digest, "bytes": len(raw), "stored": True, "replayed": False}
        for key, bad in [("sha256", "0" * 64), ("stored", 1), ("bytes", len(raw) + 1), ("replayed", "false")]:
            with self.subTest(key=key), patch.object(client, "_execution_request", AsyncMock(return_value={**receipt, key: bad})):
                with self.assertRaises(GatewayOutcomeUnknown):
                    await client.stage_authoring_input(str(uuid.uuid4()), 2, digest, "road", raw)
