"""Gateway/official cloud ASGI contract, isolated fake CARLA values, no network or world access."""
import asyncio
from contextlib import nullcontext
from copy import deepcopy
import json
import os
from pathlib import Path
import secrets
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from backend.application.runtime.cloud_fleet import CloudClient, CloudFleet, validate_config
from backend.application.runtime import cloud_fleet_client as transport
from backend.application.runtime.fleet_runtime import cloud_health

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services/cloud-control-service"))
from aw_cloud_control.api import create_app
from aw_cloud_control.protocol import Settings, CLOUD, POLICY, VUTS
from aw_cloud_control.service import ControlService


class Transport:
    """Deliver the exact client HTTP request to the shipped ASGI endpoint in process."""
    def __init__(self, app, *, scheme="http"):
        self.scheme = scheme
        self.app, self.calls, self.override = app, [], None

    def request(self, method, path, body, headers):
        self.calls.append(path)
        self.raw = []
        async def receive():
            return {"type": "http.request", "body": body or b"", "more_body": False}
        async def send(message):
            self.raw.append(message)
        asyncio.run(self.app({"type": "http", "method": method, "path": path, "query_string": b"",
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
            "scheme": self.scheme, "client": ("127.0.0.1" if self.scheme == "http" else "192.0.2.2", 100)}, receive, send))

    def getresponse(self):
        body = self.raw[1]["body"]
        if self.override:
            body = json.dumps(self.override(self.calls[-1], json.loads(body))).encode()
        return nullcontext(NS(status=self.raw[0]["status"],
            headers=NS(get_content_type=lambda: "application/json"), read=lambda n: body[:n]))

    def close(self):
        pass


def transform(p, r):
    return NS(location=p, rotation=r)


def control(**kw):
    return NS(**kw, hand_brake=False, reverse=False)


class Actor:
    def __init__(self, world, number, bp, pose):
        self.world, self.id, self.type_id = world, number, bp.id
        self.attributes = {"role_name": bp.role}
        self.is_alive = True
        self.bounding_box = NS(extent=NS(y=1.))
        self.pose, self.speed, self.last = deepcopy(pose), 0., None

    def apply_control(self, data):
        self.last = data

    def get_control(self):
        return self.last

    def get_velocity(self):
        return NS(x=self.speed, y=0., z=0.)

    def get_transform(self):
        return self.pose

    def destroy(self):
        self.is_alive = False
        self.world.actors.pop(self.id)
        return True


def waypoint(x):
    return NS(is_junction=False, lane_width=3.5, transform=transform(NS(x=x, y=0., z=.1), NS(yaw=0.)),
              next=lambda distance: [waypoint(x + distance)])


class World:
    def __init__(self):
        self.frame, self.actors, self.spawns = 21, {}, 0
        self.map = NS(get_spawn_points=lambda: [waypoint(0.).transform],
                      get_waypoint=lambda loc, **_: waypoint(loc.x))
        self.settings = NS(synchronous_mode=True, fixed_delta_seconds=.05)

    def get_settings(self):
        return self.settings

    def get_map(self):
        return self.map

    def get_actors(self):
        return list(self.actors.values())

    def get_actor(self, actor_id):
        return self.actors.get(actor_id)

    def get_blueprint_library(self):
        def find(name):
            bp = NS(id=name, has_attribute=lambda name: name == "role_name")
            bp.set_attribute = lambda _, v: setattr(bp, "role", v)
            return bp
        return NS(find=find)

    def try_spawn_actor(self, blueprint, pose):
        self.spawns += 1
        a = Actor(self, self.spawns, blueprint, pose)
        self.actors[a.id] = a
        return a

    def get_snapshot(self):
        return NS(frame=self.frame, timestamp=NS(elapsed_seconds=self.frame * .05), find=self.get_actor)

    def tick(self):
        self.frame += 1
        for actor in self.actors.values():
            actor.speed = max(0., actor.speed + .3 * actor.last.throttle - .5 * actor.last.brake)
            actor.pose.location.x += actor.speed * .05
        return self.frame


class CloudFleetTests(TestCase):
    def setUp(self):
        path = self.enterContext(TemporaryDirectory())
        keys = {k: secrets.token_hex(24) for k in ("ADMIN", "TEST", *VUTS)}
        self.environment = {"AW_CLOUD_" + k + "_KEY": v for k, v in keys.items()}
        self.environment["AW_CLOUD_MODE"] = "isolated"
        settings = Settings(Path(path), "isolated", keys["ADMIN"], {v: keys[v] for v in VUTS}, keys["TEST"])
        self.service = self.enterContext(ControlService(settings).running())
        self.app = create_app(service=self.service)
        self.config = {"cloudVersion": CLOUD, "policyVersion": POLICY, "steps": 12,
            "blueprints": ["vehicle.tesla.model3", "vehicle.nissan.patrol"] * 2, "injection": None}
        self.owned = True

    def cluster_env(self):
        env = {**self.environment, "AW_CLOUD_URL": "https://i1.example.test:18102",
               "AW_HIL_CLOUD_CA_FILE": "ca", "AW_HIL_CLOUD_CERT_FILE": "cert", "AW_HIL_CLOUD_KEY_FILE": "key"}
        del env["AW_CLOUD_TEST_KEY"]
        return env

    def test_cluster_identity_health_signed_schedule_and_ack_without_injection(self):
        env = self.cluster_env()
        cfg = Settings(Path(self.enterContext(TemporaryDirectory())), "production", env["AW_CLOUD_ADMIN_KEY"],
                       {v: env[f"AW_CLOUD_{v}_KEY"] for v in VUTS})
        control = self.enterContext(ControlService(cfg).running())
        wire = Transport(create_app(service=control, cluster=True), scheme="https")
        with patch.object(transport.ssl, "create_default_context") as tls, \
                patch.object(transport, "HTTPSConnection", return_value=wire) as https, \
                patch.dict(os.environ, env, clear=True):
            cloud_health()
            https.assert_called_once_with("i1.example.test", 18102, timeout=2., context=tls.return_value)
            run = str(uuid4())
            client = CloudClient(run)
            self.addCleanup(client.close)
            https.assert_called_with("i1.example.test", 18102, timeout=3, context=tls.return_value)
            tls.assert_called_with(cafile="ca")
            tls.return_value.load_cert_chain.assert_called_with("cert", "key")
            client.verify()
            with self.assertRaises(ValueError):
                client.schedule(100, 1050, [], {"kind": "conflict"})
            messages = [{"vutId": v, "frame": 100, "timestampMs": 1050, "seq": 1,
                         "x": i * 30, "y": 1., "speedMps": 0., "yawDeg": 0} for i, v in enumerate(VUTS)]
            result = client.schedule(100, 1050, messages, None)
            self.assertIsNone(result["injection"])
            acks = [{k: cmd[k] for k in ("vutId", "frame", "commandId")} | {"applied": True, "speedMps": 0.}
                    for cmd in result["commands"]]
            client.acknowledge(100, acks)
            self.assertEqual(wire.calls, ["/health", "/health", f"/v1/runs/{run}/schedule", f"/v1/runs/{run}/ack"])
            wire.override = lambda path, body: {**body, "mode": "isolated"}
            with self.assertRaises(RuntimeError):
                client.verify()

    def test_cluster_incomplete_tls_or_injector_credentials_fail_closed(self):
        env = self.cluster_env()
        with patch.object(transport, "HTTPSConnection") as https, patch.object(transport, "HTTPConnection") as http:
            for change in ({"AW_CLOUD_URL": "http://127.0.0.1:18085"}, {"AW_CLOUD_URL": "http://i1:18102"},
                           {"AW_CLOUD_MODE": "production"}, {"AW_CLOUD_TEST_KEY": "x" * 32},
                           {"AW_HIL_FLEET_KEY": env["AW_CLOUD_ADMIN_KEY"]},
                           *({key: ""} for key in transport.TLS_SETTINGS)):
                with self.subTest(change=list(change)), self.assertRaises(ValueError):
                    CloudClient(str(uuid4()), env={**env, **change})
            https.assert_not_called()
            http.assert_not_called()

    def make(self, plan=None, *, apply_batch=None):
        self.run_id = str(uuid4())
        self.client = CloudClient(self.run_id, env=self.environment)
        self.transport = self.client._connection = Transport(self.app)
        self.world = World()
        def guard():
            if not self.owned:
                raise RuntimeError("world changed")
        carla = NS(Location=NS, Transform=transform, VehicleControl=control,
                   command=NS(ApplyVehicleControl=lambda actor_id, data: NS(actor_id=actor_id, control=data)))
        return CloudFleet(self.world, carla, {**self.config, "injection": plan}, self.run_id,
                          check_owner=guard, client=self.client, apply_batch=apply_batch)

    def batch_fleet(self, fault=None):
        self.batches, self.trace = [], []
        def batch(commands, do_tick):
            self.batches.append((self.world.frame, do_tick, commands))
            self.trace.append("batch")
            results = []
            for command in commands:
                error = ""
                if command.actor_id == 3 and len(commands) == 4 and fault in ("rejected", "unapplied"):
                    if fault == "rejected":
                        error = "control refused"
                else:
                    self.world.get_actor(command.actor_id).last = command.control
                results.append(NS(actor_id=command.actor_id, error=error))
            if len(commands) == 4:
                if fault == "timeout":
                    raise TimeoutError("lost native batch response after delivery")
                if fault == "partial":
                    return results[:-1]
            return results

        fleet = self.make(apply_batch=batch)
        tick = self.world.tick
        def advance():
            self.trace.append("tick")
            return tick()
        self.world.tick = advance
        ready = fleet.prepare()
        self.assertEqual([[cmd.actor_id for cmd in call[2]] for call in self.batches], [[1], [2], [3], [4]])
        self.assertTrue(all(not tick and cmds[0].control.brake == 1. for _, tick, cmds in self.batches))
        for actor in self.world.get_actors():
            def read(a=actor):
                self.trace.append("read" + str(a.id))
                return a.last
            actor.get_control = read
            actor.apply_control = lambda _: self.fail("unexpected direct fallback after batch command")
        self.trace.clear()
        self.batches.clear()
        return fleet, ready

    def test_batch_four_vehicle_order_same_tick_and_per_actor_readback_before_ack(self):
        fleet, ready = self.batch_fleet()
        def reversed_schedule(path, body):
            self.trace.append(path.rsplit("/", 1)[-1])
            if path.endswith("/schedule"):
                body["commands"].reverse()
            return body
        self.transport.override = reversed_schedule
        for actor in self.world.get_actors():
            actor.speed = 4.5 + actor.id * .3
        row = fleet.step()
        self.assertEqual(self.trace, ["schedule", "batch", "tick", "read1", "read2", "read3", "read4", "ack"])
        self.assertEqual(len(self.batches), 1)
        frame, do_tick, commands = self.batches[0]
        self.assertIs(do_tick, False)
        self.assertEqual(frame, ready["frame"])
        self.assertEqual(row["frame"], frame + 1)
        self.assertEqual([command.actor_id for command in commands], [1, 2, 3, 4])
        self.assertEqual(len({cmd.control.throttle for cmd in commands}), 4)
        for command, vehicle in zip(commands, row["vehicles"]):
            self.assertEqual(command.actor_id, vehicle["actorId"])
            self.assertEqual(command.control.throttle, vehicle["control"]["throttle"])
            self.assertEqual(vehicle["command"]["vutId"], vehicle["vutId"])
            self.assertTrue(vehicle["acknowledged"])
        self.assertTrue(fleet.close()["restored"])

    def test_batch_rejection_missing_result_and_uncertain_delivery_only_allow_safety_brakes(self):
        for fault in ("rejected", "partial", "timeout"):
            with self.subTest(fault=fault):
                fleet, ready = self.batch_fleet(fault)
                with self.assertRaises(TimeoutError if fault == "timeout" else RuntimeError):
                    fleet.step()
                with self.assertRaises(RuntimeError):
                    fleet.step()
                receipt = fleet.close()
                self.assertTrue(receipt["brakeConfirmed"])
                self.assertTrue(receipt["restored"])
                self.assertEqual(receipt, fleet.close())
                pending = receipt["failedStep"]
                self.assertEqual(pending["stage"], "control")
                self.assertEqual(pending["ackState"], "notSent")
                self.assertEqual(pending["submitted"], [])
                self.assertEqual(list(pending["batchRequested"]), list(VUTS))
                self.assertEqual(len(self.batches), 5)
                self.assertEqual([len(commands) for _, _, commands in self.batches], [4, 1, 1, 1, 1])
                self.assertTrue(all(frame == ready["frame"] and do_tick is False
                                    for frame, do_tick, _ in self.batches))
                brakes = [commands[0] for _, _, commands in self.batches[1:]]
                self.assertEqual([cmd.actor_id for cmd in brakes], [1, 2, 3, 4])
                self.assertTrue(all(cmd.control.throttle == 0 and cmd.control.brake == 1 for cmd in brakes))
                self.assertEqual(sum(p.endswith("/schedule") for p in self.transport.calls), 1)
                self.assertFalse(any(p.endswith("/ack") for p in self.transport.calls))

    def test_batch_success_without_native_effect_never_acknowledges_or_resends(self):
        fleet, _ = self.batch_fleet("unapplied")
        with self.assertRaisesRegex(RuntimeError, "readback"):
            fleet.step()
        with self.assertRaises(RuntimeError):
            fleet.step()
        receipt = fleet.close()
        self.assertTrue(receipt["restored"])
        pending = receipt["failedStep"]
        self.assertEqual(pending["stage"], "readback")
        self.assertEqual(pending["ackState"], "notSent")
        self.assertEqual(len(pending["submitted"]), 4)
        self.assertEqual([v["vutId"] for v in pending["vehicles"]], ["V1", "V2"])
        self.assertEqual([len(commands) for _, _, commands in self.batches], [4, 1, 1, 1, 1])
        self.assertFalse(any(p.endswith("/ack") for p in self.transport.calls))

    def test_batch_cleanup_requires_consecutive_absence_in_snapshot_and_live_registry_without_destroy_retry(self):
        for remains in (False, True):
            with self.subTest(remains=remains):
                fleet, ready = self.batch_fleet()
                removed = []
                snapshot, get_actor = self.world.get_snapshot, self.world.get_actor
                for actor in self.world.get_actors():
                    def destroy(a=actor):
                        removed.append(a.id)
                        return Actor.destroy(a)
                    actor.destroy = destroy
                # One brake tick precedes cleanup. Make stale removal evidence
                # visible on separate frames in each independent native source.
                def observe():
                    snap = snapshot()
                    snap.find = get_actor
                    if snap.frame == ready["frame"] + 2:
                        snap.find = lambda actor_id: NS(id=actor_id) if actor_id == 4 else None
                    return snap
                def lookup(actor_id):
                    if actor_id == 2 and not self.world.actors:
                        return NS(id=actor_id, is_alive=remains or self.world.frame == ready["frame"] + 4)
                    return get_actor(actor_id)
                self.world.get_snapshot, self.world.get_actor = observe, lookup
                result = fleet.close()
                self.assertEqual(result["restored"], not remains)
                checks = result["cleanupChecks"]
                self.assertEqual(checks[0]["inSnapshot"], [4])
                self.assertEqual(checks[2]["inRegistry"], [2])
                self.assertEqual(checks[2]["liveActors"], [2])
                self.assertEqual(len(checks), 8 if remains else 5)
                if not remains:
                    self.assertTrue(all(not c["inSnapshot"] and not c["liveActors"] and c["inRegistry"] == [2]
                                        for c in checks[-2:]))
                self.assertEqual(result, fleet.close())
                self.assertEqual(sorted(removed), [1, 2, 3, 4])

    def test_empty_world_to_four_distinct_native_actors_and_signed_per_car_ack(self):
        fleet = self.make()
        ready = fleet.prepare()
        self.assertEqual([v["blueprint"] for v in ready["vehicles"]], self.config["blueprints"])
        self.assertEqual([v["x"] for v in ready["vehicles"]], [60., 40., 20., 0.])
        self.assertEqual(len(set(v["actorId"] for v in ready["vehicles"])), 4)
        rows = [fleet.step() for _ in range(12)]
        for step, row in enumerate(rows, 1):
            self.assertEqual(row["step"], step)
            self.assertEqual(row["frame"], ready["frame"] + step)
            self.assertEqual(row["frame"], row["inputFrame"] + 1)
            self.assertEqual(row["alerts"], [])
            self.assertIsNone(row["injection"])
            for vehicle in row["vehicles"]:
                self.assertEqual(vehicle["command"]["frame"], row["inputFrame"])
                self.assertEqual(vehicle["ack"]["commandId"], vehicle["command"]["id"])
                self.assertEqual(vehicle["bsm"]["vutId"], vehicle["vutId"])
                self.assertEqual(vehicle["bsm"]["seq"], step)
                self.assertTrue(vehicle["acknowledged"])
                self.assertGreater(vehicle["speedMps"], 0.)
                self.assertEqual(vehicle["control"], vehicle["requestedControl"])
        self.assertEqual(len(self.transport.calls), 1 + 2 * 12)
        self.assertEqual(self.service.groups[self.run_id].counts["ack"], 12)
        with self.assertRaises(RuntimeError):
            fleet.step()
        result = fleet.close()
        self.assertTrue(result["restored"])
        self.assertTrue(result["brakeConfirmed"])
        self.assertEqual(sorted(result["destroyedActorIds"]), [1, 2, 3, 4])
        self.assertFalse(self.world.actors)
        self.assertEqual(fleet.close(), result)

    def test_injection_goes_through_official_api_then_degrades_and_recovers(self):
        for kind, value in (("position", 998), ("positionY", -451.5), ("speed", 99.8), ("timestamp", 1),
                            ("delay", 400), ("drop", 0), ("disconnect", 0), ("duplicate", 0),
                            ("reorder", 0), ("conflict", 0)):
            with self.subTest(kind=kind):
                fleet = self.make({"vutId": "V2", "kind": kind, "value": value, "step": 3})
                fleet.prepare()
                previous = [fleet.step(), fleet.step()][-1]
                injected = fleet.step()
                recovered = fleet.step()
                self.assertEqual(previous["status"], "normal")
                self.assertEqual(injected["status"], "degraded")
                self.assertTrue(injected["alerts"])
                self.assertEqual(injected["injection"]["before"], injected["vehicles"][1]["bsm"])
                self.assertEqual(injected["injection"]["kind"], kind)
                self.assertTrue(all(v["control"]["brake"] == 1. for v in injected["vehicles"]))
                self.assertEqual(recovered["status"], "normal")
                self.assertEqual(sum(path.endswith("/inject") for path in self.transport.calls), 1)
                self.assertTrue(fleet.close()["restored"])

    def test_config_rejects_aliases_unbounded_plans_and_type_coercion(self):
        valid = {"vutId": "V2", "kind": "delay", "value": 1, "step": 3}
        for bad in ({"kind": "unknown"}, {"step": 2}, {"step": 10}, {"vutId": "V5"}, {"value": True},
                    {"value": 1.2}, {"value": 60001}, {"kind": "position", "value": float("nan")},
                    {"kind": "drop", "value": 1}, {"extra": 0}):
            with self.assertRaises(ValueError):
                validate_config({**self.config, "injection": {**valid, **bad}})
        for bad in ({"steps": 11}, {"blueprints": ["vehicle.*"] * 4}, {"steps": 241}, {"unknown": 1}):
            with self.assertRaises(ValueError):
                validate_config({**self.config, **bad})

    def test_partial_placement_rejected_stops_and_removes_only_confirmed_actors(self):
        fleet = self.make()
        spawn = self.world.try_spawn_actor
        self.world.try_spawn_actor = lambda bp, pose: spawn(bp, pose) if self.world.spawns < 2 else None
        with self.assertRaisesRegex(RuntimeError, "placement"):
            fleet.prepare()
        self.assertTrue(fleet.close()["restored"])
        self.assertFalse(self.world.actors)

    def test_unknown_creation_is_locked_even_when_no_actor_is_visible(self):
        fleet = self.make()
        def timeout(*_):
            raise TimeoutError("CARLA timeout")
        self.world.try_spawn_actor = timeout
        with self.assertRaises(TimeoutError):
            fleet.prepare()
        self.assertFalse(fleet.close()["restored"])
        with self.assertRaises(RuntimeError):
            fleet.prepare()

    def test_nonisolated_and_untrusted_origins_or_reused_credentials_refused_before_any_request(self):
        for override in ({"AW_CLOUD_URL": "https://example.invalid"}, {"AW_CLOUD_URL": "http://localhost:18085"},
                         {"AW_CLOUD_MODE": "production"}, {"AW_CLOUD_URL": "http://user@127.0.0.1:18085"},
                         {"AW_CLOUD_V1_KEY": self.environment["AW_CLOUD_TEST_KEY"]}):
            with self.assertRaises(ValueError):
                CloudClient(str(uuid4()), env={**self.environment, **override})
        fleet = self.make()
        self.transport.override = lambda _, body: {**body, "mode": "production"}
        with self.assertRaises(RuntimeError):
            fleet.prepare()
        self.assertEqual(self.world.spawns, 0)
        self.assertTrue(fleet.close()["restored"])

    def test_command_receipt_and_ack_failures_stop_all_without_reissuing(self):
        for path, change in (("schedule", lambda b: b["commands"][0].update(targetSpeedMps=99)),
                             ("schedule", lambda b: b.update(frame=0)),
                             ("ack", lambda b: b["acks"][0].update(applied=False))):
            fleet = self.make()
            fleet.prepare()
            def tamper(url, body):
                if url.endswith(path):
                    change(body)
                return body
            self.transport.override = tamper
            with self.assertRaises(RuntimeError):
                fleet.step()
            self.assertTrue(all(actor.last.brake == 1 for actor in self.world.get_actors()))
            with self.assertRaises(RuntimeError):
                fleet.step()
            self.assertEqual(sum(url.endswith(path) for url in self.transport.calls), 1)
            cleanup = fleet.close()
            self.assertTrue(cleanup["restored"])
            failed = cleanup["failedStep"]
            self.assertEqual(failed["stage"], path)
            self.assertEqual(len(failed["bsm"]), 4)
            if path == "ack":
                self.assertEqual(failed["ackState"], "unknown")
                self.assertEqual(len(failed["commands"]), 4)
                self.assertEqual(len(failed["vehicles"]), 4)
                self.assertTrue(all("acknowledged" not in v for v in failed["vehicles"]))
            else:
                self.assertEqual(failed["ackState"], "notSent")
                self.assertNotIn("commands", failed)

    def test_native_control_mismatch_prevents_positive_ack(self):
        fleet = self.make()
        fleet.prepare()
        self.world.actors[1].get_control = lambda: control(throttle=0., steer=0., brake=1.)
        with self.assertRaisesRegex(RuntimeError, "readback"):
            fleet.step()
        self.assertFalse(any(url.endswith("/ack") for url in self.transport.calls))
        self.assertTrue(fleet.close()["restored"])

    def test_ownership_loss_blocks_cross_world_writes_and_cleanup(self):
        fleet = self.make()
        fleet.prepare()
        self.owned = False
        before = self.world.frame
        with self.assertRaisesRegex(RuntimeError, "world changed"):
            fleet.step()
        self.assertFalse(fleet.close()["restored"])
        self.assertEqual(self.world.frame, before)
        self.assertEqual(len(self.world.actors), 4)

    def test_replaced_vut_role_never_receives_cleanup_commands(self):
        fleet = self.make()
        fleet.prepare()
        changed = self.world.actors[3]
        previous = changed.last
        changed.attributes["role_name"] = "external"
        with self.assertRaisesRegex(RuntimeError, "identity"):
            fleet.step()
        self.assertFalse(fleet.close()["restored"])
        self.assertIs(changed.last, previous)
        self.assertEqual(list(self.world.actors), [3])

    def test_unknown_tick_is_never_repeated_during_cleanup(self):
        fleet = self.make()
        fleet.prepare()
        original = self.world.tick
        def timeout():
            original()
            raise TimeoutError("lost native tick receipt")
        before = self.world.frame
        self.world.tick = timeout
        with self.assertRaises(TimeoutError):
            fleet.step()
        self.assertFalse(fleet.close()["restored"])
        self.assertEqual(self.world.frame, before + 1)
        self.assertFalse(self.world.actors)
