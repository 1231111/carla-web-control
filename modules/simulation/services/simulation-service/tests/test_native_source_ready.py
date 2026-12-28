"""CARLA episode-cache behavior reproduced from the live NullRHI observation."""
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from application.runtime.authoring_transaction import AuthoringTransaction, _native_signature
from application.runtime.execution_kernel import ExecutionError
from application.runtime.actor_scheduler import ActorScheduler
from application.runtime.native_source_ready import ready_native_snapshot
from tests.test_authoring_transaction import World, CARLA, make_plan


def snapshot(frame=0, source=123):
    return NS(id=source, frame=frame, timestamp=NS(elapsed_seconds=frame * .05))


def test_new_sdk_world_waits_for_stream_snapshot_without_a_tick_or_reconnecting():
    calls = []
    current = [snapshot()]
    def wait(timeout):
        assert 0 < timeout <= 10.
        calls.append("wait_for_tick")
        current[0] = snapshot(10)
        return current[0]
    world = NS(id=123, get_snapshot=lambda: current[0], wait_for_tick=wait)
    assert ready_native_snapshot(world).frame == 10
    assert calls == ["wait_for_tick"]
    assert ready_native_snapshot(world).frame == 10 and len(calls) == 1


def test_uninitialized_expired_or_wrong_source_snapshot_cannot_pass_preflight():
    world = NS(id=123, get_snapshot=lambda: snapshot())
    with pytest.raises(ValueError, match="no initialized snapshot"):
        ready_native_snapshot(world, timeout=0.)
    world.get_snapshot = lambda: snapshot(10, source=999)
    with pytest.raises(ValueError, match="different world"):
        ready_native_snapshot(world)


def test_pending_spawn_zero_transform_registry_becomes_verifiable_only_after_unique_owned_tick():
    plan = make_plan(vehicle=True)
    world = World(plan)
    actual_get_actor = world.get_actor
    actual_snapshot = world.get_snapshot
    registered = {"ready": False}
    transform_reads = []
    original_pose = world.ego.get_transform
    def cached_pose():
        transform_reads.append((world.frame, registered["ready"]))
        if not registered["ready"]:
            return NS(location=NS(x=0., y=0., z=0.), rotation=NS(pitch=0., yaw=0., roll=0.))
        return original_pose()
    world.ego.get_transform = cached_pose
    def get_actor(identity):
        if not registered["ready"]:
            return NS(id=identity, is_alive=False)
        return actual_get_actor(identity)
    world.get_actor = get_actor
    def get_snapshot():
        current = actual_snapshot()
        current.find = (lambda identity: world.registry.get(identity)) if registered["ready"] else (lambda identity: None)
        return current
    world.get_snapshot = get_snapshot
    original_advance = world.advance
    def advance(frame, elapsed):
        registered["ready"] = True
        return original_advance(frame, elapsed)
    world.advance = advance
    guard = lambda: None
    tx = AuthoringTransaction(plan, world=world, carla=CARLA, guard=guard,
        scheduler=ActorScheduler(guard, CARLA), clock=NS(advance=advance), native_version="1.0.0",
        baseline_factory=lambda *args: NS(step=lambda *args: None))
    assert world.get_actor(world.ego.id).is_alive is False
    assert world.get_snapshot().find(world.ego.id) is None
    prepared = tx.prepare(world.ego)
    assert prepared["placementReadback"]["ego"]["matched"]
    assert prepared["placementReadback"]["npc"]["matched"]
    assert transform_reads and all(ready for _, ready in transform_reads)
    first_write = world.writes[0]
    assert first_write[0] == "spawn"  # Complete known spawn response precedes registration.
    assert world.writes[1] == ("tick", 10)
    assert tx.close()["restored"]


def test_native_opaque_iterable_vectors_preserve_real_empty_and_nonempty_values():
    class VectorOfVector2D:
        def __init__(self, values): self._values = values
        def __len__(self): return len(self._values)
        def __iter__(self): return iter(self._values)
    value = NS(wheels=[NS(lateral_slip_graph=VectorOfVector2D([])),
                       NS(lateral_slip_graph=VectorOfVector2D([NS(x=1., y=2.)]))])
    assert _native_signature(value) == {"wheels": [{"lateral_slip_graph": []},
        {"lateral_slip_graph": [{"x": 1., "y": 2.}]}]}
    value.wheels[1].lateral_slip_graph._values[0].x = float("nan")
    with pytest.raises(ExecutionError, match=r"\$\.wheels\[1\]\.lateral_slip_graph\[0\]\.x"):
        _native_signature(value)


def test_unreadable_native_property_reports_exact_path_instead_of_omitting_it():
    with pytest.raises(ExecutionError, match=r"\$\.wheels\[0\]\.unknown.*nativeType"):
        _native_signature(NS(wheels=[NS(unknown=object())]))


def test_acknowledged_non_ticking_batch_prevents_async_control_from_lagging_the_owned_frame():
    def fixture(batched):
        plan=make_plan(pedestrian=True)
        world=World(plan)
        guard=lambda:None
        carla=NS(**vars(CARLA))
        carla.command=NS(ApplyVehicleControl=lambda identity,control:NS(actorId=identity,control=control),
                        ApplyWalkerControl=lambda identity,control:NS(actorId=identity,control=control))
        pending=[]
        delay={"enabled":False}
        original_spawn=world.try_spawn_actor
        def spawn(bp,pose):
            actor=original_spawn(bp,pose)
            if actor.type_id.startswith("walker."):
                original_apply=actor.apply_control
                actor.apply_control=lambda value:pending.append(deepcopy(value)) if delay["enabled"] else original_apply(value)
            return actor
        world.try_spawn_actor=spawn
        batches=[]
        def batch(commands,tick_cue):
            assert tick_cue is False
            batches.append((world.frame,[command.actorId for command in commands]))
            for command in commands:
                actor=world.registry[command.actorId]
                actor.control=deepcopy(command.control)
                actor.walking=hasattr(command.control,"speed")
            return [NS(error="") for _ in commands]
        scheduler=ActorScheduler(guard,carla,batch if batched else None)
        tx=AuthoringTransaction(plan,world=world,carla=carla,guard=guard,scheduler=scheduler,
            clock=NS(advance=world.advance),native_version="1.0.0")
        tx.prepare(world.ego)
        tx._target_speeds["other"]=.5
        delay["enabled"]=True
        controls=tx.actions(world.get_snapshot(),1)
        scheduler.dispatch((),controls)
        snapshot=world.advance(world.frame,world.elapsed)
        return tx,world,snapshot,pending,batches
    tx,world,snapshot,pending,batches=fixture(False)
    with pytest.raises(ExecutionError,match="控制回读不一致"):
        tx.observe(snapshot)
    assert pending and batches==[]
    tx,world,snapshot,pending,batches=fixture(True)
    observed=tx.observe(snapshot)
    assert observed["step"]==1 and pending==[] and batches
    assert tx.close()["restored"]
