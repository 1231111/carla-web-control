"""R02c actual ASGI controller/service/kernel + native client + Run manager.

All engine writes terminate in an explicitly isolated provider fixture. No
service is listening and no production bootstrap or CARLA module is imported.
"""
from __future__ import annotations

# Tests and fixtures use their owning module; subprocesses retain the platform
# source root so deployment checks do not select a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_PLATFORM_ROOT = _REPOSITORY_ROOT / "modules/platform/services/platform-api"
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))



import sys as _sys
from pathlib import Path as _Path
_ROOT = _REPOSITORY_ROOT
_sys.path.extend([str(_ROOT / 'modules/simulation/services/simulation-service'), str(_ROOT / 'modules/simulation/services/simulation-service/tests'), str(_ROOT / 'modules/simulation/services/simulation-service/tools')])
import asyncio
import copy
import json
import os
from pathlib import Path
import sys
import unittest
from threading import Event
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

sys.path.insert(0, str(_REPOSITORY_ROOT))
from application.runtime.execution_service import ExecutionService
from application.runtime.execution_kernel import ExecutionNotApplied
from application.runtime.mutation_gate import MutationGate, MutationDenied
from interfaces.http.engine_execution_controller import create_engine_execution_router
from application.runtime.carla_runtime_provider import CarlaRuntimeProvider
from loop_timing import meets_realtime_20hz
from test_carla_runtime_provider import World, Ego

from app import main
from app import carla_run_archive
from app.carla_raw_sensors import RAW_SENSOR_SCHEMA
from app.sensor_rest_contract import SENSOR_REST_RUNTIME, sensor_rest_contract
from modules.data_storage.modules.replay.tests.test_carla_run_archive import collision_event, collision_summary, sensor_step_receipt
from modules.simulation.modules.live_engine.tests.test_gateway_execution import GatewayExecutionTests


class AsgiWire:
    def __init__(self, application):
        self.application = application
        self.calls = []
        self.lose = None
        self.persistent = False
        self.block_command_response = False
        self.writers = []
    async def open(self, *args, **kwargs):
        reader = asyncio.StreamReader(limit=kwargs.get("limit", 16384))
        writer = AsgiWriter(self, reader)
        self.writers.append(writer)
        return reader, writer
    async def dispatch(self, payload, reader):
        raw_header, body = payload.split(b"\r\n\r\n", 1)
        lines = raw_header.split(b"\r\n")
        method, path, _ = lines[0].decode().split(" ")
        lose_response = self.lose == path
        if lose_response:
            self.lose = None
        headers = [(key.strip().lower(), value.strip()) for key, value in (line.split(b":", 1) for line in lines[1:])]
        self.calls.append((method, path, json.loads(body) if body else None))
        sent, received = [], False
        async def receive():
            nonlocal received
            if received: return {"type": "http.disconnect"}
            received = True
            return {"type": "http.request", "body": body, "more_body": False}
        async def send(value): sent.append(value)
        await self.application({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
            "method": method, "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": b"",
            "headers": headers, "client": ("isolated-fixture", 1), "server": ("fixture", 80)}, receive, send)
        if self.block_command_response and path == "/api/engine/execution/command":
            self.block_command_response = False
            await asyncio.Event().wait()  # the client's actual deadline must cancel this drain
        if lose_response:
            # Simulate a disconnect after the provider has handled the request.
            reader.feed_eof()
            return
        response = b"".join(row.get("body", b"") for row in sent[1:])
        status = sent[0]["status"]
        reader.feed_data(f"HTTP/1.1 {status} Fixture\r\nContent-Type: application/json\r\nContent-Length: {len(response)}\r\n\r\n".encode() + response)
        if not self.persistent or b"Connection: keep-alive" not in raw_header:
            reader.feed_eof()


class AsgiWriter:
    def __init__(self, wire, reader):
        self.wire, self.reader, self.transport = wire, reader, self
        self.task = None
        self.closed = False
    def write(self, value): self.task = asyncio.create_task(self.wire.dispatch(value, self.reader))
    async def drain(self): await self.task
    def is_closing(self): return self.closed
    def close(self): self.closed = True
    def abort(self): self.closed = True


def dynamics_receipt(row, baseline, params, phase, last_frame, last_sim):
    """Synthetic isolated-provider receipt matching the frozen profile."""
    target_mass = params.get("massKg", baseline)
    readback_mass = target_mass if phase == "applied" else baseline
    before = {k: (baseline if k == "massKg" else v) for k, v in params.items()}
    readback = params if phase == "applied" else before
    names = []
    for key, value in params.items():
        if key == "wheels":
            names += [f"wheels.{w['position']}.{f}" for w in value for f in w if f != "position"]
        else:
            names.append(key)
    profile = row["value"]["nativePhysics"]
    return {"resourceId": row["id"], "resourceVersion": row["version"],
            "resourceSha256": row["sha256"], "blueprintId": profile["blueprintId"],
            "state": phase, "beforeMassKg": baseline, "targetMassKg": target_mass,
            "readbackMassKg": readback_mass, "driftDetected": False,
            "preparationFrames": [
                {"frame": last_frame - 1, "simulationTime": last_sim - .05,
                 "readbackMassKg": readback_mass},
                {"frame": last_frame, "simulationTime": last_sim,
                 "readbackMassKg": readback_mass}],
            "dynamicsSchemaVersion": profile["schemaVersion"],
            "targetCarlaVersion": profile.get("targetCarlaVersion"),
            "carlaServerVersion": "1.0", "paramsApplied": names,
            "beforeParams": copy.deepcopy(before), "readbackParams": copy.deepcopy(readback)}



def isolated_provider(parent, gate):
    class IsolatedProvider:
        def capabilities(self):
            return {"runLifecycle": True, "pause": True, "synchronousStep": True,
                    "sensorRestAlgorithm": parent.sensor_capability}
        def execute(self, *, binding, action, payload, guard):
            with gate.execution(parent.service.read_ticket()):
                guard()
                parent.provider_calls.append(action)
                if action == parent.provider_rejection:
                    raise ExecutionNotApplied(parent.provider_rejection_code, "isolated known rejection")
                if action == "start":
                    parent.start_frame = parent.session["clock"]["frame"]
                if action in {"step", "advance"}:
                    parent.session["clock"]["frame"] += 1
                    parent.session["clock"]["simulationTime"] += .05 if parent.sensor_evidence else .075
                states = {"initialize": "READY", "start": "RUNNING", "pause": "PAUSED", "resume": "RUNNING",
                          "step": "PAUSED", "advance": "RUNNING", "stop": "STOPPED"}
                result = {"state": states[action], "frame": parent.session["clock"]["frame"],
                          "simulationTime": parent.session["clock"]["simulationTime"]}
                if action == "initialize" and isinstance(payload, dict) and payload.get("dynamicsResource"):
                    row = payload["dynamicsResource"]
                    profile = row["value"]["nativePhysics"]
                    params = profile.get("params") or {"massKg": profile["massKg"]}
                    baseline = payload["snapshot"]["ego"]["physics"]["massKg"]
                    parent._dynamics_fixture = (row, baseline, params)
                    frame, sim = result["frame"], result["simulationTime"]
                    result["frame"], result["simulationTime"] = frame + 2, sim + .1
                    parent.session["clock"].update(frame=frame + 2, simulationTime=sim + .1)
                    result["dynamicsReceipt"] = dynamics_receipt(
                        row, baseline, params, "applied", frame + 2, sim + .1)
                if action == "stop" and getattr(parent, "_dynamics_fixture", None):
                    row, baseline, params = parent._dynamics_fixture
                    result["dynamicsReceipt"] = dynamics_receipt(
                        row, baseline, params, "restored",
                        result["frame"] + 2, result["simulationTime"] + .1)
                    parent._dynamics_fixture = None
                if action == "start" and parent.collision_fixture:
                    result["collisionSensorId"] = 45
                if action in {"step", "advance"} and parent.sensor_evidence:
                    state = parent.sensor_evidence.pop(0)
                    evidence = sensor_step_receipt(parent.manager.run_record, result["frame"], result["simulationTime"], state)
                    result.update(evidence["result"])
                    if parent.sensor_receipt_mutation:
                        parent.sensor_receipt_mutation(result)
                    if result.get("collisionStopRequired") is True:
                        parent.collision_event = collision_event(result["frame"], result["simulationTime"])
                if action == "stop" and parent.collision_fixture:
                    result["collisionEvidence"] = collision_summary(parent.manager.run_record,
                        start=parent.start_frame, end=result["frame"],
                        events=[parent.collision_event] if parent.collision_event else [])
                if action == "stop" and parent.raw_sensor_fixture:
                    sensor = next(row for row in binding["sensors"] if row["kind"] == "camera")
                    result["rawSensorArchive"] = {
                        "schemaVersion": RAW_SENSOR_SCHEMA, "runId": binding["runId"], "recordId": binding["runRecordId"],
                        "gatewayId": binding["gatewayId"], "source": binding["source"], "status": "partial",
                        "startFrame": parent.start_frame, "endFrame": result["frame"], "sensors": [
                            {**sensor, "sampleCount": 1, "droppedCount": 0, "missingCount": None}],
                    }
                return result
    return IsolatedProvider()
