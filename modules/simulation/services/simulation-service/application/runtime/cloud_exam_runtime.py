"""One cloud constraint exchange and two honest four-VUT ACK stages per frame.

This router never calls apply_control, mutates an actor, or advances the world.
The sole ExamRuntime dispatches vehicle-controller outputs and independently
confirms native F+1 readback before this router sends its second ACK stage.
"""
from copy import deepcopy
import math
import time

from cluster_runtime.exam_contracts import EXAM_VERSION, CLOUD_POLICY_VERSIONS, canonical_hash, contract_for, validate_output, identifier, vector
from cluster_runtime.input_catalog import select_frame_inputs, validate_selected_inputs
from .exam_frames import FrameUnavailable
from .official_scene_contract import validate_four_vehicle_routes


class CloudExamRouter:
    @staticmethod
    def validate_binding(plan):
        binding = plan["cloudBinding"]
        fields = {"contractVersion", "runId", "vehicleIds", "implementationVersion", "configurationHash",
                  "selectedInputs", "deadlineMs", "runner", "constraints"}
        if type(binding) is not dict or not fields <= binding.keys() or set(binding)-fields-{"policyVersion"} or binding["contractVersion"] != "aw-hil.cloud-exam-run/1":
            raise ValueError("complete immutable cloud-exam-run/1 binding required")
        obj, controller = plan["objects"]
        if (binding["runId"] != plan["runId"] or binding["vehicleIds"] != plan["testedVehicleIds"]
                or binding["implementationVersion"] != obj["version"] or binding["configurationHash"] != obj["configurationHash"]
                or binding["selectedInputs"] != obj["selectedInputs"] or binding["deadlineMs"] != obj["deadlineMs"]
                or binding["runner"] not in {"cooperative", "external"}):
            raise ValueError("cloud binding differs from frozen object or four native VUT identities")
        if binding.get("policyVersion") != obj.get("policyVersion") or ("policyVersion" in binding and binding["policyVersion"] not in CLOUD_POLICY_VERSIONS):
            raise ValueError("cloud policy differs from explicitly frozen object policyVersion")
        validate_selected_inputs("cloud_control", binding["selectedInputs"])
        selected = {row["inputId"] for row in controller["selectedInputs"] if row["required"]}
        if not {"ego_state", "target_speed", "constraints"} <= selected:
            raise ValueError("four-VUT controller must receive native ego state, cloud target speed and command constraints")
        routes = plan["scenario"].get("vehicleRoutes")
        if routes is not None:
            validate_four_vehicle_routes(routes, binding["vehicleIds"])
            if "route_waypoints" not in selected:
                raise ValueError("per-VUT navigation requires the frozen controller to select route_waypoints")
        constraints = binding["constraints"]
        if (type(constraints) is not dict or set(constraints) != {"maxSpeedMps", "allowedLanes", "priorityOrder", "conflictZones"}
                or type(constraints["priorityOrder"]) is not list or len(constraints["priorityOrder"]) != 4
                or constraints["priorityOrder"] != list(dict.fromkeys(constraints["priorityOrder"]))
                or set(constraints["priorityOrder"]) != set(plan["testedVehicleIds"])
                or type(constraints["maxSpeedMps"]) not in (int, float) or not math.isfinite(constraints["maxSpeedMps"])
                or not 0 <= constraints["maxSpeedMps"] <= 60):
            raise ValueError("explicit frozen cloud speed, lanes, priority and conflict zones required")
        lanes, zones = constraints["allowedLanes"], constraints["conflictZones"]
        if binding.get("policyVersion") == "aw-hil.shared-conflict-reservation/1" and len(zones) != 1:
            raise ValueError("shared reservation requires one frozen shared conflict polygon")
        if (type(lanes) is not list or len(lanes) > 128 or any(type(lane) is not str for lane in lanes)
                or len(set(lanes)) != len(lanes) or type(zones) is not list or len(zones) > 64):
            raise ValueError("bounded unique cloud lanes and conflict zones required")
        for lane in lanes: identifier(lane)
        seen = set()
        for zone in zones:
            if type(zone) is not dict or set(zone) != {"id", "polygon"}:
                raise ValueError("complete frozen cloud conflict polygon required")
            identifier(zone["id"])
            if zone["id"] in seen or type(zone["polygon"]) is not list or not 3 <= len(zone["polygon"]) <= 64:
                raise ValueError("unique bounded cloud conflict polygon required")
            seen.add(zone["id"])
            for point in zone["polygon"]: vector(point)
            polygon = zone["polygon"]
            if abs(sum(a["x"] * b["y"] - b["x"] * a["y"] for a, b in zip(polygon, polygon[1:] + polygon[:1]))) <= 1e-6:
                raise ValueError("cloud conflict polygon is degenerate")
        if routes is not None:
            validate_four_vehicle_routes(routes, binding["vehicleIds"], zones)

    def __init__(self, plan, client, algorithms):
        self.validate_binding(plan)
        if client is None:
            raise ValueError("independent authenticated cloud service client unavailable")
        self.plan, self.client, self.algorithms = plan, client, algorithms
        self.binding, self.obj = plan["cloudBinding"], plan["objects"][0]
        self.lease = None
        self.bound = False
        self.exchange = None
        self.commands = {}
        self.routed = set()

    def open(self):
        receipt = self.client.bind(self.plan["runId"], self.binding)
        self.bound = True
        if receipt.get("binding") != self.binding or receipt.get("state") != "ready":
            raise FrameUnavailable("independent cloud binding not confirmed")
        if self.binding["runner"] == "external":
            lease = self.algorithms.lease(self.obj["id"], self.plan["runId"], self.binding["vehicleIds"][0])
            self.lease = lease["leaseId"]
            if lease.get("configurationHashes", {}).get(self.obj["id"]) != self.obj["configurationHash"]:
                raise FrameUnavailable("external cloud object changed since task freeze")
        return deepcopy(receipt)

    def begin(self, snapshot, actors, sequence):
        self.routed = set()
        stamp = {"frameId": snapshot.frame, "simTimeSec": snapshot.timestamp.elapsed_seconds,
                 "health": "healthy", "coordinate": "world", "unit": "m,m/s,rad"}
        vehicles = []
        for vehicle_id in self.binding["vehicleIds"]:
            native = snapshot.find(actors[vehicle_id].id)
            if native is None:
                raise FrameUnavailable("four-VUT BSM actor missing from exact native frame")
            pose, velocity = native.get_transform(), native.get_velocity()
            vehicles.append({"vehicleId": vehicle_id,
                "position": {"x": float(pose.location.x), "y": -float(pose.location.y), "z": float(pose.location.z)},
                "speedMps": math.sqrt(sum(float(getattr(velocity, axis)) ** 2 for axis in "xyz")),
                "headingRad": math.remainder(-math.radians(float(pose.rotation.yaw)), 2 * math.pi),
                "intent": "proceed", "sequence": sequence})
        request = {"contractVersion": contract_for("cloud_control"), "runId": self.plan["runId"],
            "vehicleId": self.binding["vehicleIds"][0], "frameId": snapshot.frame,
            "simTimeSec": snapshot.timestamp.elapsed_seconds, "deadlineMs": self.obj["deadlineMs"], "inputs": {
                "cloud_bsm": {**stamp, "data": {"vehicles": vehicles,
                    "conflictZones": deepcopy(self.binding["constraints"]["conflictZones"]),
                    "constraints": deepcopy(self.binding["constraints"])}},
                "constraints": {**stamp, "data": deepcopy(self.binding["constraints"])}}}
        request = select_frame_inputs(request, "cloud_control", self.obj["selectedInputs"])
        started = time.perf_counter()
        self.exchange = {"algorithmId": self.obj["id"], "implementationVersion": self.obj["version"],
            "configurationHash": self.obj["configurationHash"], "input": request, "output": None,
            "latencyMs": 0., "status": "rejected", "reason": "cloud-exchange-unconfirmed"}
        if "policyVersion" in self.obj: self.exchange["policyVersion"] = self.obj["policyVersion"]
        try:
            if self.binding["runner"] == "cooperative":
                output = self.client.frame(self.plan["runId"], request)
            else:
                candidate = self.algorithms.exchange(self.lease, request)
                if type(candidate) is dict and candidate.get("contractVersion") == EXAM_VERSION:
                    # A registry failure receipt is not a candidate output. In
                    # particular output=null must never mask its timeout/crash/
                    # explicit rejection reason with an invalid output schema.
                    self.exchange["algorithmReceipt"] = deepcopy(candidate)
                    if candidate.get("status") != "ok":
                        reason = candidate.get("reason", "algorithm_service_rejected")
                        detail = candidate.get("detail", "")
                        self.exchange.update(reason=str(reason), failureCode=str(reason),
                                             failureDetail=str(detail))
                        refused = next((row.get("candidate_output") for row in candidate.get("receipts", [])
                            if type(row) is dict and row.get("algorithmId") == self.obj["id"]
                            and row.get("status") == "rejected"), None)
                        if refused is not None:
                            self.exchange["output"] = validate_output(refused, request, "cloud_control")
                        raise FrameUnavailable("cloud candidate " + str(reason) + (": " + str(detail) if detail else ""))
                output = validate_output(candidate.get("output", candidate), request, "cloud_control")
                if output["status"] != "ok":
                    self.exchange.update(output=deepcopy(output), reason=output["reason"],
                                         failureCode="algorithm_rejected", failureDetail=output["reason"])
                    raise FrameUnavailable("cloud candidate algorithm_rejected: " + output["reason"])
                admitted = self.client.external(self.plan["runId"], request, output)
                if admitted != output:
                    raise FrameUnavailable("cloud service substituted external object output")
            output = validate_output(output, request, "cloud_control")
            service = self.client.query(self.plan["runId"])
            if (service.get("state") != "awaiting-constraint-ack" or service.get("safetyStopRequired") is not False
                    or service.get("commands") != output["commands"]):
                raise FrameUnavailable("independent cloud service did not retain the exact accepted command frame")
            elapsed = (time.perf_counter() - started) * 1000
            self.exchange.update(output=output, serviceReceipt=deepcopy(service), latencyMs=elapsed,
                                 status=output["status"], reason=output["reason"])
            if elapsed > self.obj["deadlineMs"] or output["status"] != "ok":
                raise FrameUnavailable("cloud object rejected or exceeded frozen frame deadline")
            self.commands = {row["vehicleId"]: row for row in output["commands"]}
            for command in self.commands.values():
                if command["action"] == "change-lane" or command["targetLane"] is not None:
                    raise FrameUnavailable("cloud lane maneuver unsupported: control/1 has no command-semantic ACK or native lane-completion contract")
                if (command["targetSpeedMps"] > self.binding["constraints"]["maxSpeedMps"]
                        or command["action"] == "stop" and command["targetSpeedMps"] != 0
                        or command["targetLane"] is not None and command["targetLane"] not in self.binding["constraints"]["allowedLanes"]):
                    raise FrameUnavailable("cloud command exceeds frozen vehicle constraints")
            return self.exchange
        finally:
            self.exchange["latencyMs"] = (time.perf_counter() - started) * 1000

    def route(self, inputs, vehicle_id, snapshot):
        if vehicle_id not in self.commands:
            raise FrameUnavailable("cloud command missing for tested vehicle")
        command = self.commands[vehicle_id]
        if snapshot.frame != self.exchange["input"]["frameId"] or command["validUntilFrame"] < snapshot.frame:
            raise FrameUnavailable("cloud command is not valid for current native input frame")
        stamp = {"frameId": snapshot.frame, "simTimeSec": snapshot.timestamp.elapsed_seconds, "health": "healthy"}
        inputs["target_speed"] = {**stamp, "coordinate": "vehicle", "unit": "m/s", "data": command["targetSpeedMps"]}
        inputs["constraints"] = {**stamp, "coordinate": "world", "unit": "m,m/s,rad", "data": {
            **deepcopy(self.binding["constraints"]), "cloudCommand": deepcopy(command),
            "cloudCommandHash": canonical_hash(command), "commandSourceFrameId": snapshot.frame}}
        routes = self.plan["scenario"].get("vehicleRoutes")
        if routes is not None:
            route = next(row["waypoints"] for row in routes["routes"] if row["vehicleId"] == vehicle_id)
            inputs["route_waypoints"] = {**stamp, "coordinate": "world", "unit": "m", "data": deepcopy(route)}
        self.routed.add(vehicle_id)

    def _ack(self, stage, native_frame=None):
        request = self.exchange["input"]
        value = {"contractVersion": "aw-hil.cloud-command-acks/1", "runId": self.plan["runId"],
            "frameId": request["frameId"], "simTimeSec": request["simTimeSec"], "stage": stage,
            "acks": [{"vehicleId": identity, "commandHash": canonical_hash(self.commands[identity]),
                "accepted": True, "reason": "", "nativeFrameId": native_frame,
                "source": "carla-control-readback" if stage == "native-readback" else "vehicle-constraint-router"}
                for identity in self.binding["vehicleIds"]]}
        result = self.client.acks(self.plan["runId"], value)
        expected = "ready" if stage == "native-readback" else "awaiting-native-ack"
        if (result.get("state") != expected or result.get("safetyStopRequired") is not False
                or result.get("runId") != self.plan["runId"] or result.get("binding") != self.binding
                or result.get("commands") != self.exchange["output"]["commands"]
                or result.get("acks", {}).get(stage) != value):
            raise FrameUnavailable("independent cloud ACK stage not confirmed")
        return {"request": value, "receipt": deepcopy(result)}

    def ack_constraints(self):
        if self.routed != set(self.binding["vehicleIds"]):
            raise FrameUnavailable("all four cloud constraints must be routed before ACK")
        self.exchange["constraintAck"] = self._ack("constraint-applied")

    def ack_native(self, native_frame):
        if "constraintAck" not in self.exchange or native_frame != self.exchange["input"]["frameId"] + 1:
            raise FrameUnavailable("native ACK requires the confirmed next frame after all constraints")
        self.exchange["nativeAck"] = self._ack("native-readback", native_frame)

    def close(self, *, abort=False, reason="runtime-ended-before-complete-cloud-ack"):
        errors = []
        if self.lease is not None:
            try:
                self.algorithms.release(self.lease)
            except Exception as exc:
                errors.append(str(exc))
        receipt = (self.client.abort(self.plan["runId"], reason) if abort else self.client.close(self.plan["runId"])) if self.bound else {"state": "not-bound"}
        expected = "aborted" if abort else "closed"
        if errors or self.bound and receipt.get("state") != expected:
            raise FrameUnavailable("cloud execution release not confirmed: " + "; ".join(errors))
        return receipt
