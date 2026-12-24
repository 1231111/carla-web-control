"""Native-interface substitutes test custody, never native asset correctness."""
from copy import deepcopy
import asyncio
from types import SimpleNamespace as NS
import uuid

import pytest

from application.runtime.content_pack_qualification import ContentPackQualification, PROCEDURE, validate_qualification
from application.runtime.execution_kernel import ExecutionError
from tests.test_authoring_transaction import Actor, CARLA, World, make_plan
from tests.test_content_packs import Fixture, async_case


class QualificationActor(Actor):
    def step(self):
        if self.type_id.startswith("vehicle.") and self.control.throttle:
            self.velocity.x += self.control.throttle * .2
            self.pose.rotation.yaw += self.control.steer * 2
        super().step()
    def get_bones(self):
        def bone(name, offset):
            transform = NS(location=NS(x=0., y=0., z=offset),
                           rotation=NS(pitch=0., yaw=float(self.world.frame % 7) if self.walking else 0., roll=0.))
            return NS(name=name, relative=transform)
        return NS(bone_transforms=[bone("root", 0.), bone("leg", 1.)])
    def set_state(self, value):
        self.world.writes.append(("signal", self.id)); self.signal = value
    def get_state(self): return self.signal


class QualificationWorld(World):
    def __init__(self):
        super().__init__(make_plan())
        self.id = 11
        self.registry.clear()
        self.settings = NS(synchronous_mode=False, fixed_delta_seconds=None)
        self.get_library = super().get_blueprint_library
    def get_settings(self): return deepcopy(self.settings)
    def apply_settings(self, value):
        self.writes.append(("settings", self.id)); self.settings = deepcopy(value)
    def tick(self): return self.advance(self.frame, self.elapsed).frame
    def try_spawn_actor(self, bp, transform):
        actor = super().try_spawn_actor(bp, transform)
        if actor is None: return None
        actor.__class__ = QualificationActor
        return actor


def qualification_fixture(kind="vehicle"):
    world = QualificationWorld()
    def apply_batch(commands, tick):
        assert tick is False
        for command in commands: world.registry[command.actor].apply_control(command.control)
        return [NS(error="") for _ in commands]
    client = NS(get_world=lambda: world, apply_batch_sync=apply_batch)
    carla = NS(**vars(CARLA))
    carla.WorldSettings = lambda: NS(synchronous_mode=False, fixed_delta_seconds=None)
    carla.command = NS(ApplyVehicleControl=lambda actor, control: NS(actor=actor, control=control),
                       ApplyWalkerControl=lambda actor, control: NS(actor=actor, control=control))
    carla.TrafficLightState = NS(Red=0, Yellow=1, Green=2)
    ids = {"vehicle": "vehicle.pack.new", "pedestrian": "walker.pedestrian.pack", "traffic-light": "traffic.traffic_light.pack", "obstacle": "static.prop.pack"}
    payload = {"mountCommandId": str(uuid.uuid4()), "blueprintId": ids[kind], "kind": kind,
               "sourceSha256": "a" * 64, "procedure": PROCEDURE,
               "transform": {"x": 0., "y": 0., "z": 1., "pitch": 0., "yaw": 0., "roll": 0.}}
    saved = []
    probe = ContentPackQualification(world=world, client=client, carla=carla, guard=lambda: None,
                                     command_id=str(uuid.uuid4()), checkpoint=lambda value: saved.append(deepcopy(value)))
    return probe, world, payload, saved


@pytest.mark.parametrize("kind", ["vehicle", "pedestrian", "traffic-light", "obstacle"])
def test_probe_uses_sole_clock_and_cleans_only_owned_actor_with_two_absent_frames(kind):
    probe, world, payload, saved = qualification_fixture(kind)
    foreign = Actor(world, 7, "static.prop.foreign", "foreign-owner",
                    NS(location=NS(x=100., y=100., z=1.), rotation=NS(pitch=0., yaw=0., roll=0.)))
    world.registry[7] = foreign
    original = world.get_settings()
    result = probe.run(payload)
    assert result["functionalChecksPassed"] is True
    assert result["cleanupConfirmed"] is result["settingsRestored"] is True
    assert result["fullNativeQualificationPassed"] is result["collisionContactVerified"] is False
    assert world.registry == {7: foreign} and foreign.is_alive
    assert vars(world.settings) == vars(original)
    assert len(result["cleanupFrames"]) == 2
    assert all(not row["inRegistry"] and not row["inSnapshot"] for row in result["cleanupFrames"])
    assert all(row[1] != 7 for row in world.writes if row[0] in {"destroy", "control", "signal"})
    assert saved[-1]["evidenceSha256"] == result["evidenceSha256"]
    if kind=='pedestrian':
        motion=result['nativeWalkerMotion']
        assert motion['standFrame']<motion['walkFrame']<motion['runFrame']<motion['stopFrame']
        assert motion['runSpeedMps']>motion['walkSpeedMps']>motion['stoppedSpeedMps']
        assert result['checks']['walkerStand'] is result['checks']['walkerWalk'] is result['checks']['walkerRun'] is True


def test_unknown_spawn_keeps_settings_and_never_destroys_a_guessed_actor():
    probe, world, payload, saved = qualification_fixture()
    world.unknown_spawn = True
    with pytest.raises(RuntimeError, match="lost spawn reply"):
        probe.run(payload)
    assert not any(row[0] == "destroy" for row in world.writes)
    assert world.settings.synchronous_mode is True
    assert saved[-1]["unknownNativeWrite"] is True
    assert saved[-1]["cleanupBlocked"] == "unknown-native-write"


def test_official_generic_blueprint_signal_id_still_requires_actual_native_signal_methods():
    probe,world,payload,saved=qualification_fixture('traffic-light')
    payload['blueprintId']='blueprint.pack_signal'
    validate_qualification(payload,{'confirmedBlueprintIds':[payload['blueprintId']]})
    # Catalog namespace alone never grants functional readiness.
    probe.actor=NS()
    with pytest.raises(ExecutionError) as caught:
        probe._traffic_light()
    assert caught.value.code=='content_qualification_signal_missing'
    assert not world.writes


def test_explicit_spawn_refusal_restores_world_without_claiming_a_generated_actor():
    probe, world, payload, saved = qualification_fixture()
    world.fail_spawn = True
    with pytest.raises(ExecutionError, match="refused"):
        probe.run(payload)
    assert world.settings.synchronous_mode is False
    assert saved[-1]["cleanupConfirmed"] is True and saved[-1]["ownedActorIds"] == []
    assert not any(row[0] == "destroy" for row in world.writes)


def test_destroy_failure_is_unknown_and_does_not_retry_or_restore_unsafely():
    probe, world, payload, saved = qualification_fixture("obstacle")
    world.fail_destroy = True
    with pytest.raises(ExecutionError, match="not confirmed"):
        probe.run(payload)
    assert len([row for row in world.writes if row[0] == "destroy"]) == 1
    assert world.settings.synchronous_mode is True
    assert saved[-1]["unknownNativeWrite"] is True


@async_case
async def test_real_provider_dispatches_verify_component_and_returns_archivable_cleanup(tmp_path):
    fixture = Fixture(tmp_path); fixture.acquire()
    mounted_command = fixture.command()
    mounted = await fixture.service.command(mounted_command)
    assert mounted["status"] == "succeeded"
    probe, world, payload, saved = qualification_fixture("vehicle")
    payload["mountCommandId"] = mounted_command["commandId"]
    payload["blueprintId"] = fixture.native.blueprints[-1]
    fixture.native.world = world
    native_library = world.get_blueprint_library()
    class Library:
        def __iter__(self): return iter(NS(id=value) for value in fixture.native.blueprints)
        def find(self, value): return native_library.find(value)
    world.get_blueprint_library = lambda: Library()
    fixture.backend.carla = probe.carla
    fixture.native.apply_batch_sync = probe.client.apply_batch_sync
    command = fixture.command("verify-content-pack", payload)
    receipt = await fixture.service.command(command)
    # Qualification may exceed the bounded HTTP response window. Follow the
    # original ID until terminal; never resubmit or infer completion from time.
    async with asyncio.timeout(10):
        while receipt["status"] == "pending":
            await asyncio.sleep(.01)
            receipt = fixture.service.receipt(command["commandId"])
    assert receipt["status"] == "succeeded", receipt
    native = receipt["result"]["contentPack"]["qualification"]
    assert native["functionalChecksPassed"] is True
    assert native["cleanupConfirmed"] is native["settingsRestored"] is True
    assert len(native["frames"]) == 55 and world.registry == {}
    assert native["collisionContactVerified"] is False
