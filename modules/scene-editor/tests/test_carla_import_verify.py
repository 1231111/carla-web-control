"""Real isolated HTTP protocol tests; all engine evidence below is a test double.

Set AW_HIL_VERIFY_SCRIPT to an extracted release tool to run outside the repo.
These tests never contact a deployed service or establish CARLA verification.
"""
from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

SCRIPT = Path(os.environ.get("AW_HIL_VERIFY_SCRIPT", Path(__file__).resolve().parents[1] / "tools/carla_import_verify.py"))
spec = importlib.util.spec_from_file_location("formal_import_verifier", SCRIPT)
verify = importlib.util.module_from_spec(spec); spec.loader.exec_module(verify)


class Wire:
    """Synthetic transport fixture, expressly not native/production evidence."""
    def __init__(self):
        self.calls, self.fault, self.reconciles = [], None, 0
        self.anchor = {"gatewayId": "00000000-0000-0000-0000-000000000001", "source": {"worldId": "1", "egoId": None, "cameraId": None}, "sensors": []}
        self.final = deepcopy(self.anchor); self.final["source"].update(worldId="2", egoId=42)
        self.empty = deepcopy(self.final); self.empty["source"]["egoId"] = None
        pose = {"x": 1.0, "y": 2.0, "z": 0.0, "yawDeg": 0.0}
        self.actor = {"id": "ego", "assetId": "vehicle", "assetVersion": 1, "blueprintId": "vehicle.fixture",
            "kind": "vehicle", "role": "ego", "pose": pose, "speedMps": 0.0,
            "dynamicsProfile": {"resourceId": "physics", "resourceVersion": 1}}
        document = {"actors": [self.actor], "environment": {"nativeWeather": {"parameters": {"cloudiness": 17.5}}}}
        self.plan = {"schemaVersion": "aw-hil.authoring-plan/1", "scenarioId": "scene", "scenarioVersionId": "version",
            "sceneSnapshotHash": "a" * 64, "documentSha256": verify.digest(document), "document": document,
            "road": {"fileSha256": "b" * 64, "semanticSha256": "c" * 64, "roadMu": .8},
            "assets": [{"assetId": "vehicle", "version": 1, "sourceSha256": "d" * 64, "frameDeclaration": {"fixture": True}}],
            "dynamics": [{"resourceId": "physics", "resourceVersion": 1, "configSha256": "e" * 64}], "productionAccepted": False}
        self.plan_hash = verify.digest(self.plan)
        snapshot = {"schemaVersion": "aw-hil.run-simulation-snapshot/1", "fixture": "HTTP protocol only", "productionAccepted": False}
        snapshot["sha256"] = verify.digest(snapshot)
        self.task = {"id": "task", "scenarioVersionId": "version", "algorithmVersionId": "algorithm@v1", "frozenInputsHash": "f" * 64,
                     "executionTarget": "carla-gateway", "executionConfig": {"mode": "single-ai"}}
        self.binding = {"authoringPlan": self.plan, "authoringPlanHash": self.plan_hash, "simulationSnapshot": snapshot,
                        "algorithm": {"reference": "algorithm@v1"}}
        self.preflight = {"executionReady": True, "checks": [{"name": "fixture", "passed": True}], "binding": self.binding}
        self.run = {"id": "record", "pendingRunId": "native-run", "taskId": "task", "executionTarget": "carla-gateway", "state": "CREATED",
            "executionBinding": self.binding, "simulationSnapshotHash": snapshot["sha256"], "gatewayOutcomeUnknown": False,
            "gatewayExecution": {"pending": None, "lease": None, "lastReceipt": None, "confirmedPhase": None}}
        self.flat = {"runRecordId": "record", "runId": "native-run", "scenarioVersionId": "version", "sceneSnapshotHash": "a" * 64,
            "algorithmVersionId": "algorithm@v1", "algorithmSnapshotHash": "e" * 64, "authoringPlanHash": self.plan_hash, **self.anchor}

    def command(self, action):
        return {"commandId": action + "-command", "leaseId": "lease", "fence": 1, "binding": self.flat, "action": action,
                "expectedState": "LEASED" if action == "initialize" else "RUNNING", "deadlineAt": 1.0, "payload": {}}

    def proof(self, stage, before, after, command):
        result = {"stage": stage, "before": before, "after": after, "commandId": command["commandId"], "leaseId": "lease", "fence": 1,
            "runRecordId": "record", "runId": "native-run", "planHash": self.plan_hash,
            "commandFingerprint": verify.digest(command), "originBindingHash": verify.digest(self.flat)}
        result["sha256"] = verify.digest(result)
        return result

    def receipt(self, action, phase, frame, sim_time):
        self.run["state"] = phase
        state = self.run["gatewayExecution"]; state.update(pending=None, confirmedPhase=phase, clock={"frame": frame, "simulationTime": sim_time})
        state["lastReceipt"] = {"commandId": action + "-command", "status": "succeeded", "runRecordId": "record", "runId": "native-run",
            "result": {"state": phase, "frame": frame, "simulationTime": sim_time, **({"algorithmStep": {
                "control": {"throttle": 0.0, "steer": 0.0, "brake": 1.0},
                "observation": {"frame": frame - 1, "simulationTime": sim_time - .05}, "timing": {}}} if action.startswith("advance") else {})}}

    def initialize(self):
        self.run["gatewayOutcomeUnknown"] = False
        self.receipt("initialize", "READY", 10, .5)
        state = self.run["gatewayExecution"]; command = self.command("initialize")
        previous = deepcopy(self.anchor); proofs = []
        for stage in verify.STAGES:
            after = deepcopy(previous)
            if stage == "world-loaded": after["source"]["worldId"] = "2"
            if stage == "ego-created": after["source"]["egoId"] = 42
            proofs.append(self.proof(stage, previous, after, command)); previous = after
        physics = {"state": "applied", "resourceId": "physics", "resourceVersion": 1, "resourceSha256": "e" * 64}
        native_actor = {"instanceId": "ego", "assetId": "vehicle", "assetVersion": 1, "blueprintId": "vehicle.fixture", "nativeActorId": 42,
            "poseENU": self.actor["pose"], "currentPoseENU": self.actor["pose"], "speedMps": 0.0, "assetSourceSha256": "d" * 64,
            "frameDeclarationSha256": verify.digest({"fixture": True}), "dynamicsReceipt": physics}
        weather = {"cloudiness": 17.5}
        state.update(sourceHandoffs=proofs, runtimeIdentity=deepcopy(self.final), authoringInitializationCommand=command,
            lease={"leaseId": "lease", "fence": 1, "binding": self.flat, "phase": "READY", "remainingMs": 110000, "invalidReason": None},
            authoringPreparation={"schemaVersion": "aw-hil.authoring-preparation/1", "productionAccepted": False, "planSha256": self.plan_hash,
                "sourceSnapshotHash": "a" * 64, "documentSha256": self.plan["documentSha256"], "admittedIdentity": self.anchor, "runtimeIdentity": self.final,
                "world": {"worldId": "2", "opendriveSha256": "b" * 64, "nativeReadback": {"semanticSha256": "c" * 64, "sourceSemanticSha256": "c" * 64}},
                "actors": [native_actor], "environment": {"requestedHash": verify.digest(weather), "readbackHash": verify.digest(weather), "parameters": weather},
                "roadMu": {"method": "equivalent-tire-friction", "requestedMu": .8, "actors": [{"instanceId": "ego", "nativeActorId": 42,
                    "baselineFriction": [1.0] * 4, "targetFriction": [1.0] * 4, "readbackFriction": [1.0] * 4}]}, "frame": 10,
                "checks": [{"field": field, "passed": True, "expected": 1, "actual": 1} for field in ("world", "actors", "environment", "roadMu")]})
        if self.fault == "bad-proof": state["sourceHandoffs"][2]["sha256"] = "0" * 64
        if self.fault == "bad-position": state["authoringPreparation"]["actors"][0]["poseENU"] = {**self.actor["pose"], "x": 20}
        if self.fault == "bad-prepare-hash": state["authoringPreparation"]["documentSha256"] = "0" * 64

    def stop(self):
        state = self.run["gatewayExecution"]; clock = state["clock"]; frame, elapsed = clock["frame"], clock["simulationTime"]
        self.receipt("stop", "STOPPED", frame, elapsed)
        checks = [{"frame": frame + offset, "inSnapshot": [], "liveActors": [], "inWorldRegistry": []} for offset in (1, 2)]
        cleanup = {"schemaVersion": "aw-hil.authoring-cleanup/1", "planSha256": self.plan_hash, "productionAccepted": False,
            "environmentRestored": True, "dynamicsRestored": True, "settingsRestored": True, "inputsReleased": False,
            "inputReleasePolicy": "same-lease-release", "cleanupConfirmed": self.fault != "bad-cleanup",
            "actors": [{"instanceId": "ego", "nativeActorId": 42, "destroyed": True, "absentFrames": [frame + 1, frame + 2]}],
            "sensorIdsRemoved": [], "transaction": {"restored": True, "weatherRestored": True, "unknownNativeWrite": False, "errors": [],
                "destroyedActorIds": [42], "allCustodyCleanupChecks": checks, "partialPreparation": self.fault == "partial-initialize",
                "custody": {"actorIds": {"ego": 42}, "ownedActorIds": [42], "sensorIds": [], "unknownNativeWrite": False, "transactionPrepared": True}}}
        command = self.command("stop")
        state.update(authoringStopCommand=command, authoringCleanup=cleanup,
            cleanupHandoff=self.proof("actors-cleaned", self.final, self.empty, command), runtimeIdentity=self.empty)
        state["lease"]["phase"] = "STOPPED"
        if self.fault == "partial-initialize": self.run["state"] = "FAILED"

    def partial(self):
        pure = self.fault == "pure-precheck"
        self.initialize()
        state = self.run["gatewayExecution"]; state.pop("authoringPreparation")
        state["sourceHandoffs"] = [] if pure else state["sourceHandoffs"][:3]
        identity = self.anchor if pure else self.final
        state["runtimeIdentity"] = identity
        command = state["authoringInitializationCommand"]
        state["lease"].update(phase="LEASED" if pure else "UNKNOWN", runtimeIdentity=identity,
                              sourceHandoffs=state["sourceHandoffs"], preparationNoWritesConfirmed=pure)
        receipt = {"status": "rejected" if pure else "unknown", "commandId": command["commandId"], "runRecordId": "record", "runId": "native-run"}
        state.update(authoringAbortEvidence={"initializationCommand": command, "terminalReceipt": receipt,
            "status": {"enabled": True, "inFlight": False, "lease": deepcopy(state["lease"])}},
            authoringAbortNextAction="authoring-release" if pure else "authoring-abort-stop", recoveryOnly=True,
            pending=None, lastReceipt=receipt, confirmedPhase=None)
        self.run.update(state="FAILED", gatewayOutcomeUnknown=False)

    def request(self, method, path, body):
        self.calls.append((method, path, body))
        if method == "GET":
            if path == "/api/v1/test-tasks/task": return self.task
            if path.endswith("/preflight"): return self.preflight
            if path.endswith("/reconcile"):
                self.reconciles += 1
                if self.fault in {"lost-initialize", "pending-initialize"}: self.initialize()
                if self.fault in {"partial-initialize", "pure-precheck"} and self.run["gatewayExecution"].get("authoringAbortEvidence") is None: self.partial()
                if self.fault == "lost-release": self.run["gatewayExecution"].update(released=True, lease=None, pending=None); self.run["gatewayOutcomeUnknown"] = False
            return self.run
        if path == verify.API: return self.run
        state = self.run["gatewayExecution"]
        if path.endswith("/initialize"):
            if self.fault in {"lost-initialize", "pending-initialize", "unknown-initialize", "partial-initialize", "pure-precheck"}:
                state["pending"] = {"kind": "command", "action": "initialize", "command": self.command("initialize")}
                self.run["gatewayOutcomeUnknown"] = True
            else: self.initialize()
        elif path.endswith("/start"): self.receipt("start", "RUNNING", 10, .5)
        elif path.endswith("/advance"):
            frame = state["clock"]["frame"]; elapsed = state["clock"]["simulationTime"]
            self.receipt("advance-" + str(frame), "RUNNING", frame + (2 if self.fault == "bad-frame" else 1), elapsed + .05)
            if self.fault == "empty-algorithm": state["lastReceipt"]["result"]["algorithmStep"] = {}
        elif path.endswith("/stop"): self.stop()
        elif path.endswith("/release"):
            if self.fault == "lost-release":
                state["pending"] = {"kind": "release", "request": {"requestId": "original-release", "leaseId": "lease", "fence": 1}}
                self.run["gatewayOutcomeUnknown"] = True
            else: state.update(released=True, lease=None)
        return self.run


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def do_GET(self): self.handle_request()
    def do_POST(self): self.handle_request()
    def handle_request(self):
        length = int(self.headers.get("Content-Length", "0")); raw = self.rfile.read(length) if length else b"{}"
        wire = self.server.wire
        if wire.fault == "unauthorized":
            self.send_response(401); self.end_headers(); self.wfile.write(b"credential-should-not-appear"); return
        value = deepcopy(wire.request(self.command, self.path, json.loads(raw)))
        lost = self.command == "POST" and ((self.path.endswith("/initialize") and wire.fault == "lost-initialize")
            or (self.path == verify.API and wire.fault == "lost-create") or (self.path.endswith("/release") and wire.fault == "lost-release"))
        if lost:
            self.connection.shutdown(socket.SHUT_RDWR); self.connection.close(); return
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(json.dumps({"code": 0, "data": value}).encode())


class VerifierTests(unittest.TestCase):
    def setUp(self):
        self.wire = Wire(); self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler); self.server.daemon_threads = True
        self.server.wire = self.wire
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True); self.thread.start()
        self.base = "http://127.0.0.1:" + str(self.server.server_port)
        self.addCleanup(self.server.server_close); self.addCleanup(self.server.shutdown)

    def run_verify(self, fault=None):
        self.wire.fault = fault
        return verify.Verifier(verify.Platform(self.base, {}, timeout=.2), task_id="task", steps=2,
                               poll_seconds=.08, poll_interval=.005).execute()

    def posts(self): return [path for method, path, body in self.wire.calls if method == "POST"]

    def test_full_formal_sequence_retains_distinct_ids_and_never_accepts_production(self):
        report = self.run_verify()
        self.assertTrue(report["engineVerified"], report.get("error")); self.assertTrue(report["cleanupVerified"])
        self.assertTrue(report["leaseReleased"]); self.assertFalse(report["productionAccepted"])
        self.assertEqual(("record", "native-run", 2), (report["runRecordId"], report["runId"], report["stepsConfirmed"]))
        self.assertEqual([verify.API, verify.API + "/record/initialize", verify.API + "/start", verify.API + "/record/advance",
                          verify.API + "/record/advance", verify.API + "/stop", verify.API + "/record/release"], self.posts())
        self.assertEqual({"taskId": "task", "expectedSimulationSnapshotHash": self.wire.binding["simulationSnapshot"]["sha256"]}, self.wire.calls[2][2])

    def test_pending_and_lost_initialize_only_get_original_record_without_reposting(self):
        for fault in ("pending-initialize", "lost-initialize"):
            with self.subTest(fault=fault):
                self.wire = Wire(); self.server.wire = self.wire
                report = self.run_verify(fault)
                self.assertTrue(report["engineVerified"], report.get("error")); self.assertGreater(self.wire.reconciles, 0)
                self.assertEqual(1, self.posts().count(verify.API + "/record/initialize"))

    def test_unresolved_initialize_never_starts_stops_or_releases(self):
        report = self.run_verify("unknown-initialize")
        self.assertFalse(report["engineVerified"]); self.assertTrue(report["recoveryRequired"])
        self.assertEqual("initialize-command", report["retainedPending"]["command"]["commandId"])
        self.assertEqual([verify.API, verify.API + "/record/initialize"], self.posts())

    def test_lost_create_never_guesses_record_or_creates_again(self):
        report = self.run_verify("lost-create")
        self.assertFalse(report["engineVerified"]); self.assertNotIn("runRecordId", report)
        self.assertTrue(report["recoveryRequired"]); self.assertEqual([verify.API], self.posts())

    def test_partial_failure_safely_cleans_original_custody_but_run_stays_failed(self):
        report = self.run_verify("partial-initialize")
        self.assertFalse(report["engineVerified"]); self.assertTrue(report["cleanupVerified"], report.get("cleanupError"))
        self.assertTrue(report["leaseReleased"]); self.assertNotIn(verify.API + "/start", self.posts())
        self.assertEqual("FAILED", report["state"])
        self.assertEqual(1, self.posts().count(verify.API + "/record/initialize"))
        self.assertEqual(1, self.posts().count(verify.API + "/stop"))

    def test_known_pure_precheck_refusal_releases_without_stop_or_start(self):
        report = self.run_verify("pure-precheck")
        self.assertFalse(report["engineVerified"]); self.assertTrue(report.get("noNativeWritesConfirmed"), report.get("cleanupError"))
        self.assertTrue(report["leaseReleased"]); self.assertNotIn(verify.API + "/stop", self.posts())
        self.assertNotIn(verify.API + "/start", self.posts())

    def test_bad_preparation_proof_position_or_hash_prevents_start_but_cleans_confirmed_owner(self):
        for fault in ("bad-proof", "bad-position", "bad-prepare-hash"):
            with self.subTest(fault=fault):
                self.wire = Wire(); self.server.wire = self.wire
                report = self.run_verify(fault)
                self.assertFalse(report["engineVerified"]); self.assertNotIn(verify.API + "/start", self.posts())
                self.assertTrue(report["cleanupVerified"], report.get("cleanupError")); self.assertTrue(report["leaseReleased"])

    def test_frame_gap_fails_before_second_step_and_cleans_owned_run(self):
        report = self.run_verify("bad-frame")
        self.assertFalse(report["engineVerified"]); self.assertEqual(0, report["stepsConfirmed"])
        self.assertEqual(1, self.posts().count(verify.API + "/record/advance")); self.assertTrue(report["leaseReleased"])

    def test_empty_algorithm_evidence_is_not_a_verified_formal_step(self):
        report = self.run_verify("empty-algorithm")
        self.assertFalse(report["engineVerified"]); self.assertEqual("algorithm-step-1", report["error"])
        self.assertEqual(0, report["stepsConfirmed"]); self.assertTrue(report["leaseReleased"])

    def test_failed_cleanup_never_releases_and_lost_release_only_queries_original_id(self):
        report = self.run_verify("bad-cleanup")
        self.assertFalse(report["engineVerified"]); self.assertFalse(report["cleanupVerified"])
        self.assertNotIn(verify.API + "/record/release", self.posts())
        self.wire = Wire(); self.server.wire = self.wire
        report = self.run_verify("lost-release")
        self.assertTrue(report["engineVerified"], report.get("error"))
        self.assertEqual(1, self.posts().count(verify.API + "/record/release"))

    def test_preflight_false_or_tampered_snapshot_performs_no_writes(self):
        self.wire.preflight["executionReady"] = False
        self.assertFalse(self.run_verify()["engineVerified"]); self.assertEqual([], self.posts())
        self.wire = Wire(); self.server.wire = self.wire
        self.wire.binding["simulationSnapshot"]["sha256"] = "0" * 64
        self.assertFalse(self.run_verify()["engineVerified"]); self.assertEqual([], self.posts())

    def test_unauthorized_response_and_credentials_never_enter_report(self):
        report = self.run_verify("unauthorized")
        self.assertNotIn("credential-should-not-appear", json.dumps(report)); self.assertEqual([], self.posts())
        redacted = verify.redact({"value": "Bearer opaque-secret; session=cookie-secret"}, {"Authorization": "Bearer opaque-secret", "Cookie": "session=cookie-secret"})
        self.assertNotIn("opaque-secret", json.dumps(redacted)); self.assertNotIn("cookie-secret", json.dumps(redacted))

    def test_cli_is_standalone_and_existing_report_prevents_all_http_writes(self):
        result = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), "--help"], capture_output=True, timeout=10)
        self.assertEqual(0, result.returncode, result.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "retained.json"; report.write_text("previous evidence")
            result = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), "--platform-url", self.base, "--task-id", "task",
                "--steps", "1", "--report", str(report)], capture_output=True, timeout=10)
            self.assertEqual(2, result.returncode); self.assertEqual("previous evidence", report.read_text())
            self.assertEqual([], self.wire.calls)

    def test_cli_runs_outside_repository_and_writes_complete_atomic_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "formal-report.json"
            environment = {**os.environ, "AW_HIL_VERIFY_HEADERS": '{"Authorization":"Bearer fixture-private-value"}'}
            result = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), "--platform-url", self.base, "--task-id", "task",
                "--steps", "1", "--report", str(output), "--timeout", "1", "--poll-seconds", "1"],
                cwd=tmp, env=environment, capture_output=True, timeout=15)
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertTrue(report["engineVerified"]); self.assertTrue(report["cleanupVerified"])
            self.assertTrue(report["leaseReleased"]); self.assertFalse(report["productionAccepted"])
            self.assertNotIn("fixture-private-value", output.read_text(encoding="utf-8") + result.stdout.decode())
            self.assertEqual(["formal-report.json"], [p.name for p in Path(tmp).iterdir()])

    def test_header_url_json_and_response_bounds_fail_closed(self):
        for raw in ('{"Authorization":"x\\r\\nInjected: yes"}', '{"Host":"evil"}', '{"X-Key":"one","x-key":"two"}'):
            with patch.dict(os.environ, AW_HIL_VERIFY_HEADERS=raw), self.assertRaises(verify.VerificationError): verify.credential_headers()
        for url in ("file:///tmp/x", "http://name:secret@example.com", self.base + "/api", self.base + "?key=secret"):
            with self.assertRaises(verify.VerificationError): verify.Platform(url, {})
        for raw in (b'{"x":1,"x":2}', b'{"x":1e999}', b'{"x":NaN}'):
            with self.assertRaises(verify.VerificationError): verify.decode(raw)
        with patch.object(verify, "MAX_RESPONSE", 16), self.assertRaises(verify.VerificationError):
            verify.Platform(self.base, {}).request("GET", "/api/v1/test-tasks/task")


if __name__ == "__main__": unittest.main()
