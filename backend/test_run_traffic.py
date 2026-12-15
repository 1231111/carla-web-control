"""Offline native-interface tests. No bootstrap, network, worker or CARLA process."""
from copy import deepcopy
import hashlib
import json
import math
from types import SimpleNamespace as NS
from unittest import TestCase

from backend.application.runtime.run_traffic import BLUEPRINTS, RunTraffic, validate_plan


def _pose(x, y=0., z=.2, yaw=0.):
    return NS(location=NS(x=x, y=y, z=z), rotation=NS(yaw=yaw, pitch=0., roll=0.))


def _lane(x):
    return NS(road_id=1, lane_id=-1, lane_width=3.6, transform=_pose(x), is_junction=False,
              next=lambda d: [_lane(x + d)], previous=lambda d: [_lane(x - d)])


def _spec(index, category="sedan", behavior="lead-brake", **changes):
    return {"id": "npc-" + str(index), "category": category, "blueprint": BLUEPRINTS[category],
            "behavior": behavior, "distanceM": 15 + (index - 1) * 15,
            "speedMps": 1.5 if category == "pedestrian" else 3., "triggerStep": 1 if behavior == "cruise" else 2,
            "durationSteps": 2, "probabilityPct": 100, **changes}


def _plan(*actors):
    return {"schemaVersion": "aw-hil.run-traffic/1", "seed": 101, "actors": list(actors or [_spec(1)])}


class Actor:
    def __init__(self, world, number, model, role, pose):
        self.world, self.id, self.type_id = world, number, model
        self.attributes, self.is_alive = {"role_name": role}, True
        self.pose, self.action = deepcopy(pose), None
        self.bounding_box = NS(extent=NS(x=2., y=1.))
        self.velocity = NS(x=0., y=0., z=0.)

    def get_control(self):
        return self.action

    def apply_control(self, control):
        self.world.writes.append(("control", self.id))
        self.action = control

    def get_velocity(self):
        return self.velocity

    def get_transform(self):
        return self.pose

    def destroy(self):
        self.world.writes.append(("destroy", self.id))
        self.world.registry.pop(self.id)
        self.is_alive = False
        return True

    def update(self):
        if self.action is None:
            return
        if self.type_id.startswith("walker."):
            self.velocity.x = self.action.speed * self.action.direction.x
            self.velocity.y = self.action.speed * self.action.direction.y
        else:
            self.velocity.x = (0 if self.action.brake else self.action.throttle * 3) * math.cos(
                math.radians(self.pose.rotation.yaw))
        self.pose.location.x += self.velocity.x * .05
        self.pose.location.y += self.velocity.y * .05


class NativeWorld:
    def __init__(self):
        self.frame = 550
        self.registry, self.writes, self.batches = {}, [], []
        self.ego = self.add_vehicle(11, 0.)
        self.road = NS(get_waypoint=lambda location, **_: _lane(location.x))
        self.library = NS(find=self.find)

    def add_vehicle(self, number, x):
        ego = Actor(self, number, BLUEPRINTS["sedan"], "protected", _pose(x))
        self.registry[ego.id] = ego
        return ego

    def find(self, name):
        bp = NS(id=name, has_attribute=lambda key: key == "role_name")
        bp.set_attribute = lambda key, value: setattr(bp, key, value)
        return bp

    def get_blueprint_library(self):
        return self.library

    def get_actors(self):
        return list(self.registry.values())

    def get_actor(self, actor_id):
        return self.registry.get(actor_id)

    def get_map(self):
        return self.road

    def get_snapshot(self):
        return NS(frame=self.frame, find=self.registry.get)

    def try_spawn_actor(self, blueprint, pose):
        actor_id = 100 + len(self.registry)
        self.writes.append(("spawn", actor_id))
        actor = Actor(self, actor_id, blueprint.id, blueprint.role_name, pose)
        self.registry[actor_id] = actor
        return actor

    def apply_batch_sync(self, commands, tick):
        if tick:
            raise RuntimeError("Unexpected implicit tick")
        self.batches.append([c.actor for c in commands])
        for c in commands:
            self.registry[c.actor].apply_control(c.control)
        return [NS(error="") for _ in commands]

    def advance(self):
        self.frame += 1
        for actor in self.get_actors():
            actor.update()
        return self.get_snapshot()


CARLA = NS(Location=NS, Rotation=NS, Vector3D=NS, Transform=lambda p, r: NS(location=p, rotation=r),
           VehicleControl=lambda **kw: NS(**kw, hand_brake=False, reverse=False), WalkerControl=NS,
           command=NS(ApplyVehicleControl=lambda a, c: NS(actor=a, control=c),
                      ApplyWalkerControl=lambda a, c: NS(actor=a, control=c)))


class RunTrafficTests(TestCase):
    def setUp(self):
        self.world, self.owned = NativeWorld(), True

    def guard(self):
        if not self.owned:
            raise RuntimeError("Lost world")

    def runtime(self, plan=None, *, vuts=(), batch=None):
        return RunTraffic(plan or _plan(), self.world, self.world.ego, CARLA, "test-run",
                          guard=self.guard, owned_vuts=vuts, apply_batch=batch or self.world.apply_batch_sync)

    def step(self, traffic, step):
        traffic.before_step(step)
        return traffic.observe(self.world.advance(), step)

    def test_exact_categories_types_spacing_and_plan_windows(self):
        self.assertEqual(BLUEPRINTS["truck"], "vehicle.carlacola.actors")
        self.assertEqual(BLUEPRINTS["bus"], "vehicle.fuso.mitsubishi")
        for changes in ({"category": "electric-two-wheeler"}, {"blueprint": "vehicle.*"}, {"id": "npc-2"},
                        {"distanceM": 7.9}, {"distanceM": 100.1}, {"speedMps": 8.1}, {"speedMps": float("nan")},
                        {"triggerStep": True}, {"durationSteps": 1201}, {"probabilityPct": 100.5}, {"extra": 10},
                        {"behavior": "cross"}, {"behavior": "cruise", "probabilityPct": 0, "triggerStep": 1}):
            with self.assertRaises(ValueError):
                validate_plan(_plan({**_spec(1), **changes}))
        for bad in ({"seed": -1}, {"seed": 2**32}, {"actors": []}, {"wrong": []},
                    {"actors": [_spec(i) for i in range(1, 6)]}):
            with self.assertRaises(ValueError):
                validate_plan({**_plan(), **bad})
        for bad in (_plan(_spec(1), _spec(2, distanceM=26.9)), _plan(_spec(1, "bicycle", speedMps=5.1)),
                    _plan(_spec(1, "pedestrian", "cross", speedMps=2.51))):
            with self.assertRaises(ValueError):
                validate_plan(bad)

    def test_native_four_actor_placement_controls_event_windows_and_replay_evidence(self):
        plan = _plan(_spec(1), _spec(2, "suv", "wrong-way"), _spec(3, "pedestrian", "cross"),
                     _spec(4, "bicycle", "cruise"))
        traffic = self.runtime(plan)
        ready = traffic.prepare(self.world.advance)
        self.assertLess(len(json.dumps(ready).encode()), 8192)
        self.assertEqual(ready["frame"], 550 + ready["preparationTicks"])
        self.assertEqual([r["id"] for r in ready["actors"]], ["npc-1", "npc-2", "npc-3", "npc-4"])
        self.assertEqual([r["x"] for r in ready["actors"]], [15, 30, 45, 60])
        self.assertLess(ready["actors"][2]["y"], 0)
        self.assertEqual(abs(ready["actors"][1]["yawDeg"]), 180)
        rows = [self.step(traffic, n) for n in range(1, 5)]
        for step, row in enumerate(rows, 1):
            self.assertEqual(row["frame"], ready["frame"] + step)
            self.assertEqual(row["step"], step)
            car, wrong, cross, bike = row["actors"]
            self.assertEqual([r["active"] for r in row["actors"]], [step in (2, 3)] * 3 + [step < 3])
            self.assertEqual(car["control"]["brake"], int(step in (2, 3)))
            self.assertEqual(wrong["control"]["brake"], int(step not in (2, 3)))
            self.assertEqual(bike["control"]["brake"], int(step >= 3))
            self.assertEqual(cross["control"]["speed"], 1.5 if step in (2, 3) else 0.)
        self.assertGreater(rows[2]["actors"][2]["y"], rows[0]["actors"][2]["y"])
        self.assertLess(rows[2]["actors"][1]["x"], rows[0]["actors"][1]["x"])
        self.assertEqual(self.world.batches[-1], [101, 102, 103, 104])
        cleanup = traffic.close(self.world.advance)
        self.assertTrue(cleanup["restored"])
        self.assertLess(len(json.dumps(cleanup).encode()), 8192)
        self.assertEqual(cleanup["cleanupChecks"][0]["frame"], rows[-1]["frame"] + cleanup["brakeTicks"] + 1)
        self.assertEqual([r["remaining"] for r in cleanup["cleanupChecks"][-2:]], [[], []])
        self.assertEqual(set(self.world.registry), {11})
        before = self.world.frame
        self.assertEqual(traffic.close(self.world.advance), cleanup)
        self.assertEqual(self.world.frame, before)

    def test_seed_and_draw_are_repeatable_and_plan_is_frozen(self):
        results = []
        for _ in range(2):
            plan = _plan(_spec(1, "truck", probabilityPct=0), _spec(2, "bus", "wrong-way", probabilityPct=0))
            traffic = self.runtime(plan)
            plan["seed"] = 22
            plan["actors"][0]["probabilityPct"] = 100
            ready = traffic.prepare(self.world.advance)
            results.append([(item["draw"], item["selected"]) for item in ready["actors"]])
            for n in (1, 2):
                truck, bus = self.step(traffic, n)["actors"]
                self.assertFalse(truck["active"] or bus["active"])
                self.assertGreater(truck["speedMps"], 0)
                self.assertEqual(bus["speedMps"], 0)
            self.assertTrue(traffic.close(self.world.advance)["restored"])
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0][0], (int(hashlib.sha256(b"101:npc-1").hexdigest()[:8], 16) % 100, False))

    def test_four_vuts_are_protected_even_when_their_lane_is_used_for_traffic(self):
        vuts = tuple(self.world.add_vehicle(11 + i, -20. * i) for i in range(1, 4))
        traffic = self.runtime(vuts=vuts)
        created = traffic.prepare(self.world.advance)
        self.step(traffic, 1)
        cleanup = traffic.close(self.world.advance)
        self.assertTrue(cleanup["restored"])
        self.assertEqual(cleanup["destroyedActorIds"], [created["actors"][0]["actorId"]])
        self.assertEqual(set(self.world.registry), {11, 12, 13, 14})
        self.assertFalse(any(actor_id < 100 for _, actor_id in self.world.writes))
        vuts[0].pose.location.x = 16
        with self.assertRaisesRegex(ValueError, "overlap"):
            self.runtime(vuts=vuts).prepare(self.world.advance)

    def test_ambiguous_lane_and_occupied_world_reject_before_spawn(self):
        road = self.world.road
        self.world.road = NS(get_waypoint=lambda *a, **kw: NS(is_junction=False, lane_width=3.5,
                              next=lambda _: [_lane(15), _lane(15)]))
        with self.assertRaisesRegex(ValueError, "lane"):
            self.runtime().prepare(self.world.advance)
        self.world.road = road
        self.world.add_vehicle(22, 14.)
        with self.assertRaisesRegex(ValueError, "Unbound"):
            self.runtime().prepare(self.world.advance)
        self.assertFalse(self.world.writes)

    def test_rejected_later_placement_only_removes_owned_actors(self):
        traffic = self.runtime(_plan(_spec(1), _spec(2)))
        spawn = self.world.try_spawn_actor
        self.world.try_spawn_actor = lambda *args: spawn(*args) if len(self.world.registry) == 1 else None
        with self.assertRaisesRegex(RuntimeError, "spawn rejected"):
            traffic.prepare(self.world.advance)
        self.assertTrue(traffic.close(self.world.advance)["restored"])
        self.assertEqual(set(self.world.registry), {11})
        self.assertEqual(self.world.writes.count(("destroy", 101)), 1)

    def test_unknown_spawn_never_reposts_or_claims_cleanup(self):
        def timeout(bp, pose):
            self.world.writes.append(("unknown", bp.id))
            raise TimeoutError("lost spawn receipt")
        self.world.try_spawn_actor = timeout
        traffic = self.runtime()
        with self.assertRaises(TimeoutError):
            traffic.prepare(self.world.advance)
        with self.assertRaises(RuntimeError):
            traffic.prepare(self.world.advance)
        self.assertFalse(traffic.close(self.world.advance)["restored"])
        self.assertEqual(len(self.world.writes), 1)

    def test_lost_role_or_owner_does_not_command_or_destroy_other_actors(self):
        traffic = self.runtime()
        traffic.prepare(self.world.advance)
        self.world.registry[101].attributes["role_name"] = "other"
        writes = list(self.world.writes)
        with self.assertRaisesRegex(RuntimeError, "identity"):
            traffic.before_step(1)
        self.assertFalse(traffic.close(self.world.advance)["restored"])
        self.assertEqual(writes, self.world.writes)
        self.assertIn(101, self.world.registry)

    def test_lost_lease_blocks_all_remaining_writes(self):
        traffic = self.runtime()
        traffic.prepare(self.world.advance)
        self.owned = False
        writes = list(self.world.writes)
        with self.assertRaisesRegex(RuntimeError, "Lost world"):
            traffic.before_step(1)
        self.assertFalse(traffic.close(self.world.advance)["restored"])
        self.assertEqual(writes, self.world.writes)

    def test_lost_batch_receipt_never_reposts_drive_command(self):
        def send(commands, tick):
            result = self.world.apply_batch_sync(commands, tick)
            if commands[0].control.throttle > 0:
                raise TimeoutError("lost control")
            return result
        traffic = self.runtime(batch=send)
        traffic.prepare(self.world.advance)
        with self.assertRaises(TimeoutError):
            traffic.before_step(1)
        self.assertEqual(self.world.registry[101].action.brake, 1.)
        prior = len(self.world.batches)
        with self.assertRaises(RuntimeError):
            traffic.before_step(1)
        self.assertTrue(traffic.close(self.world.advance)["restored"])
        self.assertEqual(len(self.world.batches), prior)

    def test_mismatched_control_readback_and_clock_fail_closed(self):
        traffic = self.runtime()
        traffic.prepare(self.world.advance)
        traffic.before_step(1)
        self.world.registry[101].action.throttle = 0.
        with self.assertRaisesRegex(RuntimeError, "control"):
            traffic.observe(self.world.advance(), 1)
        self.assertEqual(self.world.registry[101].action.brake, 1.)
        self.assertTrue(traffic.close(self.world.advance)["restored"])
        other = self.runtime()
        def timeout():
            self.world.advance()
            raise TimeoutError("lost clock")
        with self.assertRaises(TimeoutError):
            other.prepare(timeout)
        before = self.world.frame
        self.assertFalse(other.close(self.world.advance)["restored"])
        self.assertEqual(self.world.frame, before)
