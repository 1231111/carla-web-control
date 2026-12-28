"""Durable six-object cloud contract with exact four-vehicle constraint ACKs.

This service schedules constraints only. It cannot tick CARLA, write controls,
or independently attest a caller's claimed native readback. ACK provenance is
explicit and retained; production acceptance always remains false.
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
import math
import re
import threading
import time

from cluster_runtime.exam_contracts import (CLOUD_POLICY_VERSIONS, canonical_hash, contract_for, identifier,
    keys, number, output_header, validate_input_frame, validate_output, vector)
from cluster_runtime.input_catalog import validate_selected_inputs

from .journal import Journal
from .policy import cooperative_commands, validate_state, shared_reservation_commands, SHARED_RESERVATION_POLICY
from .protocol import POLICY, VUTS, check


RUN_VERSION = "aw-hil.cloud-exam-run/1"
ACK_VERSION = "aw-hil.cloud-command-acks/1"
EXCHANGE_VERSION = "aw-hil.cloud-exam-exchange/1"


class ExamJournal(Journal):
    def __init__(self, settings):
        super().__init__(settings)
        self.directory = settings.data_dir / "exam"
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = self.directory / "cloud-v1.jsonl"
        self.context = {**self.context, "contractVersion": RUN_VERSION}


def constraints(value, vehicles):
    keys(value, {"maxSpeedMps", "allowedLanes", "priorityOrder", "conflictZones"}, field="frozen cloud constraints")
    number(value["maxSpeedMps"], 0, 60, "maxSpeedMps")
    lanes, priorities, zones = value["allowedLanes"], value["priorityOrder"], value["conflictZones"]
    check(type(lanes) is list and len(lanes) <= 128 and len(set(lanes)) == len(lanes), "invalid_allowed_lanes")
    for lane in lanes:
        identifier(lane)
    check(type(priorities) is list and len(priorities) == 4 and set(priorities) == set(vehicles), "invalid_priority_order")
    check(type(zones) is list and len(zones) <= 64, "invalid_conflict_zones")
    seen = set()
    for zone in zones:
        keys(zone, {"id", "polygon"}, field="conflict zone")
        identifier(zone["id"])
        check(zone["id"] not in seen, "duplicate_conflict_zone")
        seen.add(zone["id"])
        polygon = zone["polygon"]
        check(type(polygon) is list and 3 <= len(polygon) <= 64, "invalid_conflict_polygon")
        for point in polygon:
            vector(point)
        area = sum(a["x"]*b["y"]-b["x"]*a["y"] for a, b in zip(polygon, polygon[1:]+polygon[:1]))
        check(abs(area) > 1e-6, "degenerate_conflict_polygon")
    return deepcopy(value)


def validate_run(value):
    keys(value, {"contractVersion", "runId", "vehicleIds", "implementationVersion", "configurationHash",
        "selectedInputs", "deadlineMs", "runner", "constraints"}, {"policyVersion"}, field="cloud exam run")
    check(value["contractVersion"] == RUN_VERSION, "cloud_run_version")
    identifier(value["runId"])
    check(type(value["implementationVersion"]) is str and 1 <= len(value["implementationVersion"]) <= 160
        and not any(c in value["implementationVersion"] for c in "\r\n\x00"), "invalid_implementation_version")
    vehicles = value["vehicleIds"]
    check(type(vehicles) is list and len(vehicles) == 4 and len(set(vehicles)) == 4, "exactly_four_frozen_vehicles")
    for vehicle in vehicles:
        identifier(vehicle)
    check(type(value["configurationHash"]) is str and re.fullmatch("[a-f0-9]{64}", value["configurationHash"]), "invalid_configuration_hash")
    number(value["deadlineMs"], .1, 30000, "deadlineMs")
    check(value["runner"] in {"cooperative", "external"}, "invalid_cloud_runner")
    if "policyVersion" in value:
        check(value["policyVersion"] in CLOUD_POLICY_VERSIONS, "invalid_cloud_policy_version")
    constraints(value["constraints"], vehicles)
    policy = policy_version(value)
    if value["runner"] == "cooperative":
        check(policy in CLOUD_POLICY_VERSIONS, "cooperative_implementation_version")
    if policy == SHARED_RESERVATION_POLICY:
        check(len(value["constraints"]["conflictZones"]) == 1, "one_shared_conflict_zone_required")
    validate_selected_inputs("cloud_control", value["selectedInputs"])
    return deepcopy(value)


def policy_version(binding):
    # Retain the original cooperative/1 service binding only. External policy
    # semantics are never inferred from an implementation name or version.
    return binding.get("policyVersion", POLICY if binding["runner"] == "cooperative" and binding["implementationVersion"] == POLICY else None)


class ExamCloudControl:
    def __init__(self, settings, clock=lambda: time.time_ns() // 1_000_000):
        self.settings, self.clock = settings, clock
        self.lock, self.runs = threading.RLock(), {}
        self.ready = False
        self.journal = ExamJournal(settings)

    @contextmanager
    def running(self):
        self.runs = {}
        self.journal = ExamJournal(self.settings)
        with self.journal.open(self._apply):
            self.ready = True
            try:
                self.expire()
                yield self
            finally:
                self.ready = False

    def _apply(self, event, audit_hash):
        run_id = event["runId"]
        if event["event"] == "bind":
            self.runs[run_id] = {"binding": event["binding"], "frameId": None, "simTimeSec": None,
                "state": "ready", "safetyStopRequired": False, "deadlineAtMs": None,
                "lastRequest": None, "lastReply": None, "acks": {}, "sequences": {}, "trusted": {},
                "auditHash": audit_hash, "step": 0, "lastSeenMs": event["wallMs"], "events": [], "reservation": None}
            return
        state = self.runs[run_id]
        name = event["event"]
        if name == "frame":
            state.update(frameId=event["input"]["frameId"], simTimeSec=event["input"]["simTimeSec"],
                state="awaiting-constraint-ack", deadlineAtMs=event["deadlineAtMs"],
                lastRequest=event["input"], lastReply=event["output"], acks={}, lastSeenMs=event["wallMs"])
            state["step"] += 1
            state["sequences"] = {v["vehicleId"]: v["sequence"] for v in event["input"]["inputs"]["cloud_bsm"]["data"]["vehicles"]}
            if not event["alerts"]:
                state["trusted"] = event["normalizedBsm"]
            state["safetyStopRequired"] = bool(event["alerts"])
            if "reservation" in event:
                state["reservation"] = event["reservation"]
        elif name == "ack":
            stage = event["ack"]["stage"]
            state["acks"][stage] = event["ack"]
            if not all(a["accepted"] for a in event["ack"]["acks"]):
                state.update(state="degraded", deadlineAtMs=None, safetyStopRequired=True)
            elif stage == "constraint-applied":
                state.update(state="awaiting-native-ack", deadlineAtMs=event["deadlineAtMs"])
            else:
                state.update(state="ready", deadlineAtMs=None, safetyStopRequired=False)
        elif name == "timeout":
            state.update(state="degraded", deadlineAtMs=None, safetyStopRequired=True)
        elif name == "close":
            state.update(state="closed", deadlineAtMs=None)
        elif name == "abort":
            state.update(state="aborted", deadlineAtMs=None, safetyStopRequired=True)
        elif name == "rejected":
            if event.get("operation") in {"frame", "external", "ack"}:
                state["safetyStopRequired"] = True
        else:
            raise ValueError("unknown cloud exam audit event")
        state["auditHash"] = audit_hash
        state["events"].append({k: deepcopy(v) for k, v in event.items() if k not in {"input", "output", "normalizedBsm"}})

    def _commit(self, event):
        try:
            self._apply(event, self.journal.append(event))
        except Exception:
            self.journal.failed = True
            raise

    def _open(self):
        check(self.ready and not self.journal.failed, "cloud_exam_audit_unavailable", 503)

    def execute(self, operation, value):
        """HTTP port: invalid bound-Run requests get a durable rejection trace."""
        from fastapi import HTTPException
        try:
            callback = {"bind": self.bind, "frame": self.frame, "external": self.external,
                        "ack": self.acknowledge, "query": self.query, "close": self.close, "abort": self.abort}[operation]
            return callback(value)
        except (ValueError, TypeError, KeyError, HTTPException) as error:
            run_id = value if type(value) is str else value.get("runId") if type(value) is dict else None
            if operation == "external" and type(value) is dict and type(value.get("input")) is dict:
                run_id = value["input"].get("runId")
            with self.lock:
                if type(run_id) is str and run_id in self.runs and self.ready and not self.journal.failed:
                    self._commit({"runId": run_id, "event": "rejected", "operation": operation,
                        "wallMs": self.clock(), "reason": str(getattr(error, "detail", error))[:1024]})
            raise

    def expire(self):
        with self.lock:
            self._open()
            now = self.clock()
            for run_id, state in self.runs.items():
                if state["deadlineAtMs"] is not None and (now >= state["deadlineAtMs"] or now < state["lastSeenMs"]):
                    self._commit({"runId": run_id, "event": "timeout", "frameId": state["frameId"],
                        "stage": state["state"], "wallMs": now, "reason": "missing-or-expired-four-vehicle-ack"})
            return now

    def bind(self, value):
        binding = validate_run(value)
        with self.lock:
            self._open()
            run_id = binding["runId"]
            old = self.runs.get(run_id)
            if old:
                check(old["binding"] == binding, "immutable_cloud_run_conflict", 409)
            else:
                self._commit({"runId": run_id, "event": "bind", "wallMs": self.clock(), "binding": binding})
            return self.query(run_id)

    def query(self, run_id):
        identifier(run_id)
        with self.lock:
            self.expire()
            check(run_id in self.runs, "unknown_cloud_exam_run", 404)
            state = self.runs[run_id]
            return {"contractVersion": RUN_VERSION, "runId": run_id, "state": state["state"],
                "frameId": state["frameId"], "simTimeSec": state["simTimeSec"], "binding": deepcopy(state["binding"]),
                "commands": deepcopy((state["lastReply"] or {}).get("commands", [])), "acks": deepcopy(state["acks"]),
                "safetyStopRequired": state["safetyStopRequired"], "auditHash": state["auditHash"],
                **({"coordination": {"contractVersion": SHARED_RESERVATION_POLICY,
                    "reservation": deepcopy(state["reservation"]),
                    "events": deepcopy(next((event.get("reservationEvents", []) for event in reversed(state["events"])
                                               if event["event"] == "frame"), []))}}
                   if state["reservation"] is not None else {}),
                "mode": self.settings.mode, "evidenceLevel": "service-validated-runtime-reported-acks", "productionAccepted": False}

    def _state_for(self, request):
        identifier(request.get("runId"))
        state = self.runs.get(request["runId"])
        check(state is not None, "unknown_cloud_exam_run", 404)
        check(state["state"] not in {"closed", "aborted"}, "cloud_exam_closed", 409)
        binding = state["binding"]
        validate_input_frame(request, "cloud_control", binding["selectedInputs"])
        check(request["vehicleId"] in binding["vehicleIds"] and request["deadlineMs"] == binding["deadlineMs"], "frozen_cloud_header_mismatch", 409)
        bsm = request["inputs"].get("cloud_bsm", {})
        check(bsm.get("health") == "healthy", "cloud_bsm_unavailable", 409)
        data = bsm["data"]
        check({v["vehicleId"] for v in data["vehicles"]} == set(binding["vehicleIds"]), "cloud_vehicle_set_mismatch", 409)
        check(data["constraints"] == binding["constraints"] and data["conflictZones"] == binding["constraints"]["conflictZones"], "cloud_constraints_changed", 409)
        if "constraints" in request["inputs"]:
            check(request["inputs"]["constraints"]["health"] == "healthy" and request["inputs"]["constraints"]["data"] == binding["constraints"], "cloud_constraints_changed", 409)
        return state

    def _normalized(self, state, request):
        # V1..V4 are stable internal policy slots, mapped from frozen priority;
        # external vehicle identifiers and BSM sequences remain unchanged.
        priority = state["binding"]["constraints"]["priorityOrder"]
        slots = dict(zip(priority, VUTS))
        step, frame, stamp = state["step"]+1, request["frameId"], request["simTimeSec"]
        batch, alerts = {}, []
        for vehicle in request["inputs"]["cloud_bsm"]["data"]["vehicles"]:
            old_sequence = state["sequences"].get(vehicle["vehicleId"])
            if old_sequence is not None and vehicle["sequence"] != old_sequence+1:
                alerts.append(vehicle["vehicleId"]+".nonconsecutive_bsm_sequence")
            batch[slots[vehicle["vehicleId"]]] = {"vutId": slots[vehicle["vehicleId"]], "seq": step,
                "frame": frame, "timestampMs": round(stamp*1000), "x": vehicle["position"]["x"],
                "y": vehicle["position"]["y"], "speedMps": vehicle["speedMps"], "yawDeg": math.degrees(vehicle["headingRad"])}
        state_alerts, _ = validate_state(batch, state["trusted"], step, frame, round(stamp*1000))
        alerts.extend(state_alerts)
        if state["safetyStopRequired"]:
            alerts.append("previous_ack_or_bsm_failure_requires_stop")
        return batch, alerts

    def frame(self, request, external_output=None):
        with self.lock:
            now = self.expire()
            state = self._state_for(request)
            binding = state["binding"]
            check((external_output is None) == (binding["runner"] == "cooperative"), "frozen_cloud_runner_mismatch", 409)
            if request["frameId"] == state["frameId"]:
                check(request == state["lastRequest"], "cloud_frame_conflict", 409)
                if external_output is not None:
                    check(external_output == state["lastReply"], "cloud_output_conflict", 409)
                check(state["state"] in {"awaiting-constraint-ack", "awaiting-native-ack"}, "cloud_frame_already_closed", 409)
                return deepcopy(state["lastReply"])
            check(state["state"] in {"ready", "degraded"}, "four_vehicle_ack_required", 409)
            if state["frameId"] is not None:
                check(request["frameId"] == state["frameId"]+1
                    and math.isclose(request["simTimeSec"]-state["simTimeSec"], .05, abs_tol=1e-6, rel_tol=0), "cloud_nonconsecutive_native_frame", 409)
            normalized, alerts = self._normalized(state, request)
            reservation = reservation_events = None
            if external_output is None and policy_version(binding) == SHARED_RESERVATION_POLICY:
                commands, reservation, reservation_events = shared_reservation_commands(request, state["reservation"], alerts)
                reply = {**output_header(request, "cloud_control"), "commands": commands}
            elif external_output is None:
                original = cooperative_commands(request["runId"], request["frameId"], normalized, alerts)
                slot_ids = dict(zip(VUTS, binding["constraints"]["priorityOrder"]))
                commands = [{"vehicleId": slot_ids[c["vutId"]], "action": "proceed" if c["action"] == "follow" else c["action"],
                    "targetSpeedMps": min(c["targetSpeedMps"], binding["constraints"]["maxSpeedMps"]), "targetLane": None,
                    "priority": c["priority"], "validUntilFrame": request["frameId"]} for c in original]
                reply = {**output_header(request, "cloud_control"), "commands": commands}
            else:
                reply = deepcopy(external_output)
                if policy_version(binding) == SHARED_RESERVATION_POLICY:
                    expected, reservation, reservation_events = shared_reservation_commands(request, state["reservation"], alerts)
                    check(reply.get("commands") == expected, "shared_reservation_candidate_commands_differ", 409)
            validate_output(reply, request, "cloud_control")
            check(reply["status"] == "ok", "external_cloud_output_rejected", 409)
            if reservation is not None and reservation["unsafe"]:
                alerts.append("shared_polygon_occupancy_requires_group_stop")
            for command in reply["commands"]:
                check(command["targetSpeedMps"] <= binding["constraints"]["maxSpeedMps"]
                    and (command["targetLane"] is None or command["targetLane"] in binding["constraints"]["allowedLanes"]), "cloud_constraint_out_of_range", 409)
                if alerts:
                    check(command["action"] == "stop" and command["targetSpeedMps"] == 0., "degraded_cloud_requires_all_stop", 409)
                if command["action"] == "stop":
                    check(command["targetSpeedMps"] == 0., "stop_command_must_target_zero", 409)
            self._commit({"runId": request["runId"], "event": "frame", "wallMs": now,
                "input": deepcopy(request), "output": reply, "normalizedBsm": normalized, "alerts": alerts,
                "deadlineAtMs": now+self.settings.ack_timeout_ms, "policyVersion": policy_version(binding),
                **({"reservation": reservation, "reservationEvents": reservation_events} if reservation is not None else {})})
            return deepcopy(reply)

    def external(self, value):
        keys(value, {"contractVersion", "input", "output"}, field="cloud external exchange")
        check(value["contractVersion"] == EXCHANGE_VERSION, "external_cloud_exchange_version")
        return self.frame(value["input"], value["output"])

    def acknowledge(self, value):
        keys(value, {"contractVersion", "runId", "frameId", "simTimeSec", "stage", "acks"}, field="cloud ACK")
        check(value["contractVersion"] == ACK_VERSION, "cloud_ack_version")
        identifier(value["runId"])
        with self.lock:
            now = self.expire()
            state = self.runs.get(value["runId"])
            check(state is not None, "unknown_cloud_exam_run", 404)
            check(type(value["frameId"]) is int and value["frameId"] == state["frameId"]
                and type(value["simTimeSec"]) in (int, float) and value["simTimeSec"] == state["simTimeSec"], "cloud_ack_native_frame_mismatch", 409)
            stage = value["stage"]
            check(stage in {"constraint-applied", "native-readback"}, "invalid_cloud_ack_stage")
            old = state["acks"].get(stage)
            if old:
                check(old == value, "cloud_ack_conflict", 409)
                return self.query(value["runId"])
            check(state["state"] == ("awaiting-constraint-ack" if stage == "constraint-applied" else "awaiting-native-ack"), "cloud_ack_stage_order", 409)
            acks = value["acks"]
            check(type(acks) is list and len(acks) == 4, "four_cloud_acks_required")
            commands = {c["vehicleId"]: c for c in state["lastReply"]["commands"]}
            seen = set()
            for ack in acks:
                keys(ack, {"vehicleId", "commandHash", "accepted", "reason", "nativeFrameId", "source"}, field="vehicle cloud ACK")
                vehicle = ack["vehicleId"]
                check(vehicle in commands and vehicle not in seen, "cloud_ack_vehicle_mismatch", 409)
                seen.add(vehicle)
                check(type(ack["accepted"]) is bool and type(ack["reason"]) is str and len(ack["reason"]) <= 1024
                    and (ack["accepted"] or ack["reason"]), "cloud_ack_status_reason")
                check(ack["commandHash"] == canonical_hash(commands[vehicle]), "cloud_ack_command_hash", 409)
                expected_source = "vehicle-constraint-router" if stage == "constraint-applied" else "carla-control-readback"
                check(ack["source"] == expected_source, "cloud_ack_source_stage", 409)
                check(ack["nativeFrameId"] is None if stage == "constraint-applied" else type(ack["nativeFrameId"]) is int
                    and ack["nativeFrameId"] == value["frameId"]+1, "cloud_ack_apply_frame", 409)
            self._commit({"runId": value["runId"], "event": "ack", "wallMs": now, "ack": deepcopy(value),
                "deadlineAtMs": now+self.settings.ack_timeout_ms, "evidenceLevel": "runtime-reported"})
            return self.query(value["runId"])

    def close(self, run_id):
        with self.lock:
            state = self.query(run_id)
            check(state["state"] in {"ready", "degraded", "closed"}, "cloud_pending_ack_must_expire_or_complete", 409)
            if state["state"] != "closed":
                self._commit({"runId": run_id, "event": "close", "wallMs": self.clock()})
            return self.query(run_id)

    def abort(self, value):
        """Record failed release without inventing vehicle ACKs or native stop."""
        keys(value, {"runId", "reason"}, field="cloud run abort")
        identifier(value["runId"])
        check(type(value["reason"]) is str and 1 <= len(value["reason"]) <= 1024, "cloud_abort_reason")
        with self.lock:
            state = self.query(value["runId"])
            check(state["state"] != "closed", "cloud_run_already_closed", 409)
            if state["state"] != "aborted":
                self._commit({"runId": value["runId"], "event": "abort", "wallMs": self.clock(),
                    "frameId": state["frameId"], "pendingStage": state["state"], "reason": value["reason"],
                    "nativeStopClaimed": False})
            return self.query(value["runId"])
