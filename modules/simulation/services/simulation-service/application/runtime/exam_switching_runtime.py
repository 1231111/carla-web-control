"""Runtime-side, world-write-free handoff coordinator for controller shadows.

The regular exam loop remains the only owner of CARLA actor writes.  This
adapter merely fences the algorithm service calls with the exact native frame
and maintains a local immutable switch ledger.  A caller must apply the
returned candidate output at the frame boundary and archive the event before
changing its active route.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import threading

from cluster_runtime.exam_contracts import canonical_hash, ContractError, validate_output


SWITCH_VERSION = "aw-hil.exam-controller-switch/1"

def event_digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf8")).hexdigest()


class ExamSwitchingRuntime:
    def __init__(self, algorithms, *, archive_event=None):
        self.algorithms = algorithms
        self.archive_event = archive_event
        self._lock = threading.RLock()
        self._ledgers = {}

    def prepare(self, active_lease_id, *, algorithm_id, configuration_hash, vehicle_id, stable_frames=3,
                max_control_delta=None):
        if self.archive_event is None: raise ContractError("switch_archive_required", "an immutable switch-event writer must be connected")
        payload = {"algorithmId": algorithm_id, "configurationHash": configuration_hash, "vehicleId": vehicle_id,
                   "stableFrames": stable_frames, "maxControlDelta": max_control_delta or {"throttle": .1, "brake": .1, "steer": .1}}
        receipt = self.algorithms.begin_shadow(active_lease_id, payload)
        if receipt.get("contractVersion") != "aw-hil.exam-shadow/1" or receipt.get("shadowOnly") is not True:
            raise ContractError("shadow_contract", "algorithm service did not return a shadow-only freeze")
        frozen=receipt.get("frozen",{}); candidate=frozen.get("candidate",{})
        if (receipt.get("frozenSha256")!=canonical_hash(frozen) or candidate.get("algorithmId")!=algorithm_id
                or candidate.get("configurationHash")!=configuration_hash or frozen.get("vehicleId")!=vehicle_id
                or frozen.get("activeLeaseId")!=active_lease_id):
            raise ContractError("shadow_configuration_mismatch", "service shadow differs from the exact frozen candidate")
        ledger = {"contractVersion": SWITCH_VERSION, "shadowId": receipt["shadowId"], "activeLeaseId": active_lease_id,
                  "candidateLeaseId": receipt["candidateLeaseId"], "vehicleId": vehicle_id,
                  "frozenSha256": receipt["frozenSha256"], "frozen": deepcopy(receipt["frozen"]), "state": "warming",
                  "lastFrameId": None, "switchToken": None, "events": []}
        with self._lock: self._ledgers[receipt["shadowId"]] = ledger
        return deepcopy(ledger)

    def compare_frame(self, ledger_id, frame, active_output):
        with self._lock:
            ledger = self._ledgers.get(ledger_id)
            if ledger is None: raise KeyError("switch_ledger_not_found")
            if ledger["state"] in {"committed", "cancelled", "failed"}: raise ContractError("switch_closed", "switch ledger is terminal")
            if frame.get("vehicleId") != ledger["vehicleId"]: raise ContractError("frame_mismatch", "switch vehicle differs")
            if ledger["lastFrameId"] is not None and frame["frameId"] <= ledger["lastFrameId"]:
                raise ContractError("stale_frame", "switch comparison frame must increase")
        receipt = self.algorithms.shadow_frame(ledger["activeLeaseId"], ledger_id, {"frame": deepcopy(frame), "activeOutput": deepcopy(active_output)})
        if (receipt.get("contractVersion")!="aw-hil.exam-shadow/1" or receipt.get("shadowOnly") is not True
                or receipt.get("shadowId")!=ledger_id or receipt.get("frameId")!=frame["frameId"]):
            raise ContractError("shadow_contract", "shadow receipt differs from the native frame")
        if receipt.get("status")!="rejected" and (receipt.get("inputHash")!=canonical_hash(frame)
                or receipt.get("activeOutputHash")!=canonical_hash(active_output)
                or receipt.get("outputHash")!=canonical_hash(receipt.get("shadowOutput"))):
            raise ContractError("shadow_contract", "shadow comparison hashes are invalid")
        with self._lock:
            ledger["lastFrameId"] = frame["frameId"]
            ledger["state"] = "stable" if receipt.get("status") == "stable" else "prepared" if receipt.get("status") == "prepared" else "failed" if receipt.get("status") == "rejected" else "warming"
            ledger["switchToken"] = {"switchToken":receipt["switchToken"],"atFrameId":receipt["atFrameId"]} if receipt.get("switchToken") else None
            ledger["events"].append({"contractVersion": "aw-hil.exam-shadow/1", "frameId": frame["frameId"],
                                     "inputHash": receipt.get("inputHash"), "activeOutputHash": receipt.get("activeOutputHash"),
                                     "outputHash": receipt.get("outputHash"), "status": receipt.get("status"),
                                     "stableFramesObserved": receipt.get("stableFramesObserved", 0)})
            if len(ledger["events"])>12000: raise ContractError("switch_history_full", "bounded native Run frame budget exhausted")
            if receipt.get("status") == "rejected": ledger["state"] = "failed"
        return deepcopy(receipt)

    def commit_at_frame(self, ledger_id, frame, active_output=None):
        with self._lock:
            ledger = self._ledgers.get(ledger_id)
            if ledger is None: raise KeyError("switch_ledger_not_found")
            if ledger["state"] != "prepared" or not ledger.get("switchToken"):
                raise ContractError("shadow_not_prepared", "comparison must prepare an exact next frame")
            if frame["frameId"] != ledger["switchToken"]["atFrameId"] or frame.get("vehicleId") != ledger["vehicleId"]:
                raise ContractError("switch_frame_mismatch", "commit is allowed only at the token frame")
            last = ledger["events"][-1]
            if canonical_hash(frame)!=last["inputHash"]: raise ContractError("switch_frame_mismatch", "native input changed after shadow comparison")
            if active_output is not None and canonical_hash(active_output) != last["activeOutputHash"]:
                raise ContractError("switch_active_output_mismatch", "active output changed after comparison")
            payload = {"switchToken": ledger["switchToken"]["switchToken"], "atFrameId": frame["frameId"],
                       "vehicleId": frame["vehicleId"], "inputHash": last["inputHash"], "outputHash": last["outputHash"]}
        # The immutable transition is accepted before the algorithm service
        # releases the old lease. A missing effect frame remains pending,
        # never an asserted successful native write.
        prepared=ledger["events"][-1]
        expected_event={"contractVersion":SWITCH_VERSION,"event":"controller-switch","runId":frame["runId"],
            "vehicleId":frame["vehicleId"],"frameId":frame["frameId"],"simTimeSec":frame["simTimeSec"],"shadowId":ledger_id,
            "frozenShadow":deepcopy(ledger["frozen"]),"frozenShadowSha256":ledger["frozenSha256"],
            "stableFramesObserved":prepared["stableFramesObserved"],"inputHash":payload["inputHash"],
            "activeOutputHash":prepared["activeOutputHash"],"outputHash":payload["outputHash"],"productionAccepted":False}
        accepted=self.archive_event(deepcopy(expected_event))
        if (type(accepted) is not dict or set(accepted)!={"runId","shadowId","frameId","sha256"}
                or any(accepted[key]!=expected_event[key] for key in ("runId","shadowId","frameId"))
                or accepted["sha256"]!=event_digest(expected_event)):
            raise ContractError("switch_archive_unconfirmed","archive did not accept the exact immutable switch-event digest")
        try:
            result = self.algorithms.commit_shadow(ledger["activeLeaseId"], ledger_id, payload)
            event=result.get("event",{}); candidate=ledger["frozen"]["candidate"]
            if (event!=expected_event or result.get("contractVersion") != SWITCH_VERSION or event.get("frameId") != frame["frameId"]
                    or event.get("runId")!=frame["runId"] or event.get("vehicleId")!=frame["vehicleId"]
                    or event.get("frozenShadowSha256")!=ledger["frozenSha256"] or event.get("frozenShadow")!=ledger["frozen"]
                    or result.get("leaseId")!=ledger["candidateLeaseId"] or result.get("algorithm")!=candidate
                    or event.get("inputHash")!=last["inputHash"] or event.get("outputHash")!=last["outputHash"]
                    or canonical_hash(result.get("output"))!=last["outputHash"]):
                raise ContractError("switch_contract", "algorithm service returned an unbound switch event")
            validate_output(result["output"],frame,candidate["type"],candidate["outputMode"])
        except Exception:
            # The response may have been lost after releasing the old worker.
            # We still own the frozen candidate lease and must close it before
            # propagating the uncertainty to the sole native writer's stop path.
            with self._lock: ledger["state"]="failed"
            self.algorithms.release(ledger["candidateLeaseId"])
            with self._lock: ledger["candidateReleaseConfirmed"]=True
            raise
        with self._lock:
            ledger["state"] = "committed"; ledger["committedLeaseId"] = result["leaseId"]
            ledger["events"].append(deepcopy(result["event"]))
        return deepcopy(result)

    def cancel(self, ledger_id):
        with self._lock:
            ledger = self._ledgers.get(ledger_id)
            if ledger is None: raise KeyError("switch_ledger_not_found")
            if ledger["state"]=="failed" and ledger.get("candidateReleaseConfirmed"):
                return {"shadowId":ledger_id,"state":"failed","released":True}
            result = self.algorithms.cancel_shadow(ledger["activeLeaseId"], ledger_id)
            ledger["state"] = "cancelled"
            return deepcopy(result)

    def ledger(self, ledger_id):
        with self._lock:
            if ledger_id not in self._ledgers: raise KeyError("switch_ledger_not_found")
            return deepcopy(self._ledgers[ledger_id])
