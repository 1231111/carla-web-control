"""Real durable policy/API transactions with explicit software fixtures only."""
from copy import deepcopy
from unittest.mock import patch
from pathlib import Path
import sys
import tempfile
import unittest

SERVICE = Path(__file__).resolve().parents[1]
ROOT = next(p for p in SERVICE.parents if (p / "cluster_runtime").is_dir())
for directory in (ROOT, SERVICE):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))

from fastapi import HTTPException
from fastapi.testclient import TestClient
from cluster_runtime.exam_contracts import canonical_hash, output_header
from cluster_runtime.input_catalog import fixed_check_frame
from cluster_runtime.transport import VERSION, VERSION_HEADER
from aw_cloud_control.api import create_app
from aw_cloud_control.exam import ACK_VERSION, EXCHANGE_VERSION, RUN_VERSION, ExamCloudControl
from aw_cloud_control.protocol import POLICY, Settings, VUTS
from aw_cloud_control.policy import SHARED_RESERVATION_POLICY, shared_reservation_commands


ADMIN = "exam-fixture-admin-"*3
KEYS = {v: ("exam-fixture-"+v)*4 for v in VUTS}
VEHICLES = ["car-a", "car-b", "car-c", "car-d"]
SELECTED = [{"inputId": "cloud_bsm", "frequencyHz": 20., "required": True}]


def binding(runner="cooperative", run="exam-run"):
    return {"contractVersion": RUN_VERSION, "runId": run, "vehicleIds": VEHICLES,
        "implementationVersion": POLICY if runner == "cooperative" else "external-fixture-v1", "configurationHash": "a"*64,
        "selectedInputs": SELECTED, "deadlineMs": 500., "runner": runner,
        "constraints": {"maxSpeedMps": 5., "allowedLanes": [], "priorityOrder": VEHICLES,
            "conflictZones": [{"id": "intersection", "polygon": [{"x": -5., "y": -5., "z": 0.},
                {"x": 5., "y": -5., "z": 0.}, {"x": 5., "y": 5., "z": 0.}, {"x": -5., "y": 5., "z": 0.}]}]}}


def frame(index=0, run="exam-run"):
    value = fixed_check_frame("cloud_control", SELECTED)
    value.update(runId=run, vehicleId=VEHICLES[0], frameId=200+index, simTimeSec=10.+index*.05, deadlineMs=500.)
    observation = value["inputs"]["cloud_bsm"]
    observation.update(frameId=value["frameId"], simTimeSec=value["simTimeSec"])
    data = observation["data"]
    data.update(vehicles=[{"vehicleId": vehicle, "position": {"x": float(i*30), "y": 0., "z": 0.},
        "speedMps": 0., "headingRad": 0., "intent": "proceed", "sequence": index} for i, vehicle in enumerate(VEHICLES)],
        constraints=deepcopy(binding()["constraints"]), conflictZones=deepcopy(binding()["constraints"]["conflictZones"]))
    return value


def acks(reply, stage="constraint-applied", *, reject=None):
    return {"contractVersion": ACK_VERSION, "runId": reply["runId"], "frameId": reply["frameId"],
        "simTimeSec": reply["simTimeSec"], "stage": stage, "acks": [{"vehicleId": command["vehicleId"],
            "commandHash": canonical_hash(command), "accepted": command["vehicleId"] != reject,
            "reason": "fixture-rejection" if command["vehicleId"] == reject else "",
            "nativeFrameId": None if stage == "constraint-applied" else reply["frameId"]+1,
            "source": "vehicle-constraint-router" if stage == "constraint-applied" else "carla-control-readback"} for command in reply["commands"]]}


class CloudExamTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings = Settings(Path(self.temp.name), "production", ADMIN, KEYS)
        self.now = 10000
        self.service = ExamCloudControl(self.settings, lambda: self.now)
        self.context = self.service.running()
        self.context.__enter__()
        self.addCleanup(self.close_context)
        self.service.bind(binding())

    def close_context(self):
        if self.context:
            self.context.__exit__(None, None, None)
            self.context = None

    def cycle(self, index=0):
        reply = self.service.frame(frame(index))
        self.service.acknowledge(acks(reply))
        state = self.service.acknowledge(acks(reply, "native-readback"))
        self.assertEqual(state["state"], "ready")
        self.assertFalse(state["productionAccepted"])
        return reply

    def test_four_bsm_reuses_cooperative_policy_constraints_not_pedals(self):
        request = frame()
        # Two perpendicular approaches: the second must yield/stop.
        bsm = request["inputs"]["cloud_bsm"]["data"]["vehicles"]
        bsm[1].update(position={"x": 12., "y": -10., "z": 0.}, headingRad=1.5707963267948966)
        reply = self.service.frame(request)
        self.assertEqual(reply["contractVersion"], "cloud_control/1")
        self.assertEqual({c["vehicleId"] for c in reply["commands"]}, set(VEHICLES))
        self.assertTrue(all(c["targetSpeedMps"] <= 5 for c in reply["commands"]))
        self.assertEqual(reply["commands"][1]["action"], "yield")
        self.assertTrue(all(not {"throttle", "brake", "steer"} & c.keys() for c in reply["commands"]))

    def test_two_distinct_ack_stages_and_exact_next_frame(self):
        reply = self.service.frame(frame())
        self.assertEqual(self.service.query("exam-run")["state"], "awaiting-constraint-ack")
        with self.assertRaises(HTTPException):
            self.service.acknowledge(acks(reply, "native-readback"))
        self.assertEqual(self.service.acknowledge(acks(reply))["state"], "awaiting-native-ack")
        with self.assertRaises(HTTPException):
            self.service.frame(frame(1))
        self.assertEqual(self.service.acknowledge(acks(reply, "native-readback"))["state"], "ready")
        self.cycle(1)

    def test_shared_polygon_reservation_waits_for_actual_entry_exit_and_journals_yield(self):
        cfg = binding(run="shared-run")
        cfg.update(implementationVersion="shared-candidate-1", policyVersion=SHARED_RESERVATION_POLICY)
        self.service.bind(cfg)
        old = None
        def request(index, inside=None):
            value = frame(index, run="shared-run")
            for n, row in enumerate(value["inputs"]["cloud_bsm"]["data"]["vehicles"]):
                row["position"] = {"x": float(-20-n*10), "y": -20., "z": 0.}
            if inside:
                row = next(r for r in value["inputs"]["cloud_bsm"]["data"]["vehicles"] if r["vehicleId"] == inside)
                row["position"] = {"x": 0., "y": 0., "z": 0.}
            return value
        # Direct pure policy covers geometry transitions with a clearly tagged
        # synthetic BSM source, not a native CARLA passage claim.
        completed = []
        index = 0
        for vehicle in VEHICLES:
            commands, old, _ = shared_reservation_commands(request(index), old)
            self.assertEqual([c["vehicleId"] for c in commands if c["action"] == "proceed"], [vehicle])
            self.assertTrue(all(c['action']=='stop' and c['targetSpeedMps']==0. for c in commands if c['vehicleId'] in completed))
            self.assertTrue(all(c["targetSpeedMps"] == 0 for c in commands if c["action"] == "yield"))
            index += 1
            _, old, entered = shared_reservation_commands(request(index, vehicle), old)
            self.assertTrue(any(e["kind"] == "zone-entry" for e in entered))
            index += 1
            _, old, exited = shared_reservation_commands(request(index), old)
            completed.append(vehicle)
            self.assertEqual(old["completed"], completed)
            self.assertTrue(any(e["kind"] == "zone-exit" for e in exited))
            index += 1
        self.assertIsNone(old["active"])
        commands, old, _ = shared_reservation_commands(request(index), old)
        self.assertTrue(all(c['action']=='stop' and c['targetSpeedMps']==0. for c in commands))
        initial = request(0)
        reply = self.service.frame(initial)
        receipt = self.service.query("shared-run")
        self.assertEqual(receipt["coordination"]["contractVersion"], SHARED_RESERVATION_POLICY)
        self.assertEqual(receipt["coordination"]["reservation"]["completed"], [])
        self.assertEqual(len([e for e in receipt["coordination"]["events"] if e["kind"] == "yield-command"]), 3)
        self.service.acknowledge(acks(reply)); self.service.acknowledge(acks(reply, "native-readback"))

    def test_shared_reservation_rejects_initial_inside_reentry_or_unadmitted_entry_with_all_stop(self):
        for vehicle in VEHICLES:
            request = frame()
            commands, state, _ = shared_reservation_commands(request)
            self.assertTrue(state["unsafe"])  # first VUT starts within this test polygon
            self.assertTrue(all(c["action"] == "stop" and c["targetSpeedMps"] == 0 for c in commands))
            clean = frame()
            for row in clean["inputs"]["cloud_bsm"]["data"]["vehicles"]:
                row["position"] = {"x": -30., "y": -30., "z": 0.}
            _, state, _ = shared_reservation_commands(clean)
            if vehicle != VEHICLES[0]:
                next(r for r in clean["inputs"]["cloud_bsm"]["data"]["vehicles"] if r["vehicleId"] == vehicle)["position"] = {"x": 0., "y": 0., "z": 0.}
                commands, _, events = shared_reservation_commands(clean, state)
                self.assertTrue(all(c["action"] == "stop" for c in commands))
                self.assertTrue(any(e["kind"] == "group-stop" for e in events))

    def test_external_shared_candidate_is_audited_without_substituting_its_output(self):
        cfg = binding('external', 'shared-external')
        cfg.update(implementationVersion='shared-candidate-1', policyVersion=SHARED_RESERVATION_POLICY)
        self.service.bind(cfg)
        request = frame(run='shared-external')
        for i, row in enumerate(request['inputs']['cloud_bsm']['data']['vehicles']):
            row['position'] = {'x':float(-20-i*10),'y':-20.,'z':0.}
        commands, _, _ = shared_reservation_commands(request)
        output = {**output_header(request,'cloud_control'),'commands':commands}
        bad = deepcopy(output);bad['commands'][1].update(action='proceed',targetSpeedMps=5.)
        value = {'contractVersion':EXCHANGE_VERSION,'input':request,'output':bad}
        with self.assertRaises(HTTPException):self.service.external(value)
        accepted = self.service.external({**value,'output':output})
        self.assertEqual(accepted,output)
        self.assertEqual(self.service.query('shared-external')['coordination']['reservation']['active'],VEHICLES[0])

    def test_external_policy_is_explicit_and_never_inferred_from_implementation_name(self):
        cfg = binding('external', 'unqualified-name')
        cfg['implementationVersion'] = SHARED_RESERVATION_POLICY
        self.service.bind(cfg)
        request = frame(run='unqualified-name')
        # A matching display/version string alone has no shared-policy authority.
        output = {**output_header(request,'cloud_control'),'commands':[
            {'vehicleId':v,'action':'stop','targetSpeedMps':0.,'targetLane':None,
             'priority':i,'validUntilFrame':request['frameId']}for i,v in enumerate(VEHICLES)]}
        self.service.external({'contractVersion':EXCHANGE_VERSION,'input':request,'output':output})
        self.assertNotIn('coordination',self.service.query('unqualified-name'))
        invalid = binding(run='unsupported-policy');invalid['policyVersion']='guessed-shared-v1'
        with self.assertRaises(HTTPException):self.service.bind(invalid)

    def test_shared_next_vehicle_cannot_enter_on_previous_holders_exit_observation(self):
        request = frame()
        rows = request["inputs"]["cloud_bsm"]["data"]["vehicles"]
        for row in rows:
            row["position"] = {"x": -30., "y": -30., "z": 0.}
        _, state, _ = shared_reservation_commands(request)
        rows[0]["position"] = {"x": 0., "y": 0., "z": 0.}
        _, state, _ = shared_reservation_commands(request, state)
        # VUT2 still held a yield/zero-speed command when this motion occurred.
        rows[0]["position"] = {"x": 30., "y": 30., "z": 0.}
        rows[1]["position"] = {"x": 0., "y": 0., "z": 0.}
        commands, state, events = shared_reservation_commands(request, state)
        self.assertTrue(state["unsafe"])
        self.assertTrue(all(command["action"] == "stop" and command["targetSpeedMps"] == 0.
                            for command in commands))
        self.assertTrue(any(event["kind"] == "group-stop" and
                            event["reason"] == "invalid-shared-occupancy" for event in events))

    def test_ack_wrong_command_vehicle_run_source_and_frame_rejected(self):
        reply = self.service.frame(frame())
        for edit in [lambda a: a.update(runId="other"), lambda a: a.update(frameId=199),
            lambda a: a["acks"][0].update(commandHash="b"*64),
            lambda a: a["acks"][1].update(vehicleId=VEHICLES[0]),
            lambda a: a["acks"][0].update(source="software-stage"),
            lambda a: a["acks"][0].update(nativeFrameId=200)]:
            with self.subTest(edit=edit):
                bad = acks(reply); edit(bad)
                with self.assertRaises(HTTPException):
                    self.service.execute("ack", bad)
        self.assertEqual(self.service.query("exam-run")["state"], "awaiting-constraint-ack")
        self.assertTrue(any(e["event"] == "rejected" for e in self.service.runs["exam-run"]["events"]))

    def test_timeout_and_negative_ack_force_all_four_stop_next_frame(self):
        reply = self.service.frame(frame())
        state = self.service.acknowledge(acks(reply, reject=VEHICLES[1]))
        self.assertEqual(state["state"], "degraded")
        reply = self.service.frame(frame(1))
        self.assertTrue(all(c["action"] == "stop" and c["targetSpeedMps"] == 0. for c in reply["commands"]))
        self.now += self.settings.ack_timeout_ms
        state = self.service.query("exam-run")
        self.assertEqual(state["state"], "degraded")
        with self.assertRaises(HTTPException):
            self.service.acknowledge(acks(reply))
        reply = self.service.frame(frame(2))
        self.assertTrue(all(c["action"] == "stop" for c in reply["commands"]))

    def test_same_frame_retry_idempotence_conflict_and_monotonic_sequences(self):
        request = frame()
        reply = self.service.frame(request)
        self.assertEqual(self.service.frame(deepcopy(request)), reply)
        bad = deepcopy(request)
        bad["inputs"]["cloud_bsm"]["data"]["vehicles"][0]["position"]["x"] = 1.
        with self.assertRaises(HTTPException): self.service.frame(bad)
        self.service.acknowledge(acks(reply)); self.service.acknowledge(acks(reply, "native-readback"))
        bad = frame(1)
        bad["inputs"]["cloud_bsm"]["data"]["vehicles"][0]["sequence"] = 0
        reply = self.service.frame(bad)
        self.assertTrue(all(c["action"] == "stop" for c in reply["commands"]))

    def test_external_output_honours_frozen_max_lane_and_exact_contract(self):
        cfg = binding("external", "external-run")
        self.service.bind(cfg)
        request = frame(run="external-run")
        output = {**output_header(request, "cloud_control"), "commands": [{"vehicleId": v, "action": "stop", "targetSpeedMps": 0.,
            "targetLane": None, "priority": i, "validUntilFrame": request["frameId"]} for i, v in enumerate(VEHICLES)]}
        value = {"contractVersion": EXCHANGE_VERSION, "input": request, "output": output}
        for edit in [lambda v: v["output"].update(frameId=199),
            lambda v: v["output"]["commands"][0].update(targetSpeedMps=8.),
            lambda v: v["output"]["commands"][0].update(targetLane="unfrozen-lane"),
            lambda v: v["output"]["commands"][0].update(steer=1.),
            lambda v: v["output"]["commands"][0].update(targetSpeedMps=float("nan"))]:
            bad = deepcopy(value); edit(bad)
            with self.assertRaises((ValueError, HTTPException)): self.service.execute("external", bad)
        self.assertEqual(self.service.external(value), output)

    def test_truth_constraints_vehicle_clock_mutation_and_binding_rejected(self):
        for edit in [lambda f: f["inputs"].update(gt_objects=[]),
            lambda f: f["inputs"]["cloud_bsm"]["data"]["constraints"].update(maxSpeedMps=60),
            lambda f: f["inputs"]["cloud_bsm"]["data"]["vehicles"][0].update(vehicleId="other"),
            lambda f: f.update(deadlineMs=501), lambda f: f["inputs"]["cloud_bsm"].update(frameId=199)]:
            bad = frame(); edit(bad)
            with self.assertRaises((HTTPException, ValueError)): self.service.execute("frame", bad)
        bad = binding(); bad["configurationHash"] = "b"*64
        with self.assertRaises(HTTPException): self.service.bind(bad)
        self.cycle()
        bad = frame(1); bad.update(simTimeSec=12.)
        bad["inputs"]["cloud_bsm"]["simTimeSec"] = 12.
        with self.assertRaises(HTTPException): self.service.frame(bad)

    def test_durable_restart_state_and_journal_tamper_fail_closed(self):
        self.cycle()
        self.close_context()
        restored = ExamCloudControl(self.settings, lambda: self.now)
        with restored.running():
            self.assertEqual(restored.query("exam-run")["frameId"], 200)
            self.assertEqual(restored.query("exam-run")["state"], "ready")
            reply = restored.frame(frame(1))
            self.assertEqual(reply["frameId"], 201)
        path = self.settings.data_dir/"exam"/"cloud-v1.jsonl"
        raw = path.read_bytes().replace(b'"frameId":201', b'"frameId":301', 1)
        path.write_bytes(raw)
        with self.assertRaises(ValueError):
            with ExamCloudControl(self.settings).running(): pass

    def test_durable_write_failure_disables_emission_and_second_writer_blocked(self):
        with self.assertRaises(OSError):
            with ExamCloudControl(self.settings).running(): pass
        with patch.object(self.service.journal, "append", side_effect=OSError("fixture fsync failed")):
            with self.assertRaises(OSError): self.service.frame(frame())
        self.assertTrue(self.service.journal.failed)
        with self.assertRaises(HTTPException): self.service.frame(frame())

    def test_restart_expired_pending_native_ack_requires_stop(self):
        reply = self.service.frame(frame())
        self.service.acknowledge(acks(reply))
        self.close_context()
        self.now += self.settings.ack_timeout_ms
        restored = ExamCloudControl(self.settings, lambda: self.now)
        with restored.running():
            self.assertEqual(restored.query("exam-run")["state"], "degraded")
            reply = restored.frame(frame(1))
            self.assertTrue(all(c["action"] == "stop" for c in reply["commands"]))

    def test_explicit_abort_preserves_pending_acks_without_claiming_native_stop(self):
        reply = self.service.frame(frame())
        self.service.acknowledge(acks(reply))
        with self.assertRaises(HTTPException): self.service.close("exam-run")
        state = self.service.abort({"runId": "exam-run", "reason": "runtime native frame failed; actor cleanup handled by runtime"})
        self.assertEqual(state["state"], "aborted")
        self.assertTrue(state["safetyStopRequired"])
        self.assertNotIn("native-readback", state["acks"])
        event = self.service.runs["exam-run"]["events"][-1]
        self.assertEqual(event["pendingStage"], "awaiting-native-ack")
        self.assertFalse(event["nativeStopClaimed"])
        self.assertEqual(self.service.abort({"runId": "exam-run", "reason": "repeat"})["state"], "aborted")
        with self.assertRaises(HTTPException): self.service.frame(frame(1))

    def test_api_uses_production_tls_bearer_version_and_no_proxy_headers(self):
        self.close_context()
        app = create_app(self.settings, cluster=True)
        headers = {"Authorization": "Bearer "+ADMIN, VERSION_HEADER: VERSION}
        with TestClient(app, base_url="https://cloud.test", client=("127.0.0.1", 1234)) as client:
            path = "/internal/v1/exam/cloud/runs"
            self.assertEqual(client.post(path, json=binding()).status_code, 401)
            self.assertEqual(client.post(path, json=binding(), headers={"Authorization": "Bearer "+ADMIN}).status_code, 409)
            self.assertEqual(client.post(path, json=binding(), headers={**headers, "X-Forwarded-For": "127.0.0.1"}).status_code, 403)
            reply = client.post(path, json=binding(), headers=headers)
            self.assertEqual(reply.status_code, 200, reply.text)
            self.assertFalse(reply.json()["productionAccepted"])
            reply = client.post("/internal/v1/exam/cloud/frame", json=frame(), headers=headers)
            self.assertEqual(reply.status_code, 200, reply.text)
            duplicate = b'{"runId":"exam-run","runId":"other"}'
            self.assertEqual(client.post(path, content=duplicate, headers={**headers, "Content-Type": "application/json"}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
