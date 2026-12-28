"""Explicit versioned ports to independent algorithm and archive processes."""
from cluster_runtime.transport import Endpoint, token_from_env
import os
import re
import hashlib
import json


def frozen_exam_hash(document):
    """Configuration envelope hashing uses its 4MiB budget, never frame limits."""
    if type(document) is not dict:
        raise ValueError("frozen exam must be an object")
    raw = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf8")
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError("frozen exam exceeds the configuration budget")
    return hashlib.sha256(raw).hexdigest()


class ExamAlgorithmClient:
    def __init__(self, endpoint, shadow_token=None):
        self.endpoint = endpoint
        self._shadow_token=shadow_token

    @classmethod
    def from_environment(cls):
        shadow=token_from_env("AW_HIL_EXAM_SHADOW_TOKEN_FILE") if os.getenv("AW_HIL_EXAM_SHADOW_TOKEN_FILE") else None
        return cls(Endpoint.from_env("AW_HIL_EXAM_ALGORITHM"),shadow)

    def lease(self, algorithm_id, run_id, vehicle_id, available_inputs=None):
        return self.endpoint.json("POST", "/internal/v1/exam/slots/lease",
                                  {"algorithmId": algorithm_id, "runId": run_id,
                                   **({"availableInputs": available_inputs} if available_inputs is not None else {})})

    def configuration(self, algorithm_id):
        return self.endpoint.json("GET", f"/internal/v1/exam/algorithms/{algorithm_id}")

    def exchange(self, lease_id, frame):
        result = self.endpoint.json("POST", f"/internal/v1/exam/slots/{lease_id}/frame", frame,
                                    timeout=frame["deadlineMs"] / 1000+.5, max_bytes=4 * 1024 * 1024)
        return result

    def release(self, lease_id):
        return self.endpoint.json("POST", f"/internal/v1/exam/slots/{lease_id}/release", {})

    def _shadow(self,lease_id,suffix,payload):
        if not self._shadow_token: raise ValueError("runtime-only shadow credential is not configured")
        # Receipt-only network grace lets the service return timeout/safe-stop
        # after its immutable candidate deadline; it never extends that budget.
        timeout=payload["frame"]["deadlineMs"]/1000.+.5 if suffix.endswith('/frame') else 30.
        return self.endpoint.json("POST",f"/internal/v1/exam/slots/{lease_id}/shadow"+suffix,payload,
                                  headers={"X-AW-Exam-Runtime":self._shadow_token},timeout=timeout,max_bytes=4*1024*1024)

    def begin_shadow(self,lease_id,payload): return self._shadow(lease_id,"",payload)
    def shadow_frame(self,lease_id,shadow_id,payload): return self._shadow(lease_id,f"/{shadow_id}/frame",payload)
    def commit_shadow(self,lease_id,shadow_id,payload): return self._shadow(lease_id,f"/{shadow_id}/commit",payload)
    def cancel_shadow(self,lease_id,shadow_id): return self._shadow(lease_id,f"/{shadow_id}/cancel",{})


class ExamArchiveClient:
    def __init__(self, endpoint):
        self.endpoint = endpoint

    @classmethod
    def from_environment(cls):
        return cls(Endpoint.from_env("AW_HIL_EXAM_ARCHIVE"))

    def freeze(self, run_id, document):
        return self.endpoint.json("POST", f"/internal/v1/exam/runs/{run_id}/freeze", document)

    def claim_execution(self, run_id, document):
        return self.endpoint.json("POST", f"/internal/v1/exam/runs/{run_id}/execution/claim", document,
                                  timeout=10, max_bytes=4 * 1024 * 1024 + 65536)

    def execution_status(self, run_id):
        return self.endpoint.json("GET", f"/internal/v1/exam/runs/{run_id}/execution",
                                  timeout=10, max_bytes=4 * 1024 * 1024 + 65536)

    def world_execution_status(self, world_id):
        if type(world_id) is not str or not re.fullmatch(r"[0-9]{1,20}", world_id):
            raise ValueError("exact decimal native world identity required")
        return self.endpoint.json("GET", f"/internal/v1/exam/execution-worlds/{world_id}",
                                  timeout=10, max_bytes=4 * 1024 * 1024 + 65536)

    def finish_execution(self, run_id, document):
        return self.endpoint.json("POST", f"/internal/v1/exam/runs/{run_id}/execution/finish", document,
                                  timeout=10, max_bytes=4 * 1024 * 1024 + 65536)

    def blob(self, run_id, vehicle_id, frame, input_id, payload, metadata):
        return self.endpoint.json("PUT", f"/internal/v1/exam/runs/{run_id}/blobs/{vehicle_id}/{frame}/{input_id}", payload,
                                  timeout=10, headers={"Content-Type": "application/octet-stream", "X-AW-Encoding": metadata["encoding"]})

    def append_frame(self, run_id, frame):
        return self.endpoint.json("POST", f"/internal/v1/exam/runs/{run_id}/frames", frame, timeout=10)

    def seal(self, run_id, result):
        return self.endpoint.json("POST", f"/internal/v1/exam/runs/{run_id}/seal", result, timeout=10,
                                  max_bytes=4 * 1024 * 1024)

    def incident(self, run_id, value):
        return self.endpoint.json("POST", f"/internal/v1/exam/runs/{run_id}/incidents", value, timeout=10)

    def event(self,run_id,value):
        return self.endpoint.json("POST",f"/internal/v1/exam/runs/{run_id}/events",value,timeout=10)

    def archive(self, run_id):
        return self.endpoint.json("GET", f"/internal/v1/exam/runs/{run_id}/archive", timeout=10,
                                  max_bytes=64 * 1024 * 1024)


def require_unreserved_exam_world(archive, world_id):
    """Read-only admission check for the gateway's common legacy/write gate."""
    from .mutation_gate import MutationDenied
    try:
        value = archive.world_execution_status(world_id)
        if (type(value) is not dict or set(value) != {"contractVersion", "worldId", "blocked", "execution", "productionAccepted"}
                or value["contractVersion"] != "aw-hil.exam-world-execution-status/1"
                or value["worldId"] != world_id or type(value["blocked"]) is not bool
                or value["productionAccepted"] is not False
                or value["blocked"] != (value["execution"] is not None)):
            raise ValueError("invalid durable world admission receipt")
        if value["blocked"]:
            raise MutationDenied("execution_reconciliation_required", "A retained exam execution reserves this world; read and reconcile its durable record")
    except MutationDenied:
        raise
    except Exception as exc:
        raise MutationDenied("execution_admission_unavailable", "Durable exam admission cannot be confirmed: " + type(exc).__name__) from exc


class ExamCloudClient:
    """Constraint-only port. Native writes remain exclusively in ExamRuntime."""
    PREFIX = "/internal/v1/exam/cloud"

    def __init__(self, endpoint):
        self.endpoint = endpoint

    @classmethod
    def from_environment(cls):
        return cls(Endpoint.from_env("AW_HIL_EXAM_CLOUD"))

    @staticmethod
    def _identity(run_id, value):
        from cluster_runtime.exam_contracts import identifier
        identifier(run_id)
        if value.get("runId") != run_id:
            raise ValueError("cloud port Run identity differs")

    def bind(self, run_id, binding):
        self._identity(run_id, binding)
        return self.endpoint.json("POST", self.PREFIX+"/runs", binding, timeout=10)

    def frame(self, run_id, request):
        self._identity(run_id, request)
        return self.endpoint.json("POST", self.PREFIX+"/frame", request,
            timeout=min(30, max(.1, request["deadlineMs"]/1000)), max_bytes=4*1024*1024)

    def external(self, run_id, request, output):
        self._identity(run_id, request)
        self._identity(run_id, output)
        return self.endpoint.json("POST", self.PREFIX+"/commands",
            {"contractVersion": "aw-hil.cloud-exam-exchange/1", "input": request, "output": output},
            timeout=min(30, max(.1, request["deadlineMs"]/1000)), max_bytes=4*1024*1024)

    def commands(self, run_id, request, output):
        return self.external(run_id, request, output)

    def acks(self, run_id, envelope):
        self._identity(run_id, envelope)
        return self.endpoint.json("POST", self.PREFIX+"/acks", envelope, timeout=10,
            max_bytes=4*1024*1024)

    def query(self, run_id):
        from cluster_runtime.exam_contracts import identifier
        identifier(run_id)
        return self.endpoint.json("GET", self.PREFIX+"/runs/"+run_id, timeout=10)

    def close(self, run_id):
        from cluster_runtime.exam_contracts import identifier
        identifier(run_id)
        return self.endpoint.json("POST", self.PREFIX+"/runs/"+run_id+"/close", {}, timeout=10)

    def abort(self, run_id, reason):
        from cluster_runtime.exam_contracts import identifier
        identifier(run_id)
        return self.endpoint.json("POST", self.PREFIX+"/runs/"+run_id+"/abort",
            {"runId": run_id, "reason": reason}, timeout=10)
