"""Isolated protocol/fault checks. Native substitutes are not CARLA evidence."""
import asyncio
from copy import deepcopy
from hashlib import sha256
from functools import wraps
import json
from pathlib import Path
from types import SimpleNamespace as NS
import time
import uuid

import pytest
from fastapi import FastAPI

from application.runtime.content_pack_backend import ContentPackBackend
from application.runtime.content_pack_manifest import validate_pack
from application.runtime.carla_runtime_provider import CarlaRuntimeProvider
from application.runtime.execution_kernel import ExecutionError
from application.runtime.execution_service import ExecutionService
from application.runtime.mutation_gate import MutationGate
from interfaces.http.engine_execution_controller import create_engine_execution_router
from tests.test_authoring_execution_http import asgi


KEY = "isolated-content-pack-execution-credential-32-chars"
MODEL = "vehicle.test_pack.custom"


def async_case(operation):
    @wraps(operation)
    def run(*args, **kwargs):
        return asyncio.run(operation(*args, **kwargs))
    return run


class Blueprint:
    def __init__(self, value): self.id = value


class Native:
    def __init__(self, root):
        self.root = root
        self.packs, self.blueprints, self.writes = [], ["sensor.camera.rgb"], []
        self.unknown_mount = self.wrong_blueprints = self.unknown_unmount = False
        self.controls_active = False
        self.synchronous = False
        self.foreign = []
        self.world = NS(id=11, get_settings=lambda: NS(synchronous_mode=self.synchronous),
                        get_blueprint_library=lambda: [Blueprint(value) for value in self.blueprints],
                        get_actors=lambda: self.foreign)
    def get_world(self): return self.world
    def get_client_version(self): return "1.0.0"
    def get_server_version(self): return "1.0.0"
    def get_content_packs(self): return [NS(**deepcopy(row)) for row in self.packs]
    def mount_content_pack(self, path):
        self.writes.append(("mount", path))
        row = {"name": "TestPack", "version": "1.0.0", "base_release": "carla-1.0-Windows",
               "path": path, "mounted": True, "maps": []}
        self.packs = [row]
        if not self.wrong_blueprints: self.blueprints.append(MODEL)
        if self.unknown_mount: raise RuntimeError("isolated acknowledgement lost")
        return NS(**row)
    def unmount_content_pack(self, name):
        self.writes.append(("unmount", name))
        self.packs[0]["mounted"] = False
        if self.unknown_unmount: raise RuntimeError("isolated unmount acknowledgement lost")
        return True


def cooked_pack(root):
    pack = root / "TestPack"
    (pack / "Content/Paks/Windows").mkdir(parents=True)
    pak = pack / "Content/Paks/Windows/TestPack.pak"
    pak.write_bytes(b"isolated-protocol-fixture-not-real-unreal-pak")
    manifest = {"name": "TestPack", "version": "1.0.0", "carla_version": "1.0.0",
                "base_release": "carla-1.0-Windows", "engine": {"version": "5.8.0", "commit": "fixture"},
                "platform": "Windows", "maps": [], "catalogs": [],
                "files": {pak.relative_to(pack).as_posix(): "sha256:" + sha256(pak.read_bytes()).hexdigest()}}
    raw = json.dumps(manifest).encode()
    (pack / "carla-pack.json").write_bytes(raw)
    return {"relativePath": "TestPack", "manifestSha256": sha256(raw).hexdigest(), "targetCarlaVersion": "1.0.0",
            "baseRelease": manifest["base_release"], "name": "TestPack", "version": "1.0.0"}


class Fixture:
    def __init__(self, root):
        self.pack_root = root / "packs"
        self.pack = cooked_pack(self.pack_root)
        self.native = Native(self.pack_root)
        self.source = {"schemaVersion": "aw-hil.authoring-preparation-source/1", "worldConnected": True,
                       "gatewayId": str(uuid.uuid4()), "source": {"worldId": "11", "egoId": None, "cameraId": None},
                       "sensors": [], "clock": {"frame": 1, "simulationTime": 0., "ageMs": 0},
                       "capabilities": {"runLifecycle": True, "contentPacks": True}}
        self.binding = {"runRecordId": str(uuid.uuid4()), "runId": str(uuid.uuid4()), "scenarioVersionId": "asset@1",
                        "sceneSnapshotHash": "a" * 64, "algorithmVersionId": "content-pack-qualification/v1",
                        "algorithmSnapshotHash": "b" * 64, "authoringPlanHash": "c" * 64,
                        **{key: deepcopy(self.source[key]) for key in ("gatewayId", "source", "sensors")}}
        self.runtime = lambda: {"client": self.native, "world": self.native.world, "ego": None,
                               "controlsActive": self.native.controls_active}
        self.backend = ContentPackBackend(read_runtime=self.runtime, carla=NS(),
            receipt_root=root / "receipts", pack_root=self.pack_root, base_release="carla-1.0-Windows", platform="Windows")
        self.gate = MutationGate(lambda: self.source["source"])
        self.service = None
        self.provider = CarlaRuntimeProvider(self.runtime, lambda: {"connected": False}, self.gate,
            lambda: self.service.read_ticket(), control_factory=lambda **kwargs: kwargs, content_pack_backend=self.backend,
            authoring_backend=NS(has_custody=False))
        self.service = ExecutionService(lambda: {"connected": False}, self.provider, self.gate, enabled=True,
            owner_file=root / "owner.json", read_preparation_session=lambda: self.source)
        self.app = FastAPI()
        self.app.include_router(create_engine_execution_router(self.service, execution_key=KEY, enabled=True))
        self.lease = None
    def acquire(self):
        result = self.service.lease({"requestId": str(uuid.uuid4()), "binding": self.binding, "ttl": 120})
        assert result["status"] == "succeeded", result
        self.lease = result["lease"]
    def command(self, action="mount-content-pack", payload=None, command_id=None):
        return {"commandId": command_id or str(uuid.uuid4()), "leaseId": self.lease["leaseId"],
                "fence": self.lease["fence"], "binding": deepcopy(self.binding), "action": action,
                "expectedState": "LEASED", "deadlineAt": time.time() + 25,
                "payload": payload if payload is not None else {"pack": self.pack, "expectedBlueprintIds": [MODEL]}}
    def headers(self): return [(b"x-aistar-execution-key", KEY.encode())]


def test_observation_reads_existing_client_and_never_writes(tmp_path):
    fixture = Fixture(tmp_path)
    value = fixture.service.content_pack_observation({})
    assert value["serverVersion"] == value["clientVersion"] == "1.0.0"
    assert value["contentPacks"] == [] and value["blueprintIds"] == ["sensor.camera.rgb"]
    assert fixture.native.writes == []
    assert fixture.gate.snapshot()["owned"] is False


@async_case
async def test_authenticated_routes_never_read_or_accept_unauthorized_body(tmp_path):
    fixture = Fixture(tmp_path)
    for method, path, raw in (("POST", "/content-packs/observe", b"{}"),
                               ("GET", "/content-packs/receipt/" + str(uuid.uuid4()), b"")):
        for headers in ([], [(b"x-aistar-execution-key", b"wrong")],
                        fixture.headers() + [(b"x-aistar-execution-key", b"wrong")]):
            status, body, consumed = await asgi(fixture.app, method, "/api/engine/execution" + path, raw=raw, headers=headers)
            assert (status, body["code"]) == (401, "unauthorized")
            assert not consumed
    assert not fixture.native.writes


@async_case
async def test_mount_receipt_replay_and_owned_unmount_share_lease_kernel_and_archive_result(tmp_path):
    fixture = Fixture(tmp_path); fixture.acquire()
    command = fixture.command()
    receipt = await fixture.service.command(command)
    assert receipt["status"] == "succeeded", receipt
    evidence = receipt["result"]["contentPack"]
    assert evidence["confirmedBlueprintIds"] == [MODEL]
    assert evidence["binding"] == fixture.binding
    assert len(fixture.native.writes) == 1
    repeated = await fixture.service.command(command)
    assert repeated["replayed"] is True and len(fixture.native.writes) == 1
    fixture.native.mount_content_pack = lambda _path: pytest.fail("receipt GET cannot perform a mount")
    status, durable, _ = await asgi(fixture.app, "GET", "/api/engine/execution/content-packs/receipt/" + command["commandId"], headers=fixture.headers())
    assert status == 200 and durable == evidence
    unmount = await fixture.service.command(fixture.command("unmount-content-pack", {"mountCommandId": command["commandId"]}))
    assert unmount["status"] == "succeeded", unmount
    assert unmount["result"]["contentPack"]["cleanupConfirmed"] is True
    assert [item[0] for item in fixture.native.writes] == ["mount", "unmount"]


@async_case
async def test_lost_mount_reply_retains_unknown_and_original_receipt_after_restart(tmp_path):
    fixture = Fixture(tmp_path); fixture.acquire(); fixture.native.unknown_mount = True
    command = fixture.command()
    result = await fixture.service.command(command)
    assert result["status"] == "unknown", result
    assert fixture.service.status()["lease"]["phase"] == "UNKNOWN"
    assert result["result"]["contentPack"]["nativeWriteAttempted"] is True
    await fixture.service.command(command)
    blocked = await fixture.service.command(fixture.command())
    assert blocked["status"] == "rejected"
    assert len(fixture.native.writes) == 1
    restarted = ContentPackBackend(read_runtime=fixture.runtime, carla=NS(), receipt_root=tmp_path / "receipts",
        pack_root=fixture.pack_root, base_release="carla-1.0-Windows", platform="Windows")
    assert restarted.receipt(command["commandId"])["status"] == "unknown"
    assert len(fixture.native.writes) == 1


@async_case
async def test_native_mount_without_exact_blueprints_is_unknown_and_does_not_claim_ready(tmp_path):
    fixture = Fixture(tmp_path); fixture.acquire(); fixture.native.wrong_blueprints = True
    result = await fixture.service.command(fixture.command())
    assert result["status"] == "unknown"
    assert result["code"] == "content_pack_mount_unconfirmed"
    assert fixture.service.status()["lease"]["phase"] == "UNKNOWN"
    assert len(fixture.native.writes) == 1


@async_case
@pytest.mark.parametrize("condition", ["sync", "control", "foreign", "stale-fence", "blueprint-override", "wrong-base", "corrupt-file"])
async def test_preflight_refusals_do_not_write_native_or_create_false_success(tmp_path, condition):
    fixture = Fixture(tmp_path); fixture.acquire()
    command = fixture.command()
    if condition == "sync": fixture.native.synchronous = True
    if condition == "control": fixture.native.controls_active = True
    if condition == "foreign": fixture.native.foreign = [NS(id=90, type_id="vehicle.foreign")]
    if condition == "stale-fence": command["fence"] += 1
    if condition == "blueprint-override": fixture.native.blueprints.append(MODEL)
    if condition == "wrong-base": fixture.backend.base_release = "other-release"
    if condition == "corrupt-file": (fixture.pack_root / "TestPack/Content/Paks/Windows/TestPack.pak").write_bytes(b"tampered")
    receipt = await fixture.service.command(command)
    assert receipt["status"] == "rejected", receipt
    assert not fixture.native.writes
    assert fixture.service.status()["lease"]["phase"] == "LEASED"


@pytest.mark.parametrize("relative", ["../escape", "/absolute", "C:/outside", "TestPack/../other", "raw.fbx", "raw.glb", "raw.zip"])
def test_raw_models_archives_and_outside_paths_are_refused_before_native(tmp_path, relative):
    fixture = Fixture(tmp_path)
    with pytest.raises(ExecutionError):
        validate_pack(fixture.pack_root, {**fixture.pack, "relativePath": relative},
                      base_release=fixture.backend.base_release, platform="Windows", native_version="1.0.0")
    assert not fixture.native.writes


def test_official_1_0_win64_manifest_matches_native_1_0_0_windows_without_other_version_aliases(tmp_path):
    fixture=Fixture(tmp_path)
    path=fixture.pack_root/'TestPack/carla-pack.json'
    doc=json.loads(path.read_bytes());doc.update(carla_version='1.0',platform='Win64')
    raw=json.dumps(doc).encode();path.write_bytes(raw)
    descriptor={**fixture.pack,'targetCarlaVersion':'1.0','manifestSha256':sha256(raw).hexdigest()}
    directory,checked=validate_pack(fixture.pack_root,descriptor,base_release=fixture.backend.base_release,
        platform='Windows',native_version='1.0.0')
    assert checked['targetCarlaVersion']=='1.0' and directory==path.parent
    for version in ('1.0.1','1.0-dev','1.0.0-custom','0.9.16'):
        with pytest.raises(ExecutionError) as caught:
            validate_pack(fixture.pack_root,descriptor,base_release=fixture.backend.base_release,
                platform='Windows',native_version=version)
        assert caught.value.code=='content_pack_version_mismatch'
    with pytest.raises(ExecutionError) as caught:
        validate_pack(fixture.pack_root,descriptor,base_release=fixture.backend.base_release,
            platform='Linux',native_version='1.0.0')
    assert caught.value.code=='content_pack_platform_mismatch'


@async_case
async def test_unmount_cannot_address_another_operation_or_lease_run(tmp_path):
    fixture = Fixture(tmp_path); fixture.acquire()
    absent = await fixture.service.command(fixture.command("unmount-content-pack", {"mountCommandId": str(uuid.uuid4())}))
    assert absent["status"] == "rejected" and absent["code"] == "content_pack_owner_mismatch"
    assert not fixture.native.writes


@async_case
async def test_observer_does_not_replace_an_owned_source(tmp_path):
    fixture = Fixture(tmp_path); fixture.acquire()
    with pytest.raises(ExecutionError) as error: fixture.service.content_pack_observation({})
    assert error.value.code == "mutation_busy"
    assert not fixture.native.writes


def test_pack_links_extra_files_empty_file_manifest_and_duplicate_json_are_refused(tmp_path):
    fixture = Fixture(tmp_path)
    pack = fixture.pack_root / "TestPack"
    (pack / "unexpected.json").write_text("{}")
    with pytest.raises(ExecutionError) as error:
        validate_pack(fixture.pack_root, fixture.pack, base_release=fixture.backend.base_release, platform="Windows", native_version="1.0.0")
    assert error.value.code == "content_pack_undeclared_file"
    (pack / "unexpected.json").unlink()
    raw = (pack / "carla-pack.json").read_bytes()
    bad = b'{"name":"TestPack",' + raw[1:]
    (pack / "carla-pack.json").write_bytes(bad)
    fixture.pack["manifestSha256"] = sha256(bad).hexdigest()
    with pytest.raises(ExecutionError) as error:
        validate_pack(fixture.pack_root, fixture.pack, base_release=fixture.backend.base_release, platform="Windows", native_version="1.0.0")
    assert error.value.code == "invalid_content_pack_manifest"
