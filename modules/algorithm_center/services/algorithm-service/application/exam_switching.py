"""Shadow-only controller comparison and an explicit same-frame switch handoff.

This module owns worker leases, never a CARLA connection or control writer.
The caller must validate and archive the handoff before applying its output.
"""
from __future__ import annotations

from copy import deepcopy
import threading
import time
import uuid

from cluster_runtime.exam_contracts import ContractError, canonical_hash, identifier, keys, number, validate_header

SHADOW_VERSION = "aw-hil.exam-shadow/1"
SWITCH_VERSION = "aw-hil.exam-controller-switch/1"
_TERMINAL = {"committed", "cancelled", "failed"}


class ShadowSwitching:
    def _switch_lease(self, identity):
        lease = self.leases.get(identity)
        if lease is None: raise KeyError("lease_not_found")
        if lease["released"]: raise ContractError("lease_released", "switch requires a live checked binding")
        return lease

    def _shadow(self, active_id, shadow_id):
        shadow = self.shadows.get(shadow_id)
        if shadow is None or shadow["activeLeaseId"] != active_id: raise KeyError("shadow_not_found")
        return shadow

    @staticmethod
    def _switch_identity(worker, record):
        config = worker["configuration"]
        return {"algorithmId": worker["algorithmId"], "implementationVersion": config["implementationVersion"],
                "configurationHash": record["configurationHash"], "type": config["type"],
                "contractVersion": config["contractVersion"], "outputMode": config["outputMode"],
                "selectedInputs": deepcopy(config["selectedInputs"]), "deadlineMs": config["timeoutMs"]}

    def begin_shadow(self, active_id, payload):
        keys(payload, {"algorithmId", "configurationHash", "vehicleId", "stableFrames", "maxControlDelta"}, field="shadow preparation")
        identifier(payload["algorithmId"]); identifier(payload["vehicleId"])
        if type(payload["stableFrames"]) is not int or not 2 <= payload["stableFrames"] <= 1000:
            raise ContractError("invalid_stability_policy", "stableFrames must be 2..1000")
        keys(payload["maxControlDelta"], {"throttle", "brake", "steer"}, field="stability bounds")
        for field, limit in (("throttle", 1.), ("brake", 1.), ("steer", 2.)):
            number(payload["maxControlDelta"][field], 0., limit, field)
        with self.lock:
            if len(self.shadows) >= 1000: raise ContractError("shadow_registry_full", "bounded switch history exhausted")
            active = self._switch_lease(active_id)
            if any(s["activeLeaseId"] == active_id and s["state"] not in _TERMINAL for s in self.shadows.values()):
                raise ContractError("shadow_busy", "cancel or finish the existing shadow first")
            if len(active["workers"]) != 1 or active["frozen"]["composition"] is not None:
                raise ContractError("switch_single_stage_only", "runtime must switch one direct controller lease")
            worker = active["workers"][0]; config = worker["configuration"]
            candidate = self._record(payload["algorithmId"]); candidate_config = candidate["configuration"]
            if config["type"] not in {"control", "end_to_end"} or config["outputMode"] != "control":
                raise ContractError("switch_control_only", "only a direct control output supports this handoff")
            if candidate["id"] == worker["algorithmId"] or candidate["configurationHash"] != payload["configurationHash"]:
                raise ContractError("switch_configuration_mismatch", "freeze a distinct exact candidate version")
            if any(config[key] != candidate_config[key] for key in ("type", "contractVersion", "outputMode", "selectedInputs")):
                raise ContractError("switch_inputs_mismatch", "candidate must use the identical frozen type and input selection")
            if candidate_config["timeoutMs"] != config["timeoutMs"]:
                raise ContractError("switch_deadline_mismatch", "candidate must keep the frozen frame deadline")
            if "hil" in {config["transport"]["kind"], candidate_config["transport"]["kind"]}:
                raise ContractError("physical_shadow_unsupported", "physical controllers require qualified isolated shadow channels")
            identity=str(uuid.uuid4())
            shadow={"id":identity,"activeLeaseId":active_id,"candidateLeaseId":None,"state":"initializing","lock":threading.Lock()}
            self.shadows[identity]=shadow
        leased=None
        try:
            leased = self.lease({"algorithmId": candidate["id"], "runId": active["runId"]})
            with self.lock:
                if active["released"] or shadow["state"]!="initializing":
                    raise ContractError("lease_released","active lease changed during candidate warmup")
                shadow["candidateLeaseId"]=leased["leaseId"]
            replacement = self.leases[leased["leaseId"]]
            frozen = {"contractVersion": SHADOW_VERSION, "runId": active["runId"], "vehicleId": payload["vehicleId"],
                      "activeLeaseId": active_id, "candidateLeaseId": leased["leaseId"],
                      "active": self._switch_identity(worker, self._record(worker["algorithmId"])),
                      "candidate": self._switch_identity(replacement["workers"][0], candidate),
                      "policy": {"stableFrames": payload["stableFrames"], "maxControlDelta": deepcopy(payload["maxControlDelta"])}}
            with self.lock:
                if active["released"] or shadow["state"]!="initializing":raise ContractError("lease_released","active lease changed during candidate warmup")
                shadow.update(frozen=frozen,hash=canonical_hash(frozen),state="warming",stableCount=0,last=None,token=None,prepared=None)
            return {"contractVersion": SHADOW_VERSION, "shadowId": identity, "state": "warming", "shadowOnly": True,
                    "candidateLeaseId": leased["leaseId"], "frozen": deepcopy(frozen), "frozenSha256": shadow["hash"]}
        except Exception:
            with self.lock:shadow["state"]="failed"
            if leased is not None:self.release(leased["leaseId"])
            raise

    def shadow_frame(self, active_id, shadow_id, payload):
        keys(payload, {"frame", "activeOutput"}, field="shadow frame")
        frame = payload["frame"]; validate_header(frame)
        with self.lock:
            shadow = self._shadow(active_id, shadow_id)
            if shadow["state"] in _TERMINAL: raise ContractError("shadow_closed", "prepare a new shadow")
            active = self._switch_lease(active_id)
            self._switch_lease(shadow["candidateLeaseId"])
        if not shadow["lock"].acquire(blocking=False): raise ContractError("shadow_busy", "no shadow frame queue")
        acquired = False
        try:
            acquired = active["lock"].acquire(blocking=False)
            if not acquired: raise ContractError("slot_busy", "active frame must be complete before comparison")
            if frame["runId"] != shadow["frozen"]["runId"] or frame["vehicleId"] != shadow["frozen"]["vehicleId"]:
                raise ContractError("frame_mismatch", "shadow run/vehicle differs from the frozen handoff")
            latest = active["latestFrames"].get(frame["vehicleId"])
            if (latest is None or latest["frameId"] != frame["frameId"] or latest["inputHash"] != canonical_hash(frame)
                    or latest["outputHash"] != canonical_hash(payload["activeOutput"])):
                raise ContractError("shadow_active_mismatch", "compare only the actual completed active input/output")
            last = shadow["last"]
            if last and frame["frameId"] <= last["frameId"]: raise ContractError("stale_frame", "shadow comparison cannot replay a frame")
            result = self.execute(shadow["candidateLeaseId"], frame, _deadline=latest["deadline"])
            if result["status"] != "ok":
                shadow.update(state="failed", token=None, prepared=None, stableCount=0)
                return {"contractVersion": SHADOW_VERSION, "shadowId": shadow_id, "shadowOnly": True,
                        "status": "rejected", "reason": result.get("reason"), "activeUnaffected": not active["released"],
                        "frameId": frame["frameId"], "receipts": result.get("receipts", []), "frozenSha256": shadow["hash"]}
            output = result["output"]; control = output["control"]; reference = payload["activeOutput"]["control"]
            policy = shadow["frozen"]["policy"]
            close_to_active = all(abs(control[key] - reference[key]) <= bound for key, bound in policy["maxControlDelta"].items())
            consecutive = last is not None and frame["frameId"] == last["frameId"] + 1 and frame["simTimeSec"] > last["simTimeSec"]
            smooth = consecutive and all(abs(control[key] - last["control"][key]) <= bound for key, bound in policy["maxControlDelta"].items())
            count = shadow["stableCount"] + 1 if close_to_active and smooth else 1 if close_to_active else 0
            token = shadow["token"]
            shadow.update(last={"frameId": frame["frameId"], "control": deepcopy(control), "simTimeSec": frame["simTimeSec"]},
                          stableCount=count, state="warming", prepared=None)
            receipt = {"contractVersion": SHADOW_VERSION, "shadowId": shadow_id, "runId": frame["runId"],
                       "vehicleId": frame["vehicleId"], "frameId": frame["frameId"], "simTimeSec": frame["simTimeSec"],
                       "shadowOnly": True, "status": "warming", "stableFramesObserved": count,
                       "requiredStableFrames": policy["stableFrames"], "withinBounds": close_to_active,
                       "inputHash": canonical_hash(frame), "activeOutputHash": latest["outputHash"],
                       "outputHash": canonical_hash(output), "shadowOutput": deepcopy(output),
                       "receipts": result["receipts"], "frozenSha256": shadow["hash"]}
            if count >= policy["stableFrames"] and not active["released"]:
                if token and token["atFrameId"] == frame["frameId"]:
                    shadow.update(state="prepared", prepared=deepcopy(receipt))
                    receipt["status"] = "prepared"
                else:
                    token = {"switchToken": str(uuid.uuid4()), "atFrameId": frame["frameId"] + 1}
                    shadow["token"] = token; shadow["state"] = "stable"
                    receipt["status"] = "stable"
                receipt.update(token)
            else:
                shadow["token"] = None
            return receipt
        finally:
            if acquired: active["lock"].release()
            shadow["lock"].release()

    def commit_shadow(self, active_id, shadow_id, payload):
        keys(payload, {"switchToken", "atFrameId", "vehicleId", "inputHash", "outputHash"}, field="same-frame switch")
        with self.lock:
            shadow = self._shadow(active_id, shadow_id)
            if shadow["state"] == "committed": raise ContractError("switch_token_consumed", "a control handoff cannot replay")
            if shadow["state"] != "prepared": raise ContractError("shadow_not_prepared", "stable shadow and exact next frame required")
            active = self._switch_lease(active_id); candidate = self._switch_lease(shadow["candidateLeaseId"])
        acquired = []
        if not shadow["lock"].acquire(blocking=False): raise ContractError("shadow_busy", "comparison in progress")
        try:
            for lease in (active, candidate):
                if not lease["lock"].acquire(blocking=False): raise ContractError("slot_busy", "commit only between completed frames")
                acquired.append(lease)
            prepared, token = shadow["prepared"], shadow["token"]
            if (not token or payload["switchToken"] != token["switchToken"] or payload["atFrameId"] != token["atFrameId"]
                    or any(payload[key] != prepared[key] for key in ("vehicleId", "inputHash", "outputHash"))):
                raise ContractError("switch_frame_mismatch", "switch token/input/output must match the prepared native frame")
            for lease in (active, candidate):
                latest = lease["latestFrames"].get(payload["vehicleId"])
                if (lease["released"] or latest is None or latest["frameId"] != payload["atFrameId"]
                        or latest["inputHash"] != payload["inputHash"] or time.monotonic() > latest["deadline"]):
                    raise ContractError("switch_frame_expired", "native frame changed or its shared control deadline expired")
            latest = candidate["latestFrames"][payload["vehicleId"]]
            if latest["outputHash"] != payload["outputHash"]: raise ContractError("switch_frame_mismatch", "candidate output changed")
            event = {"contractVersion": SWITCH_VERSION, "event": "controller-switch", "runId": shadow["frozen"]["runId"],
                     "vehicleId": payload["vehicleId"], "frameId": payload["atFrameId"], "simTimeSec": prepared["simTimeSec"],
                     "shadowId": shadow_id, "frozenShadow": deepcopy(shadow["frozen"]), "frozenShadowSha256": shadow["hash"],
                     "stableFramesObserved": shadow["stableCount"], "inputHash": payload["inputHash"],
                     "activeOutputHash": prepared["activeOutputHash"], "outputHash": payload["outputHash"], "productionAccepted": False}
            shadow.update(state="committed", token=None, prepared=None)
            self.release(active_id)
            return {"contractVersion": SWITCH_VERSION, "leaseId": candidate["id"], "algorithm": deepcopy(shadow["frozen"]["candidate"]),
                    "output": deepcopy(latest["output"]), "event": event, "releasedLeaseId": active_id, "productionAccepted": False}
        finally:
            for lease in reversed(acquired): lease["lock"].release()
            shadow["lock"].release()

    def cancel_shadow(self, active_id, shadow_id):
        with self.lock:
            shadow = self._shadow(active_id, shadow_id)
            if shadow["state"] == "committed": raise ContractError("switch_token_consumed", "committed candidate is now the live controller")
            shadow.update(state="cancelled", token=None, prepared=None)
        if shadow["candidateLeaseId"] is not None:self.release(shadow["candidateLeaseId"])
        return {"shadowId": shadow_id, "state": "cancelled", "activeUnaffected": True}

    def _release_shadow_children(self, lease_id):
        with self.lock:
            pending = [s for s in self.shadows.values() if s["state"] not in _TERMINAL
                       and lease_id in {s["activeLeaseId"], s["candidateLeaseId"]}]
            children = []
            for shadow in pending:
                shadow.update(state="cancelled", token=None, prepared=None)
                if shadow["activeLeaseId"] == lease_id and shadow["candidateLeaseId"] is not None: children.append(shadow["candidateLeaseId"])
        for child in children: self.release(child)
