"""Actual participant routes/service/native adapter, isolated CARLA value types only.

No bootstrap import, network sockets, CARLA Client or user-world mutation.
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sys
import threading
from types import SimpleNamespace as NS
import unittest
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import carla
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from application.runtime.mutation_gate import MutationDenied, MutationGate
from application.runtime.participant_plans import ApplyParticipants, ParticipantPlans
from infrastructure.carla.participant_adapter import CarlaParticipantAdapter
from interfaces.http.participant_controller import participant_router


async def request(app, method, path, value=None):
    output = []
    body = json.dumps(value).encode() if value is not None else b""
    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}
    async def send(message):
        output.append(message)
    await app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": path, "raw_path": path.encode(),
        "query_string": b"", "root_path": "", "headers": [(b"content-type", b"application/json")],
        "client": ("isolated", 1), "server": ("isolated", 80)}, receive, send)
    status = next(item["status"] for item in output if item["type"] == "http.response.start")
    value = json.loads(b"".join(item.get("body", b"") for item in output if item["type"] == "http.response.body"))
    return status, value


class Actor:
    def __init__(self, actor_id, type_id, world):
        self.id, self.type_id, self.world, self.is_alive = actor_id, type_id, world, True
        self.autopilot, self.controls = [], []
        self.destroy_calls, self.destroy_ok, self.control_failure = 0, True, None
    def set_autopilot(self, enabled, port):
        self.autopilot.append((enabled, port))
    def apply_control(self, value):
        if self.control_failure:
            raise self.control_failure
        self.controls.append(value)
    def destroy(self):
        self.destroy_calls += 1
        if self.destroy_ok:
            self.is_alive = False
        return self.destroy_ok


class Ego:
    id = 34
    def __init__(self):
        self.pose = carla.Transform(carla.Location(1., 2., 0.), carla.Rotation(yaw=20.))
    def get_transform(self):
        return self.pose


class Library:
    def __init__(self):
        self.ids = {"vehicle.audi.a2", "walker.pedestrian.0007"}
        self.after_find = None
    def find(self, blueprint):
        if self.after_find:
            self.after_find()
        return NS(id=blueprint) if blueprint in self.ids else None
    def filter(self, pattern):
        prefix = pattern[:-1] if pattern.endswith("*") else pattern
        return [NS(id=item) for item in sorted(self.ids) if item.startswith(prefix)]


class Waypoint:
    def __init__(self, world):
        self.world = world
    def next(self, distance):
        self.world.distances.append(distance)
        if distance == self.world.ambiguous_distance:
            return [self, self]
        return [NS(transform=carla.Transform(carla.Location(distance, 0., 0.), carla.Rotation(yaw=0.)))]


class World:
    id = 13359419336507122940
    def __init__(self):
        self.time, self.library = 100., Library()
        self.spawned, self.positions, self.distances = [], [], []
        self.spawn_calls, self.snapshot_reads, self.tick_calls = 0, 0, 0
        self.spawn_fail_at, self.ambiguous_distance, self.on_spawn = None, None, None
    def get_blueprint_library(self):
        return self.library
    def get_map(self):
        def get_waypoint(location, project_to_road=False):
            if project_to_road:
                raise AssertionError("Must not silently project an invalid source onto a road")
            return Waypoint(self)
        return NS(get_waypoint=get_waypoint)
    def try_spawn_actor(self, blueprint, pose):
        self.spawn_calls += 1
        if self.spawn_fail_at == self.spawn_calls:
            return None
        actor = Actor(100 + self.spawn_calls, blueprint.id, self)
        self.spawned.append(actor); self.positions.append(pose)
        if self.on_spawn:
            self.on_spawn(actor)
        return actor
    def get_snapshot(self):
        self.snapshot_reads += 1
        return NS(timestamp=NS(elapsed_seconds=self.time))
    def tick(self):
        self.tick_calls += 1
        raise AssertionError("Participant orchestration cannot own an extra world.tick")


class TrafficManager:
    def __init__(self):
        self.speeds, self.failure, self.after_speed, self.clock_modes = [], None, None, []
    def set_desired_speed(self, actor, speed):
        self.speeds.append((actor.id, speed))
        if self.after_speed:
            self.after_speed()
        if self.failure:
            raise self.failure
    def set_synchronous_mode(self, value):
        self.clock_modes.append(value)


class ParticipantPlanTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.world, self.ego, self.camera, self.tm = World(), Ego(), NS(id=42), TrafficManager()
        self.runtime = [self.world, self.ego, self.camera]
        self.gateway_id = "b3ee9f33-e440-454c-9e4a-630d2c04c15b"
        self.sensor_generation = 3
        self.gate = MutationGate(lambda: {"world": id(self.runtime[0]), "worldId": getattr(self.runtime[0], "id", None),
            "ego": getattr(self.runtime[1], "id", None), "camera": getattr(self.runtime[2], "id", None), "generation": self.sensor_generation})
        self.native = CarlaParticipantAdapter(carla, lambda: self.tm, lambda: 8100)
        self.service = ParticipantPlans(self.gate, self.gateway_id, lambda: tuple(self.runtime), self.native, background=False)
        self.app = FastAPI()
        @self.app.exception_handler(MutationDenied)
        async def denied(_request, error):
            return JSONResponse(status_code=409, content={"ok": False, "code": error.code, "error": str(error)})
        self.app.include_router(participant_router(self.service))
        self.prefix = "/api/scenario/participants"
    def bound(self):
        return {"gatewayId": self.gateway_id, "source": {"worldId": str(self.runtime[0].id), "egoId": self.runtime[1].id,
            "cameraId": self.runtime[2].id if self.runtime[2] else None}}
    def command(self, kind="traffic", **overrides):
        plan = {"kind": "traffic", "count": 3, "distanceM": 35., "spacingM": 12., "speedKmh": 20., "blueprint": "vehicle.audi.a2"}
        if kind == "pedestrians":
            plan = {"kind": "pedestrians", "count": 1, "distanceM": 35., "spacingM": 3., "lateralM": 3.2,
                "blueprint": "walker.pedestrian.0007", "steps": [{"durationS": 2., "speedMps": 0., "headingDeg": 0.},
                    {"durationS": 3., "speedMps": 1.2, "headingDeg": -90.}, {"durationS": 1., "speedMps": 0., "headingDeg": 0.}]}
        plan.update(overrides)
        return {"requestId": str(uuid.uuid4()), "expectedGateway": self.bound(), "plan": plan}
    async def apply(self, command=None):
        command = command or self.command()
        status, value = await request(self.app, "POST", self.prefix + "/apply", command)
        self.assertEqual(status, 200, value)
        return command, value
    async def stop(self, plan_id, request_id=None):
        command = {"requestId": request_id or str(uuid.uuid4()), "expectedGateway": self.bound(), "planId": plan_id}
        status, value = await request(self.app, "POST", self.prefix + "/stop", command)
        self.assertEqual(status, 200, value)
        return command, value
    def advance(self):
        # The only world owner supplies actual time and its own guard.
        with self.gate.legacy() as ticket:
            self.service.before_owned_tick(self.world, self.world.time, lambda: self.gate.check_legacy(ticket))
    def row(self, response, plan_id=None):
        key = plan_id or response["planId"]
        return next(item for item in response["plans"] if item["planId"] == key)

    async def test_get_is_local_read_only_capability_and_exact_uint64_identity(self):
        status, value = await request(self.app, "GET", self.prefix)
        self.assertEqual(status, 200)
        self.assertEqual(value["source"]["worldId"], "13359419336507122940")
        self.assertEqual(value["capabilities"], {"traffic": True, "pedestrians": True})
        self.assertEqual(value["plans"], [])
        self.assertEqual((self.world.spawn_calls, self.world.snapshot_reads, self.world.tick_calls), (0, 0, 0))
        self.assertFalse(self.gate.snapshot()["owned"])

    async def test_blueprints_endpoint_lists_only_what_the_world_offers(self):
        status, value = await request(self.app, "GET", self.prefix + "/blueprints")
        self.assertEqual(status, 200)
        self.assertEqual(value["vehicle"], ["vehicle.audi.a2"])
        self.assertEqual(value["pedestrian"], ["walker.pedestrian.0007"])
        self.assertEqual((self.world.spawn_calls, self.world.snapshot_reads), (0, 0))

    async def test_actual_route_native_traffic_autopilot_explicit_port_speed_and_idempotency(self):
        command, result = await self.apply()
        row = self.row(result)
        self.assertEqual((row["spawned"], row["requested"], row["state"]), (3, 3, "running"))
        self.assertEqual(row["requestId"], command["requestId"])
        self.assertEqual(self.world.distances, [35., 47., 59.])
        self.assertEqual([a.autopilot for a in self.world.spawned], [[(True, 8100)]] * 3)
        self.assertEqual(self.tm.speeds, [(101, 20.), (102, 20.), (103, 20.)])
        self.assertEqual((await request(self.app, "POST", self.prefix + "/apply", command))[0], 200)
        self.assertEqual(self.world.spawn_calls, 3)
        changed = deepcopy(command); changed["plan"]["count"] = 4
        self.assertEqual((await request(self.app, "POST", self.prefix + "/apply", changed))[0], 409)
        self.assertEqual(self.world.spawn_calls, 3)
        self.assertEqual(self.world.tick_calls, 0)

    async def test_lease_blocks_apply_and_stop_without_spawn_destroy_or_other_writes(self):
        command, result = await self.apply()
        owner = self.gate.claim("platform-run")
        before = self.world.spawn_calls
        self.assertEqual((await request(self.app, "POST", self.prefix + "/apply", self.command()))[0], 409)
        stop = {"requestId": str(uuid.uuid4()), "expectedGateway": self.bound(), "planId": result["planId"]}
        self.assertEqual((await request(self.app, "POST", self.prefix + "/stop", stop))[0], 409)
        self.assertEqual(self.world.spawn_calls, before)
        self.assertEqual([a.destroy_calls for a in self.world.spawned], [0, 0, 0])
        self.gate.release(owner)
        await self.stop(result["planId"])

    async def test_invalid_source_and_parameters_never_invoke_native_writes(self):
        for field, value in [("count", True), ("count", 21), ("speedKmh", "20"), ("speedKmh", 61.), ("blueprint", "vehicle.*")]:
            command = self.command(**{field: value})
            self.assertEqual((await request(self.app, "POST", self.prefix + "/apply", command))[0], 422, field)
        for source in [{"worldId": 13359419336507122940, "egoId": 34, "cameraId": 42}, {"worldId": str(self.world.id), "egoId": True, "cameraId": 42}]:
            command = self.command(); command["expectedGateway"]["source"] = source
            self.assertEqual((await request(self.app, "POST", self.prefix + "/apply", command))[0], 422)
        command = self.command(); command["expectedGateway"]["source"]["egoId"] = 99
        self.assertEqual((await request(self.app, "POST", self.prefix + "/apply", command))[0], 409)
        self.assertEqual(self.world.spawn_calls, 0)

    async def test_pedestrians_follow_real_simulation_time_wait_walk_stop_and_do_not_tick(self):
        command, response = await self.apply(self.command("pedestrians"))
        actor = self.world.spawned[0]
        self.assertEqual(actor.controls[0].speed, 0.)
        self.world.time = 101.999; self.advance()
        self.assertEqual(len(actor.controls), 1)
        self.world.time = 102.; self.advance()
        self.assertAlmostEqual(actor.controls[-1].speed, 1.2, places=6)
        # Actual CARLA positive yaw turns right. Initial yaw20 + heading-90 = -70.
        self.assertAlmostEqual(actor.controls[-1].direction.x, .3420201, places=5)
        self.assertAlmostEqual(actor.controls[-1].direction.y, -.9396926, places=5)
        self.world.time = 102.; self.advance()
        self.assertEqual(len(actor.controls), 2)
        self.world.time = 105.; self.advance()
        self.assertEqual(actor.controls[-1].speed, 0.)
        self.world.time = 106.; self.advance()
        value = (await request(self.app, "GET", self.prefix))[1]
        self.assertEqual(self.row(value, response["planId"])["state"], "completed")
        self.assertEqual(self.row(value, response["planId"])["actorIds"], [actor.id])
        self.assertEqual(self.world.tick_calls, 0)
        _, stopped = await self.stop(response["planId"])
        self.assertEqual(self.row(stopped)["state"], "stopped")
        self.assertFalse(actor.is_alive)

    async def test_owned_tick_advances_walkers_under_same_lease_without_legacy_gate_bypass(self):
        _, result = await self.apply(self.command("pedestrians"))
        actor = self.world.spawned[0]
        owner = self.gate.claim("platform-run")
        self.world.time = 102.
        with self.gate.execution(owner):
            self.service.before_owned_tick(self.world, self.world.time, lambda: self.gate.check(owner))
        self.assertAlmostEqual(actor.controls[-1].speed, 1.2, places=6)
        self.assertEqual(self.gate.snapshot()["ownerId"], "platform-run")
        self.gate.release(owner)
        await self.stop(result["planId"])

    async def test_clock_regression_fails_visible_and_cleans_only_batch(self):
        _, result = await self.apply(self.command("pedestrians"))
        actor = self.world.spawned[0]
        self.world.time = 99.
        with self.assertRaisesRegex(MutationDenied, "仿真时间已回退"):
            self.advance()
        row = self.row((await request(self.app, "GET", self.prefix))[1], result["planId"])
        self.assertEqual(row["state"], "failed")
        self.assertIn("仿真时间已回退", row["error"])
        self.assertFalse(actor.is_alive)

    async def test_partial_spawn_failure_cleanup_and_replayed_request_cannot_spawn_again(self):
        self.world.spawn_fail_at = 2
        command, result = await self.apply()
        row = self.row(result)
        self.assertEqual((row["state"], row["spawned"], row["actorIds"]), ("failed", 1, []))
        self.assertIn("第 2", row["error"])
        self.assertFalse(self.world.spawned[0].is_alive)
        await request(self.app, "POST", self.prefix + "/apply", command)
        self.assertEqual(self.world.spawn_calls, 2)

    async def test_failed_traffic_control_cleanup_failure_retains_actor_and_retry_stop_does_not_touch_other_batch(self):
        first, _ = await self.apply(self.command(count=1))
        first_actor = self.world.spawned[0]
        self.tm.failure = RuntimeError("TM目标速度设置失败")
        self.world.on_spawn = lambda actor: setattr(actor, "destroy_ok", False)
        command, result = await self.apply(self.command(count=1))
        second_actor = self.world.spawned[-1]
        row = self.row(result)
        self.assertEqual(row["state"], "failed"); self.assertEqual(row["actorIds"], [second_actor.id])
        self.assertIn("仍待移除", row["error"])
        await request(self.app, "POST", self.prefix + "/apply", command)
        self.assertEqual(second_actor.destroy_calls, 1)
        second_actor.destroy_ok = True
        stop, result = await self.stop(command["requestId"])
        self.assertEqual(self.row(result)["lastRequestId"], stop["requestId"])
        self.assertEqual(self.row(result)["state"], "stopped")
        await request(self.app, "POST", self.prefix + "/stop", stop)
        self.assertEqual(second_actor.destroy_calls, 2)
        self.assertTrue(first_actor.is_alive); self.assertEqual(first_actor.destroy_calls, 0)

    async def test_missing_blueprint_or_ambiguous_road_no_substitution_or_fallback_location(self):
        command, result = await self.apply(self.command(blueprint="vehicle.missing.precise"))
        self.assertEqual(self.row(result)["state"], "failed")
        self.assertIn("没有蓝图", self.row(result)["error"])
        self.assertIn("可用示例：vehicle.audi.a2", self.row(result)["error"])
        self.assertEqual(self.world.spawn_calls, 0)
        self.world.ambiguous_distance = 35.
        _, result = await self.apply()
        self.assertEqual(self.row(result)["state"], "failed")
        self.assertIn("唯一", self.row(result)["error"])
        self.assertEqual(self.world.spawn_calls, 0)

    async def test_generation_change_between_native_calls_blocks_later_autopilot_and_destroys(self):
        self.world.on_spawn = lambda actor: setattr(self, "sensor_generation", self.sensor_generation + 1)
        command, result = await self.apply(self.command(count=2))
        actor = self.world.spawned[0]
        self.assertEqual(self.world.spawn_calls, 1)
        self.assertEqual(actor.autopilot, [])
        self.assertEqual(actor.destroy_calls, 0)
        row = self.row(result)
        self.assertEqual(row["state"], "source_changed")
        self.assertIn("之前", row["error"])
        await request(self.app, "POST", self.prefix + "/apply", command)
        self.assertEqual(self.world.spawn_calls, 1)

    async def test_per_batch_capacity_and_no_automatic_world_writes_on_close_with_lease(self):
        for _ in range(4):
            await self.apply(self.command(count=1))
        self.assertEqual((await request(self.app, "POST", self.prefix + "/apply", self.command(count=1)))[0], 409)
        self.assertEqual(self.world.spawn_calls, 4)
        owner = self.gate.claim("platform-run")
        self.service.close()
        self.assertEqual([actor.destroy_calls for actor in self.world.spawned], [0] * 4)
        self.gate.release(owner)

    async def test_parallel_duplicate_apply_is_single_native_write(self):
        command = self.command(count=1)
        entered, release = threading.Event(), threading.Event()
        original = self.world.library.find
        def blocked(blueprint):
            entered.set()
            self.assertTrue(release.wait(2))
            return original(blueprint)
        self.world.library.find = blocked
        first = asyncio.create_task(request(self.app, "POST", self.prefix + "/apply", command))
        self.assertTrue(await asyncio.to_thread(entered.wait, 1))
        second = asyncio.create_task(request(self.app, "POST", self.prefix + "/apply", command))
        release.set()
        results = await asyncio.gather(first, second)
        self.assertEqual([item[0] for item in results], [200, 200])
        self.assertEqual(self.world.spawn_calls, 1)

    async def test_source_changed_receipt_remains_readable_without_controlling_old_world(self):
        command, result = await self.apply(self.command("pedestrians"))
        actor = self.world.spawned[0]
        self.runtime[1] = NS(id=99)
        status, value = await request(self.app, "GET", self.prefix)
        self.assertEqual(status, 200)
        row = self.row(value, result["planId"])
        self.assertEqual(row["state"], "source_changed")
        self.assertEqual(row["lastRequestId"], command["requestId"])
        self.assertEqual(actor.destroy_calls, 0)
        stop = {"requestId": str(uuid.uuid4()), "expectedGateway": self.bound(), "planId": result["planId"]}
        self.assertEqual((await request(self.app, "POST", self.prefix + "/stop", stop))[0], 409)
        self.assertEqual(actor.destroy_calls, 0)

    async def test_redundant_stop_new_request_id_is_readable_and_causes_no_duplicate_destroy(self):
        command, result = await self.apply(self.command(count=1))
        actor = self.world.spawned[0]
        await self.stop(command["requestId"])
        stop, value = await self.stop(command["requestId"])
        self.assertEqual(self.row(value)["lastRequestId"], stop["requestId"])
        read = (await request(self.app, "GET", self.prefix))[1]
        self.assertEqual(self.row(read, command["requestId"])["lastRequestId"], stop["requestId"])
        self.assertEqual(actor.destroy_calls, 1)

    async def test_clock_regression_after_progress_cannot_reenter_an_earlier_script_step(self):
        _, result = await self.apply(self.command("pedestrians"))
        actor = self.world.spawned[0]
        self.world.time = 105.; self.advance()
        self.assertEqual(actor.controls[-1].speed, 0.)
        self.world.time = 103.
        with self.assertRaisesRegex(MutationDenied, "仿真时间已回退"):
            self.advance()
        value = (await request(self.app, "GET", self.prefix))[1]
        self.assertEqual(self.row(value, result["planId"])["state"], "failed")
        self.assertNotEqual(actor.controls[-1].speed, 1.2)

    async def test_noop_stop_request_identity_cannot_be_reused_for_new_apply(self):
        command, result = await self.apply(self.command(count=1))
        await self.stop(command["requestId"])
        noop, _ = await self.stop(command["requestId"])
        reused = self.command(count=1); reused["requestId"] = noop["requestId"]
        status, value = await request(self.app, "POST", self.prefix + "/apply", reused)
        self.assertEqual(status, 409, value)
        self.assertEqual(self.world.spawn_calls, 1)

    async def test_traffic_clock_only_changes_confirmed_same_source_owned_traffic_manager(self):
        owner = self.gate.claim("platform-run")
        with self.gate.execution(owner):
            self.service.traffic_clock(self.world, True, lambda: self.gate.check(owner))
        self.assertEqual(self.tm.clock_modes, [])
        self.gate.release(owner)
        _, result = await self.apply(self.command(count=1))
        # Two batches using one manager require one mode change per owner action.
        await self.apply(self.command(count=1))
        owner = self.gate.claim("platform-run")
        with self.gate.execution(owner):
            self.service.traffic_clock(self.world, True, lambda: self.gate.check(owner))
            self.service.traffic_clock(self.world, False, lambda: self.gate.check(owner))
        self.assertEqual(self.tm.clock_modes, [True, False])
        self.gate.release(owner)
        self.runtime[1] = NS(id=99)
        owner = self.gate.claim("new-platform-run")
        with self.gate.execution(owner):
            try:
                self.service.traffic_clock(self.world, True, lambda: self.gate.check(owner))
            except MutationDenied:
                pass
        self.assertEqual(self.tm.clock_modes, [True, False])
        self.gate.release(owner)

    async def test_pedestrian_batches_and_foreign_world_never_change_traffic_clock(self):
        await self.apply(self.command("pedestrians"))
        owner = self.gate.claim("platform-run")
        with self.gate.execution(owner):
            self.service.traffic_clock(self.world, True, lambda: self.gate.check(owner))
            self.service.traffic_clock(World(), True, lambda: self.gate.check(owner))
        self.assertEqual(self.tm.clock_modes, [])
        self.gate.release(owner)

    async def test_gateway_owned_manager_is_synchronized_without_a_participant_batch(self):
        self.service = ParticipantPlans(self.gate, self.gateway_id, lambda: tuple(self.runtime),
            self.native, existing_traffic_manager=lambda: self.tm, background=False)
        owner = self.gate.claim("platform-run")
        with self.gate.execution(owner):
            self.service.traffic_clock(World(), True, lambda: self.gate.check(owner))
            self.assertEqual(self.tm.clock_modes, [])
            self.service.traffic_clock(self.world, True, lambda: self.gate.check(owner))
            self.service.traffic_clock(self.world, False, lambda: self.gate.check(owner))
        self.assertEqual(self.tm.clock_modes, [True, False])
        self.gate.release(owner)

    async def test_shared_gateway_manager_is_synchronized_once_when_a_batch_uses_it(self):
        self.service = ParticipantPlans(self.gate, self.gateway_id, lambda: tuple(self.runtime),
            self.native, existing_traffic_manager=lambda: self.tm, background=False)
        self.service.apply(ApplyParticipants.model_validate(self.command(count=1)))
        owner = self.gate.claim("platform-run")
        with self.gate.execution(owner):
            self.service.traffic_clock(self.world, True, lambda: self.gate.check(owner))
        self.assertEqual(self.tm.clock_modes, [True])
        self.gate.release(owner)


if __name__ == "__main__":
    unittest.main()
