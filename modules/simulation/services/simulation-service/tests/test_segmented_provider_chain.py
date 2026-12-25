"""Support2 coordinator/provider/backend protocol fixture; no live CARLA."""
from copy import deepcopy
from hashlib import sha256
from types import SimpleNamespace as NS
import json
import subprocess
import sys
import uuid
import math
import traceback
from pathlib import Path
import pytest

from application.runtime.authoring_run_contract_v1 import SEGMENTED_AUTHORING_SUPPORT, canonical_plan, plan_hash
from application.runtime.authoring_road_material_binding import build_road_material_index
from tests import test_authoring_backend as backend_fixture
from tests import test_opendrive_loads as loads_fixture
from tests.test_authoring_provider_chain import Chain

ROAD = (b'<OpenDRIVE><header revMajor="1" revMinor="6"/><road id="1" length="40" junction="-1">'
        b'<planView><geometry s="0" x="0" y="0" hdg="0" length="40"><line/></geometry></planView>'
        b'<lanes><laneSection s="0"><center><lane id="0" type="none"/></center>'
        b'<right><lane id="-1" type="driving"><width sOffset="0" a="3.5" b="0" c="0" d="0"/>'
        b'<material sOffset="0" friction="0.2"/><material sOffset="10" friction="0.4"/></lane></right>'
        b'</laneSection></lanes></road></OpenDRIVE>')


@pytest.fixture
def segmented_chain(tmp_path, monkeypatch):
    monkeypatch.setattr(backend_fixture, "MAP", ROAD)
    monkeypatch.setattr(loads_fixture, "MAP", ROAD)
    chain = Chain(tmp_path, sensors=False)
    fixture = chain.fixture
    digest = sha256(ROAD).hexdigest()
    semantic = __import__("application.runtime.opendrive_loads", fromlist=["inspect_opendrive"]).inspect_opendrive(ROAD)[1]
    doc = fixture.plan["document"]
    doc["actors"][0]["pose"].update(x=8.59, yawDeg=0.)
    doc["road"].update(sourceFileId=digest, fileSha256=digest, segments=[{"roadId": "1", "startM": 0., "endM": 10., "roadMu": .2}])
    fixture.plan["road"].update(sourceFileId=digest, fileSha256=digest, semanticSha256=semantic, bytes=len(ROAD), segments=deepcopy(doc["road"]["segments"]), roadMu=.4)
    fixture.plan["roadMaterialIndex"] = build_road_material_index(ROAD, fixture.plan["road"])
    fixture.plan["support"] = deepcopy(SEGMENTED_AUTHORING_SUPPORT)
    fixture.plan["documentSha256"] = __import__("tests.test_authoring_transaction", fromlist=["utf8_hash"]).utf8_hash(doc)
    # A pure published platform codec builds a lawful authored snapshot. This
    # subprocess has no native client, service startup or persistent stores.
    platform = Path(__file__).resolve().parents[5] / "modules/platform/services/platform-api"
    script = ("import sys,json; from app.authoring_document_v1 import to_snapshot; "
              "from app.authoring_schema_v1 import SceneDocument; "
              "print(json.dumps(to_snapshot(SceneDocument.model_validate(json.load(sys.stdin)), 'scene-fixture'), ensure_ascii=False))")
    encoded = subprocess.run([sys.executable, "-B", "-c", script], input=json.dumps(doc), text=True,
                             cwd=platform, capture_output=True, check=True)
    fixture.scene_snapshot = json.loads(encoded.stdout)
    fixture.plan["sceneSnapshotHash"] = plan_hash(fixture.scene_snapshot)
    fixture.binding.update(runRecordId=str(uuid.uuid4()), runId=str(uuid.uuid4()),
                           sceneSnapshotHash=fixture.plan["sceneSnapshotHash"], algorithmVersionId="algorithm-fixture@v1")
    chain.algorithm.update(id="algorithm-fixture", version=1, contract={
        "input": {"observation": {"type": "object"}}, "output": {"control": {"type": "object"}}})
    fixture.binding["algorithmSnapshotHash"] = plan_hash(chain.algorithm)
    fixture.payload.update(algorithmSnapshot=chain.algorithm, snapshotHash=fixture.plan["sceneSnapshotHash"])
    fixture.binding["authoringPlanHash"] = plan_hash(fixture.plan)
    fixture.payload["planHash"] = plan_hash(fixture.plan)
    # The fake map projects the actual wheel world coordinate onto x=s;
    # center positions below are moved with the explicit fake Actor snapshot.
    def get_map():
        return NS(name="SegmentedFixture", to_opendrive=lambda: ROAD.decode(),
                  get_waypoint=lambda location, **kwargs: NS(road_id=1, section_id=0, lane_id=-1,
                      s=location.x, lane_type="Driving", is_junction=False))
    fixture.initial.get_map = get_map
    fixture.generated.get_map = get_map
    fixture.backend.carla.LaneType = NS(Driving="Driving")
    spawn = fixture.generated.try_spawn_actor
    def spawn_with_complete_native_observation(*args, **kwargs):
        actor = spawn(*args, **kwargs)
        if actor is not None:
            # Explicit SDK snapshot protocol values. These support archiving
            # the stationary fake actor, never a physical/native claim.
            actor.get_acceleration = lambda: NS(x=0., y=0., z=0.)
            actor.get_angular_velocity = lambda: NS(x=0., y=0., z=0.)
            read = actor.get_physics_control
            def physics():
                value = read()
                angle = math.radians(actor.pose.rotation.yaw)
                for index, wheel in enumerate(value.wheels):
                    x, y = (1.4 if index < 2 else -1.4), (-.8 if index % 2 == 0 else .8)
                    wheel.location = NS(x=actor.pose.location.x+x*math.cos(angle)-y*math.sin(angle),
                        y=actor.pose.location.y+x*math.sin(angle)+y*math.cos(angle), z=actor.pose.location.z+.35)
                return value
            actor.get_physics_control = physics
        return actor
    fixture.generated.try_spawn_actor = spawn_with_complete_native_observation
    # Rebind preparation source after the authoritative road mutation.
    fixture.backend.capture_preparation_source()
    return chain


def _rebind(chain, tmp_path):
    from application.runtime.execution_service import ExecutionService
    f = chain.fixture
    old = chain.service
    released = old.release({"requestId": "f2f1b9f7-bb7f-4b4b-b3c8-fc7ebf5b5404", "leaseId": chain.lease["leaseId"], "fence": chain.lease["fence"]})
    assert released["status"] == "succeeded"
    f.backend._ticket = lambda: chain.service.read_ticket()
    chain.service = ExecutionService(chain.session, chain.provider, f.gate, enabled=True,
        owner_file=Path(tmp_path) / "segmented-owner.json", read_preparation_session=f.backend.read_preparation_source,
        capture_preparation_source=f.backend.capture_preparation_source)
    admitted = chain.service.lease({"requestId": "2a6afce5-0c36-47dd-8adf-5c6f6b7e6e52", "binding": f.binding, "ttl": 120.})
    assert admitted["status"] == "succeeded", admitted
    chain.lease = admitted["lease"]
    chain.service.stage_authoring_input(chain.lease["leaseId"], chain.lease["fence"], plan_hash(f.plan), "plan", canonical_plan(f.plan))
    chain.service.stage_authoring_input(chain.lease["leaseId"], chain.lease["fence"], f.plan["road"]["fileSha256"], "road", ROAD)
    execute = chain.provider.execute
    def with_traceback(**kwargs):
        try:
            return execute(**kwargs)
        except BaseException:
            traceback.print_exc()
            raise
    chain.provider.execute = with_traceback


@pytest.mark.anyio
async def test_segmented_support2_provider_outer_and_frame_are_exact(segmented_chain, tmp_path):
    chain = segmented_chain
    def unbraked_baseline(world, actor, algorithm):
        return NS(step=lambda: {"control": {"throttle": 0., "brake": 0., "steer": 0.},
            "observation": {"frame": world.frame, "simulationTime": world.elapsed}, "timing": {"totalMs": 0.}}, close=lambda: None)
    chain.provider._baseline_factory = unbraked_baseline
    _rebind(chain, tmp_path)
    command, receipt = await chain.action("initialize", "LEASED")
    result = receipt["result"]
    prep = result["authoringPreparation"]
    assert prep["roadGripFrame"]["schemaVersion"] == "aw-hil.road-grip-frame/2"
    assert prep["roadGripFrame"]["physicalContactVerified"] is False
    assert prep["roadGripFrame"]["actors"][0]["wheels"][0]["requestedMu"] == .2
    await chain.action("start", "READY")
    # Explicit protocol movement input, never an injected production action.
    chain.fixture.runtime["ego"].velocity = NS(x=1., y=0., z=0.)
    _, advance = await chain.action("advance", "RUNNING")
    frame = advance["result"]["authoringFrame"]["roadGripFrame"]
    assert frame["phase"] == "step" and frame["actors"][0]["wheels"][0]["previousTargetMultiplier"] == .25
    assert frame["actors"][0]["wheels"][0]["targetMultiplier"] == .25
    assert frame["actors"][0]["wheels"][0]["observedSegmentIndex"] is None
    _, second = await chain.action("advance", "RUNNING")
    assert second["result"]["authoringFrame"]["roadGripFrame"]["actors"][0]["wheels"][0]["targetMultiplier"] == .5
    assert second["result"]["frame"] == advance["result"]["frame"] + 1
    stop, cleaned = await chain.action("stop", "RUNNING")
    assert cleaned["result"]["authoringCleanup"]["cleanupConfirmed"] is True
    evidence = {"plan": chain.fixture.plan, "initializeCommand": command, "initializeReceipt": receipt,
                "advanceReceipt": advance, "advanceReceipts": [advance, second], "stopCommand": stop, "stopReceipt": cleaned,
                "sceneSnapshot": chain.fixture.scene_snapshot, "algorithmSnapshot": chain.algorithm}
    (Path(tmp_path) / "segmented-road-interoperability.json").write_text(json.dumps(evidence, sort_keys=True, indent=2), encoding="utf-8")
    permanent = Path(__file__).resolve().parents[5] / "modules/scene-editor/docs/evidence/production-completion/stage4"
    permanent.mkdir(parents=True, exist_ok=True)
    (permanent / "segmented-road-interoperability.json").write_text(json.dumps(evidence, sort_keys=True, indent=2), encoding="utf-8")


@pytest.mark.anyio
async def test_segmented_offroad_and_foreign_tick_fail_before_physics_write(segmented_chain, tmp_path):
    chain = segmented_chain
    _rebind(chain, tmp_path)
    chain.fixture.generated.get_map = lambda: NS(name="SegmentedFixture", to_opendrive=lambda: ROAD.decode(),
        get_waypoint=lambda *args, **kwargs: None)
    failed = await chain.service.command(chain.envelope("initialize", "LEASED"))
    assert failed["status"] in ("rejected", "unknown")
    assert chain.fixture.gate.snapshot()["owned"] is True
    assert not [row for row in chain.fixture.generated.writes if row[0] == "physics"]
    permanent = Path(__file__).resolve().parents[5] / "modules/scene-editor/docs/evidence/production-completion/stage4"
    permanent.mkdir(parents=True, exist_ok=True)
    (permanent / "segmented-provider-offroad.json").write_text(json.dumps({
        "fixture": "isolated provider/backend substitute; no CARLA acceptance",
        "cases": [{"name": "offroad", "status": failed["status"], "code": failed.get("code"),
                   "physicsWrites": [row for row in chain.fixture.generated.writes if row[0] == "physics"],
                   "ownershipRetained": chain.fixture.gate.snapshot()["owned"]}],
        "productionAccepted": False}, sort_keys=True, indent=2), encoding="utf-8")


@pytest.mark.anyio
async def test_segmented_zero_profile_stays_zero_and_restores_original_native_baseline(segmented_chain, tmp_path):
    chain = segmented_chain
    f = chain.fixture
    resource = f.plan["dynamics"][0]
    resource["config"]["nativePhysics"]["params"]["wheels"] = [
        {"position": position, "frictionMultiplier": 0.} for position in ("FL", "FR", "RL", "RR")]
    resource["configSha256"] = plan_hash(resource["config"])
    f.binding["authoringPlanHash"] = plan_hash(f.plan)
    f.payload["planHash"] = plan_hash(f.plan)
    _rebind(chain, tmp_path)
    command, receipt = await chain.action("initialize", "LEASED")
    prep = receipt["result"]["authoringPreparation"]
    assert [wheel["readbackMultiplier"] for wheel in prep["roadGripFrame"]["actors"][0]["wheels"]] == [0.] * 4
    await chain.action("start", "READY")
    _, advanced = await chain.action("advance", "RUNNING")
    stop, cleaned = await chain.action("stop", "RUNNING")
    assert f.generated.registry == {}
    assert cleaned["result"]["authoringCleanup"]["transaction"]["dynamicsRestored"]["ego"]["beforeParams"]["wheels"][0]["frictionMultiplier"] == 1.
    evidence = {"fixture": "explicit zero-friction SDK protocol substitute, not physical road grip", "plan": f.plan,
        "initializeCommand": command, "initializeReceipt": receipt, "advanceReceipt": advanced,
        "stopCommand": stop, "stopReceipt": cleaned, "productionAccepted": False}
    path = Path(__file__).resolve().parents[5] / "modules/scene-editor/docs/evidence/production-completion/stage4/segmented-zero-interoperability.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(evidence, sort_keys=True, indent=2), encoding="utf-8")
