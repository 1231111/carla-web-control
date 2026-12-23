#!/usr/bin/env python3
"""Formal platform HTTP task/Run verifier, requiring only Python's stdlib.

Every POST is sent once. Uncertain writes only reconcile the original record.
No CARLA import, native RPC, subprocess, scene store or world writer exists here.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

API = "/api/v1/engine/run"
MAX_RESPONSE = 32 * 1024 * 1024
STAGES = ("streams-retired", "world-loaded", "ego-created", "sensors-created")


class VerificationError(ValueError):
    """Diagnostics are fixed codes, never server bodies or credentials."""


class RequestFailed(VerificationError):
    pass


def require(condition, code):
    if not condition: raise VerificationError(code)


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode("utf-8")


def digest(value):
    return sha256(canonical(value)).hexdigest()


def finite(value):
    return type(value) in (int, float) and math.isfinite(value) and abs(value) < 2**53


def identifier(value):
    require(isinstance(value, str) and re.fullmatch(r"[\w.-]{1,128}", value, re.ASCII), "invalid_identifier")
    return quote(value, safe="")


def decode(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, "duplicate_json_key")
            result[key] = value
        return result
    def invalid(_value): raise VerificationError("nonfinite_json")
    try:
        value = json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid)
        canonical(value)
        return value
    except (ValueError, UnicodeError, TypeError, RecursionError, OverflowError):
        raise VerificationError("invalid_finite_json") from None


def credential_headers(path=None):
    if path is not None:
        with Path(path).open("rb") as stream: raw = stream.read(16385)
    else: raw = os.environ.get("AW_HIL_VERIFY_HEADERS", "{}").encode("utf-8")
    require(len(raw) <= 16384, "credential_headers_too_large")
    result = decode(raw)
    require(type(result) is dict and len(result) <= 16, "invalid_credential_headers")
    seen = {"host", "content-length", "transfer-encoding", "connection", "content-type"}
    for key, value in result.items():
        require(isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9-]{1,64}", key) and key.lower() not in seen
                and isinstance(value, str) and 0 < len(value) <= 8192 and value.isascii()
                and all(32 <= ord(ch) <= 126 for ch in value), "invalid_credential_headers")
        seen.add(key.lower())
    return result


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RequestFailed("http_redirect_refused")


class Platform:
    def __init__(self, base, headers, *, timeout=5):
        location = urlsplit(base)
        require(location.scheme in {"http", "https"} and location.hostname and not location.username
                and not location.password and location.path in {"", "/"} and not location.query
                and not location.fragment, "invalid_platform_url")
        try: location.port
        except ValueError: raise VerificationError("invalid_platform_url") from None
        self.base, self.headers, self.timeout = base.rstrip("/"), headers, timeout
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def request(self, method, path, body=None):
        request = Request(self.base + path, method=method, data=canonical(body) if body is not None else None,
            headers={**self.headers, "Accept": "application/json", "Cache-Control": "no-store",
                     **({"Content-Type": "application/json"} if body is not None else {})})
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                raw = response.read(MAX_RESPONSE + 1)
                require(len(raw) <= MAX_RESPONSE, "response_too_large")
                require(response.status == 200, "unexpected_http_status")
        except HTTPError as exc:
            status = exc.code; exc.close()
            raise RequestFailed("http_" + str(status)) from None
        except (URLError, OSError, TimeoutError):
            raise RequestFailed("http_transport_outcome_unconfirmed") from None
        value = decode(raw)
        require(type(value) is dict and type(value.get("code")) is int and value["code"] == 0
                and type(value.get("data")) is dict, "invalid_platform_envelope")
        return value["data"]


class Verifier:
    def __init__(self, client, *, task_id, steps, poll_seconds=120, poll_interval=.25, checkpoint=None):
        self.client, self.task_id, self.steps = client, task_id, steps
        self.poll_seconds, self.poll_interval, self.checkpoint = poll_seconds, poll_interval, checkpoint
        self.run, self.plan, self.plan_hash, self.snapshot_hash, self.stop_sent = None, None, None, None, False
        self.report = {"contract": "aw-hil.scene-import-verification/2", "transport": "platform-http", "taskId": task_id,
            "engineVerified": False, "cleanupVerified": False, "leaseReleased": False, "productionAccepted": False,
            "checks": [], "stepsRequested": steps, "stepsConfirmed": 0, "evidence": {"steps": []}}

    def save(self):
        if self.checkpoint: self.checkpoint(self.report)

    def check(self, name, condition, detail=""):
        self.report["checks"].append({"name": name, "status": "PASS" if condition else "FAIL", "detail": detail})
        self.save()
        require(condition, name)

    def retain(self, run):
        require(type(run) is dict and run.get("id") == self.report.get("runRecordId")
                and run.get("taskId") == self.task_id, "original_run_record_changed")
        binding = run.get("executionBinding") or {}
        require(binding.get("authoringPlanHash") == self.plan_hash and digest(binding.get("authoringPlan")) == self.plan_hash
                and run.get("simulationSnapshotHash") == self.snapshot_hash, "frozen_run_binding_changed")
        self.run = run
        state = run.get("gatewayExecution") or {}
        self.report.update(runId=run.get("pendingRunId"), state=run.get("state"),
            outcomeUnknown=run.get("gatewayOutcomeUnknown") is True,
            retainedPending=deepcopy(state.get("pending")), retainedLease=deepcopy(state.get("lease")))
        for key in ("authoringPreparation", "authoringCleanup", "sourceHandoffs", "cleanupHandoff", "lastReceipt",
                    "authoringInitializationCommand", "authoringStopCommand", "runtimeIdentity", "authoringAbortEvidence", "authoringAbortNextAction"):
            if key in state: self.report["evidence"][key] = deepcopy(state[key])
        self.save()
        return run

    @staticmethod
    def settled(run):
        return (run.get("gatewayExecution") or {}).get("pending") is None and run.get("gatewayOutcomeUnknown") is not True

    def read_original(self, reconcile=False):
        return self.retain(self.client.request("GET", API + "/" + identifier(self.report["runRecordId"])
                                              + ("/reconcile" if reconcile else "")))

    def mutation(self, name, path, phase, previous_command=None):
        self.read_original()
        require(self.settled(self.run), "original_operation_unsettled")
        self.report["lastIntent"] = {"action": name, "runRecordId": self.run["id"], "sentOnce": True}
        self.save()
        needs_read = False
        try: self.retain(self.client.request("POST", path, {}))
        except VerificationError: needs_read = True
        until = time.monotonic() + self.poll_seconds
        while True:
            if needs_read:
                try: self.read_original(reconcile=True)
                except RequestFailed:
                    if time.monotonic() >= until: raise VerificationError(name + "_outcome_unknown_original_id_only") from None
                    time.sleep(min(self.poll_interval, max(0, until - time.monotonic())))
                    continue
            state = self.run.get("gatewayExecution") or {}; receipt = state.get("lastReceipt") or {}
            matches = (self.settled(self.run) and state.get("confirmedPhase") == phase and
                (state.get("released") is True and state.get("lease") is None if name == "release" else
                 receipt.get("status") == "succeeded" and receipt.get("commandId") != previous_command))
            if matches:
                self.check(name, True, "原 Run 回执与原生确认阶段一致")
                return self.run
            if self.settled(self.run): raise VerificationError(name + "_not_confirmed")
            if time.monotonic() >= until: raise VerificationError(name + "_outcome_unknown_original_id_only")
            time.sleep(min(self.poll_interval, max(0, until - time.monotonic())))
            needs_read = True

    def proof(self, row, command, stage, before):
        flat = command["binding"]
        expected = {"stage": stage, "commandId": command["commandId"], "leaseId": command["leaseId"],
            "fence": command["fence"], "runRecordId": self.run["id"], "runId": self.run["pendingRunId"],
            "planHash": self.plan_hash, "commandFingerprint": digest(command), "originBindingHash": digest(flat), "before": before}
        return (type(row) is dict and all(type(row.get(k)) is type(v) and row.get(k) == v for k, v in expected.items())
            and row.get("sha256") == digest({k: v for k, v in row.items() if k != "sha256"})
            and row.get("after", {}).get("gatewayId") == flat["gatewayId"])

    def prepare_checks(self):
        state = self.run["gatewayExecution"]; prep = state.get("authoringPreparation") or {}
        command = state.get("authoringInitializationCommand") or {}
        self.check("preparation-evidence", prep.get("schemaVersion") == "aw-hil.authoring-preparation/1"
            and prep.get("productionAccepted") is False and prep.get("planSha256") == self.plan_hash
            and prep.get("sourceSnapshotHash") == self.plan["sceneSnapshotHash"]
            and prep.get("documentSha256") == self.plan["documentSha256"] and type(command.get("binding")) is dict)
        flat = command["binding"]; previous = prep.get("admittedIdentity")
        self.check("preparation-command", flat.get("runRecordId") == self.run["id"]
            and flat.get("runId") == self.run["pendingRunId"] and flat.get("authoringPlanHash") == self.plan_hash
            and previous == {key: flat[key] for key in ("gatewayId", "source", "sensors")})
        rows = state.get("sourceHandoffs")
        self.check("preparation-handoff-count", type(rows) is list and len(rows) == 4)
        for stage, row in zip(STAGES, rows):
            self.check("handoff-" + stage, self.proof(row, command, stage, previous)); previous = row["after"]
        self.check("native-runtime-identity", previous == prep.get("runtimeIdentity") == state.get("runtimeIdentity")
            and previous.get("source", {}).get("egoId") is not None)
        world = prep.get("world") or {}; road = world.get("nativeReadback") or {}
        self.check("native-road-readback", world.get("worldId") == previous["source"]["worldId"]
            and world.get("opendriveSha256") == self.plan["road"]["fileSha256"]
            and road.get("semanticSha256") == road.get("sourceSemanticSha256") == self.plan["road"]["semanticSha256"])
        actors = prep.get("actors"); expected = self.plan["document"]["actors"]
        self.check("native-actor-inventory", type(actors) is list and len(actors) == len(expected)
            and len({row.get("nativeActorId") for row in actors}) == len(expected))
        actual = {row.get("instanceId"): row for row in actors}
        assets = {(row["assetId"], row["version"]): row for row in self.plan["assets"]}
        for actor in expected:
            row = actual.get(actor["id"], {}); pose = row.get("poseENU") or {}; asset = assets[(actor["assetId"], actor["assetVersion"])]
            self.check("actor-" + actor["id"], row.get("assetId") == actor["assetId"] and row.get("assetVersion") == actor["assetVersion"]
                and row.get("blueprintId") == actor["blueprintId"] and row.get("assetSourceSha256") == asset["sourceSha256"]
                and row.get("frameDeclarationSha256") == digest(asset["frameDeclaration"])
                and type(row.get("nativeActorId")) is int and row["nativeActorId"] > 0
                and set(pose) == {"x", "y", "z", "yawDeg"} and all(finite(v) for v in pose.values())
                and all(abs(pose[k] - actor["pose"][k]) <= .02 for k in ("x", "y", "z"))
                and abs((pose["yawDeg"] - actor["pose"]["yawDeg"] + 180) % 360 - 180) <= .1
                and finite(row.get("speedMps")) and abs(row["speedMps"] - actor["speedMps"]) <= .05)
            reference = actor.get("dynamicsProfile")
            if reference is not None:
                receipt = row.get("dynamicsReceipt") or {}
                profile = next((p for p in self.plan["dynamics"] if p["resourceId"] == reference["resourceId"]
                                and p["resourceVersion"] == reference["resourceVersion"]), {})
                self.check("dynamics-" + actor["id"], receipt.get("state") == "applied"
                    and receipt.get("resourceId") == reference["resourceId"] and receipt.get("resourceVersion") == reference["resourceVersion"]
                    and receipt.get("resourceSha256") == profile.get("configSha256"))
        weather = prep.get("environment") or {}; requested = self.plan["document"]["environment"]["nativeWeather"]["parameters"]
        actual_weather = weather.get("parameters") or {}
        self.check("native-weather-readback", weather.get("requestedHash") == digest(requested)
            and weather.get("readbackHash") == digest(actual_weather) and set(actual_weather) == set(requested)
            and all(finite(actual_weather[k]) and abs(actual_weather[k] - v) <= 1e-4 for k, v in requested.items()))
        mu = prep.get("roadMu") or {}; vehicles = [a for a in expected if a["kind"] == "vehicle"]; mu_rows = mu.get("actors") or []
        self.check("equivalent-road-mu", mu.get("method") == "equivalent-tire-friction"
            and mu.get("requestedMu") == self.plan["road"]["roadMu"] and len(mu_rows) == len(vehicles)
            and {r.get("instanceId") for r in mu_rows} == {a["id"] for a in vehicles}, "轮胎摩擦等效；非逐轮地面材料 μ")
        for row in mu_rows:
            target, observed = row.get("targetFriction"), row.get("readbackFriction")
            self.check("mu-readback-" + row["instanceId"], type(target) is list and type(observed) is list
                and len(target) == len(observed) == 4 and all(finite(v) and v > 0 for v in target + observed)
                and all(math.isclose(a, b, rel_tol=1e-6) for a, b in zip(target, observed)))
        checks = prep.get("checks") or []
        self.check("platform-preparation-checks", len(checks) == 4
            and [r.get("field") for r in checks] == ["world", "actors", "environment", "roadMu"]
            and all(r.get("passed") is True for r in checks))
        lease = state.get("lease") or {}
        self.check("preparation-lease", lease.get("phase") == "READY" and finite(lease.get("remainingMs"))
            and lease["remainingMs"] > 0 and lease.get("invalidReason") is None)

    def cleanup_checks(self):
        state = self.run["gatewayExecution"]; cleanup = state.get("authoringCleanup") or {}; prep = self.report["evidence"].get("authoringPreparation") or {}
        abort = state.get("authoringAbortEvidence")
        if not prep and abort is not None:
            before = self.abort_checks(abort)
            raw = cleanup.get("transaction") or {}; custody = raw.get("custody") or {}
            owned = custody.get("actorIds") or {}
            self.check("partial-owned-inventory", raw.get("partialPreparation") is True
                and custody.get("unknownNativeWrite") is False and set(owned) <= {a["id"] for a in self.plan["document"]["actors"]}
                and all(type(v) is int and v > 0 for v in owned.values()) and len(set(owned.values())) == len(owned)
                and custody.get("ownedActorIds") == sorted(owned.values()))
            old = [{"instanceId": key, "nativeActorId": value} for key, value in owned.items()]
            prep = {"actors": old, "frame": 0, "runtimeIdentity": before}
        self.check("native-cleanup-restoration", cleanup.get("schemaVersion") == "aw-hil.authoring-cleanup/1"
            and cleanup.get("planSha256") == self.plan_hash and cleanup.get("productionAccepted") is False
            and all(cleanup.get(k) is True for k in ("environmentRestored", "dynamicsRestored", "settingsRestored", "cleanupConfirmed"))
            and cleanup.get("inputsReleased") is False and cleanup.get("inputReleasePolicy") == "same-lease-release")
        raw = cleanup.get("transaction") or {}; checks = raw.get("allCustodyCleanupChecks") or []
        self.check("native-cleanup-transaction", raw.get("restored") is True and raw.get("weatherRestored") is True
            and raw.get("unknownNativeWrite") is False and raw.get("errors") == [] and len(checks) >= 2
            and all(type(row.get("frame")) is int and all(row.get(k) == [] for k in ("inSnapshot", "liveActors", "inWorldRegistry")) for row in checks[-2:])
            and checks[-1]["frame"] == checks[-2]["frame"] + 1)
        actors, old = cleanup.get("actors"), prep.get("actors") or []
        self.check("native-cleanup-inventory", type(actors) is list and len(actors) == len(old))
        actual = {row.get("instanceId"): row for row in actors}
        for previous in old:
            row = actual.get(previous["instanceId"], {})
            frames = row.get("absentFrames")
            self.check("cleanup-" + previous["instanceId"], row.get("instanceId") == previous["instanceId"]
                and row.get("nativeActorId") == previous["nativeActorId"] and row.get("destroyed") is True
                and type(frames) is list and len(frames) == 2 and all(type(f) is int and f >= prep["frame"] for f in frames)
                and frames[1] == frames[0] + 1 and frames == [r["frame"] for r in checks[-2:]]
                and row["nativeActorId"] in raw.get("destroyedActorIds", []))
        command = state.get("authoringStopCommand") or {}; final = state.get("runtimeIdentity") or {}; source = final.get("source") or {}
        self.check("native-cleanup-handoff", self.proof(state.get("cleanupHandoff"), command, "actors-cleaned", prep.get("runtimeIdentity"))
            and state["cleanupHandoff"]["after"] == final and source.get("egoId") is None
            and source.get("cameraId") is None and final.get("sensors") == [])
        self.report["cleanupVerified"] = True; self.save()

    def abort_checks(self, abort):
        command, receipt, status = abort["initializationCommand"], abort["terminalReceipt"], abort["status"]
        lease = status.get("lease") or {}; flat = command.get("binding") or {}
        self.check("partial-initialize-original-owner", command.get("action") == "initialize"
            and flat.get("runRecordId") == self.run["id"] and flat.get("runId") == self.run["pendingRunId"]
            and flat.get("authoringPlanHash") == self.plan_hash and flat.get("sceneSnapshotHash") == self.plan["sceneSnapshotHash"]
            and flat.get("scenarioVersionId") == self.plan["scenarioVersionId"]
            and receipt.get("commandId") == command.get("commandId") and receipt.get("runRecordId") == self.run["id"]
            and receipt.get("runId") == self.run["pendingRunId"] and receipt.get("status") in {"unknown", "rejected"}
            and status.get("enabled") is True and status.get("inFlight") is False
            and lease.get("leaseId") == command.get("leaseId") and lease.get("fence") == command.get("fence")
            and lease.get("binding") == flat and lease.get("phase") in {"UNKNOWN", "LEASED"})
        rows = lease.get("sourceHandoffs") or []; previous = {k: flat[k] for k in ("gatewayId", "source", "sensors")}
        self.check("partial-handoff-prefix", len(rows) <= 4)
        for stage, row in zip(STAGES, rows):
            self.check("partial-handoff-" + stage, self.proof(row, command, stage, previous)); previous = row["after"]
        self.check("partial-runtime-identity", previous == lease.get("runtimeIdentity"))
        return previous

    def stop_and_release(self):
        self.stop_sent = True
        previous = ((self.run.get("gatewayExecution") or {}).get("lastReceipt") or {}).get("commandId")
        self.mutation("stop", API + "/stop", "STOPPED", previous)
        self.cleanup_checks()
        self.mutation("release", API + "/" + identifier(self.report["runRecordId"]) + "/release", "STOPPED")
        self.report["leaseReleased"] = True; self.save()

    def execute(self):
        try:
            task = self.client.request("GET", "/api/v1/test-tasks/" + identifier(self.task_id))
            self.check("frozen-task", task.get("id") == self.task_id and isinstance(task.get("frozenInputsHash"), str)
                and re.fullmatch(r"[0-9a-f]{64}", task["frozenInputsHash"]) and (task.get("executionConfig") or {}).get("mode") == "single-ai"
                and task.get("executionTarget") == "carla-gateway")
            preflight = self.client.request("GET", "/api/v1/test-tasks/" + identifier(self.task_id) + "/preflight")
            checks = preflight.get("checks") or []
            self.check("formal-preflight", preflight.get("executionReady") is True and bool(checks)
                and all(r.get("passed") is True for r in checks if r.get("gating", True)), "预检通过不代表引擎已运行")
            binding = preflight["binding"]; self.plan = binding.get("authoringPlan"); self.plan_hash = binding.get("authoringPlanHash")
            snapshot = binding.get("simulationSnapshot") or {}; self.snapshot_hash = snapshot.get("sha256")
            self.check("frozen-authoring-plan", type(self.plan) is dict and digest(self.plan) == self.plan_hash
                and self.plan.get("schemaVersion") == "aw-hil.authoring-plan/1" and self.plan.get("productionAccepted") is False
                and self.plan.get("scenarioVersionId") == task.get("scenarioVersionId")
                and binding.get("algorithm", {}).get("reference") == task.get("algorithmVersionId")
                and digest(self.plan.get("document")) == self.plan.get("documentSha256"))
            self.check("frozen-simulation-snapshot", snapshot.get("schemaVersion") == "aw-hil.run-simulation-snapshot/1"
                and self.snapshot_hash == digest({k: v for k, v in snapshot.items() if k != "sha256"}))
            self.report.update(planSha256=self.plan_hash, simulationSnapshotHash=self.snapshot_hash, scenarioId=self.plan["scenarioId"],
                scenarioVersionId=self.plan["scenarioVersionId"], frozenInputsHash=task["frozenInputsHash"], createAttempted=True)
            self.report["evidence"].update(plan=deepcopy(self.plan), preflightChecks=deepcopy(checks)); self.save()
            run = self.client.request("POST", API, {"taskId": self.task_id, "expectedSimulationSnapshotHash": self.snapshot_hash})
            require(isinstance(run.get("id"), str), "create_outcome_unknown_no_record_id")
            self.report["runRecordId"] = run["id"]; self.retain(run)
            self.check("formal-run-created", run.get("executionTarget") == "carla-gateway" and run.get("state") == "CREATED"
                and isinstance(run.get("pendingRunId"), str))
            self.mutation("initialize", API + "/" + identifier(run["id"]) + "/initialize", "READY")
            self.prepare_checks()
            self.mutation("start", API + "/start", "RUNNING", self.run["gatewayExecution"]["lastReceipt"]["commandId"])
            for index in range(self.steps):
                state = self.run["gatewayExecution"]; clock = deepcopy(state["clock"]); previous = state["lastReceipt"]["commandId"]
                self.mutation("advance-" + str(index + 1), API + "/" + identifier(run["id"]) + "/advance", "RUNNING", previous)
                state = self.run["gatewayExecution"]; receipt = state["lastReceipt"]
                self.check("native-frame-" + str(index + 1), type(state["clock"].get("frame")) is int
                    and state["clock"]["frame"] == clock["frame"] + 1 and finite(state["clock"].get("simulationTime"))
                    and abs(state["clock"]["simulationTime"] - clock["simulationTime"] - .05) <= 1e-6)
                step = receipt.get("result", {}).get("algorithmStep") or {}
                control, observation = step.get("control") or {}, step.get("observation") or {}
                self.check("algorithm-step-" + str(index + 1), set(step) == {"control", "observation", "timing"}
                    and type(step.get("timing")) is dict and set(control) == {"throttle", "steer", "brake"}
                    and all(finite(v) for v in control.values()) and 0 <= control["throttle"] <= 1
                    and -1 <= control["steer"] <= 1 and 0 <= control["brake"] <= 1
                    and type(observation.get("frame")) is int and observation["frame"] == clock["frame"]
                    and finite(observation.get("simulationTime"))
                    and abs(observation["simulationTime"] - clock["simulationTime"]) <= 1e-6)
                self.report["stepsConfirmed"] += 1; self.report["evidence"]["steps"].append(deepcopy(receipt)); self.save()
            self.stop_and_release(); self.report["engineVerified"] = True
        except (VerificationError, KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
            code = str(exc) if isinstance(exc, VerificationError) else "incomplete_platform_evidence"
            self.report["error"] = code; self.report["checks"].append({"name": "verification", "status": "FAIL", "detail": code})
            if self.run is not None and not self.stop_sent and self.settled(self.run):
                state = self.run.get("gatewayExecution") or {}
                abort = state.get("authoringAbortEvidence")
                partial = state.get("recoveryOnly") is True and state.get("authoringAbortNextAction") == "authoring-abort-stop" and type(abort) is dict
                pure_refusal = state.get("recoveryOnly") is True and state.get("authoringAbortNextAction") == "authoring-release" and type(abort) is dict
                if state.get("confirmedPhase") in {"READY", "RUNNING", "PAUSED"} or partial or pure_refusal:
                    try:
                        if partial or pure_refusal: self.abort_checks(abort)
                        if pure_refusal:
                            lease = abort["status"]["lease"]
                            self.check("no-native-writes-confirmed", lease.get("preparationNoWritesConfirmed") is True
                                and lease.get("phase") == "LEASED" and lease.get("sourceHandoffs") == []
                                and abort["terminalReceipt"].get("status") == "rejected")
                            self.mutation("release", API + "/" + identifier(self.run["id"]) + "/release", state.get("confirmedPhase"))
                            self.report.update(leaseReleased=True, noNativeWritesConfirmed=True)
                        else: self.stop_and_release()
                    except (VerificationError, KeyError, TypeError, IndexError, AttributeError): self.report["cleanupError"] = "cleanup_unconfirmed_original_id_only"
            self.report["recoveryRequired"] = bool(self.report.get("createAttempted")) and not self.report["leaseReleased"]
        self.save()
        return self.report


def redact(value, headers):
    secrets = set(headers.values())
    for text in tuple(secrets):
        if text.lower().startswith("bearer "): secrets.add(text[7:])
        secrets.update(p.strip().split("=", 1)[1] for p in text.split(";") if "=" in p)
    if isinstance(value, dict): return {k: redact(v, headers) for k, v in value.items()}
    if isinstance(value, list): return [redact(v, headers) for v in value]
    if isinstance(value, str):
        for secret in sorted((s for s in secrets if s), key=len, reverse=True): value = value.replace(secret, "[REDACTED]")
    return value


def parser():
    result = argparse.ArgumentParser(description="通过平台正式任务/Run/租约验证制作场景。每项写入只发送一次，未知结果仅按原 Run 查询。")
    result.add_argument("--platform-url", required=True, help="平台或可信入口根地址，不是场景编辑器8010")
    result.add_argument("--task-id", required=True, help="已保存并冻结的 single-ai 制作场景任务编号")
    result.add_argument("--steps", type=int, required=True, help="显式正式算法推进步数，1–240；每步50ms")
    result.add_argument("--report", type=Path, required=True, help="新建JSON报告路径；不覆盖已有报告")
    result.add_argument("--headers-file", type=Path, help="受信入口提供的HTTP头JSON文件，或AW_HIL_VERIFY_HEADERS环境变量")
    result.add_argument("--timeout", type=float, default=5, help="单次HTTP超时秒，0.1–15；不重发POST")
    result.add_argument("--poll-seconds", type=float, default=120, help="原Run只读对账窗口秒，1–180")
    result.add_argument("--poll-interval", type=float, default=.25, help="只读轮询间隔秒，0.05–2")
    return result


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        require(1 <= args.steps <= 240, "steps_out_of_range")
        require(finite(args.timeout) and .1 <= args.timeout <= 15, "timeout_out_of_range")
        require(finite(args.poll_seconds) and 1 <= args.poll_seconds <= 180, "poll_window_out_of_range")
        require(finite(args.poll_interval) and .05 <= args.poll_interval <= 2, "poll_interval_out_of_range")
        identifier(args.task_id); headers = credential_headers(args.headers_file)
        client = Platform(args.platform_url, headers, timeout=args.timeout)
        with args.report.open("x", encoding="utf-8") as stream:
            stream.write('{"engineVerified":false,"productionAccepted":false,"status":"started"}\n')
        def checkpoint(report):
            raw = json.dumps(redact(report, headers), ensure_ascii=False, indent=2, allow_nan=False) + "\n"
            # Same-directory atomic replacement preserves the last complete
            # original-ID checkpoint even if the process is interrupted.
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=args.report.parent, delete=False) as stream:
                staged = Path(stream.name)
                try: stream.write(raw); stream.flush(); os.fsync(stream.fileno())
                except BaseException:
                    stream.close(); staged.unlink(missing_ok=True); raise
            try: staged.replace(args.report)
            finally: staged.unlink(missing_ok=True)
        report = Verifier(client, task_id=args.task_id, steps=args.steps, poll_seconds=args.poll_seconds,
            poll_interval=args.poll_interval, checkpoint=checkpoint).execute()
        for row in report["checks"]: print(row["status"] + " " + redact(row["name"], headers))
        print("engineVerified=" + str(report["engineVerified"]).lower()); print("productionAccepted=false")
        return 0 if report["engineVerified"] else 1
    except (OSError, ValueError):
        print("FAIL verifier_configuration_or_report_io", file=sys.stderr)
        return 2


if __name__ == "__main__": sys.exit(main())
