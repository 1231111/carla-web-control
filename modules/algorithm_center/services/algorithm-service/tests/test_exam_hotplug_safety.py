"""Deterministic worker ownership checks; no CARLA, Docker or external candidates."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("_hotplug_algorithm_service", ROOT / "main.py")
service = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(service)
registry_module = importlib.import_module("_aw_hil_algorithm_service.application.exam_registry")
switching_module = importlib.import_module("_aw_hil_algorithm_service.application.exam_switching")
adapters = importlib.import_module("_aw_hil_algorithm_service.infrastructure.exam_adapters")
from cluster_runtime.exam_contracts import ContractError, contract_for, output_header
from cluster_runtime.input_catalog import fixed_check_frame

SELECTED = [dict(inputId=name, frequencyHz=20., required=True) for name in ("ego_state", "target_speed")]


def configuration(name):
    return dict(name=name, type="control", contractVersion=contract_for("control"),
        implementationVersion="ownership-fixture", transport={"kind": "process", "command": [sys.executable]},
        selectedInputs=deepcopy(SELECTED), timeoutMs=1000.,
        resource={"cpuCores": 1., "memoryMb": 128, "gpuCount": 0}, outputMode="control")


class MemoryAdapter:
    def __init__(self, config):
        self.closed = False
        self.fail_close = False
        self.close_gate = None

    def exchange(self, frame, timeout):
        return {**output_header(frame, "control"), "status": "ok", "reason": "memory-only ownership fixture",
                "control": {"throttle": 0., "brake": 1., "steer": 0.}}

    def close(self):
        if self.close_gate:
            self.close_gate[0].set()
            if not self.close_gate[1].wait(3): raise RuntimeError("test close gate timed out")
        if self.fail_close: raise adapters.AdapterError("resource_release_unconfirmed", "fixture cleanup unconfirmed")
        self.closed = True


class HotplugOwnershipTests(unittest.TestCase):
    def registry(self, **kwargs):
        registry = registry_module.ExamRegistry(adapter_factory=MemoryAdapter, **kwargs)
        self.addCleanup(registry.close)
        return registry

    def ready(self, registry, name):
        row = registry.register(configuration(name))
        self.assertEqual(registry.check(row["id"])["state"], "ready")
        return row

    def frame(self, identity="run", number=1):
        frame = fixed_check_frame("control", SELECTED)
        frame.update(runId=identity, vehicleId="ego", frameId=number, simTimeSec=number * .05, deadlineMs=1000.)
        for value in frame["inputs"].values(): value.update(frameId=number, simTimeSec=frame["simTimeSec"])
        return frame

    def prepared(self):
        registry = self.registry(slots=2)
        first, second = self.ready(registry, "active"), self.ready(registry, "candidate")
        active = registry.lease({"runId": "run", "algorithmId": first["id"]})["leaseId"]
        shadow = registry.begin_shadow(active, dict(algorithmId=second["id"], configurationHash=second["configurationHash"],
            vehicleId="ego", stableFrames=2, maxControlDelta=dict(throttle=.1, brake=.1, steer=.1)))
        for number in range(1, 4):
            frame = self.frame(number=number)
            output = registry.execute(active, frame)
            receipt = registry.shadow_frame(active, shadow["shadowId"], {"frame": frame, "activeOutput": output["output"]})
        payload = {key: receipt[key] for key in ("switchToken", "atFrameId", "vehicleId", "inputHash", "outputHash")}
        return registry, active, shadow, payload

    def test_commit_owns_same_shadow_lock_as_cancel(self):
        registry, active, shadow, payload = self.prepared()
        entered, resume = threading.Event(), threading.Event()
        original, hits, result = switching_module.time.monotonic, [0], {}
        def pause():
            if threading.current_thread().name == "ownership-commit":
                hits[0] += 1
                if hits[0] == 2:
                    entered.set()
                    if not resume.wait(3): raise RuntimeError("test commit gate timed out")
            return original()
        def commit():
            try: result["commit"] = registry.commit_shadow(active, shadow["shadowId"], payload)
            except Exception as exc: result["error"] = exc
        with patch.object(switching_module.time, "monotonic", pause):
            thread = threading.Thread(target=commit, name="ownership-commit")
            thread.start()
            try:
                self.assertTrue(entered.wait(3))
                with self.assertRaises(ContractError): registry.cancel_shadow(active, shadow["shadowId"])
            finally:
                resume.set(); thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertNotIn("error", result)
        self.assertTrue(registry.leases[active]["released"])
        self.assertFalse(registry.leases[shadow["candidateLeaseId"]]["released"])

    def test_cancel_winner_is_rechecked_after_commit_acquires_lock(self):
        registry, active, shadow, payload = self.prepared()
        entered, resume, result = threading.Event(), threading.Event(), {}
        native_lock = threading.Lock()
        class GatedLock:
            def acquire(self, *args, **kwargs):
                if threading.current_thread().name == "ownership-late-commit":
                    entered.set()
                    if not resume.wait(3): raise RuntimeError("test shadow gate timed out")
                return native_lock.acquire(*args, **kwargs)
            def release(self): native_lock.release()
        registry.shadows[shadow["shadowId"]]["lock"] = GatedLock()
        def commit():
            try: result["commit"] = registry.commit_shadow(active, shadow["shadowId"], payload)
            except Exception as exc: result["error"] = exc
        thread = threading.Thread(target=commit, name="ownership-late-commit")
        thread.start()
        try:
            self.assertTrue(entered.wait(3))
            self.assertEqual(registry.cancel_shadow(active, shadow["shadowId"])["state"], "cancelled")
        finally:
            resume.set(); thread.join(3)
        self.assertIsInstance(result.get("error"), ContractError)
        self.assertNotIn("commit", result)
        self.assertFalse(registry.leases[active]["released"])

    def test_concurrent_checks_share_slot_and_resource_admission(self):
        for limits, expected in ((dict(slots=1), "slot_pool_busy"), (dict(slots=4, cpu_cores=1.), "resource_exhausted")):
            with self.subTest(limits=limits):
                entered, resume, result = threading.Event(), threading.Event(), {}
                class Checking(MemoryAdapter):
                    def exchange(self, frame, timeout):
                        entered.set()
                        if not resume.wait(3): raise RuntimeError("test check gate timed out")
                        return super().exchange(frame, timeout)
                registry = self.registry(**limits)
                registry.adapter_factory = Checking
                first, second = (registry.register(configuration(name)) for name in ("first", "second"))
                def check():
                    try: result["check"] = registry.check(first["id"])
                    except Exception as exc: result["error"] = exc
                thread = threading.Thread(target=check); thread.start()
                try:
                    self.assertTrue(entered.wait(3))
                    with self.assertRaises(ContractError) as rejected: registry.check(second["id"])
                    self.assertEqual(rejected.exception.code, expected)
                finally:
                    resume.set(); thread.join(3)
                self.assertNotIn("error", result)
                self.assertEqual(result["check"]["state"], "ready")

    def test_check_cannot_overbook_a_running_lease(self):
        registry = self.registry(slots=1)
        first = self.ready(registry, "active")
        registry.lease({"runId": "run", "algorithmId": first["id"]})
        other = registry.register(configuration("other"))
        with self.assertRaises(ContractError) as rejected: registry.check(other["id"])
        self.assertEqual(rejected.exception.code, "slot_pool_busy")
        self.assertEqual(registry.get(other["id"])["state"], "registered")

    def test_draining_worker_keeps_capacity_and_refuses_frames(self):
        registry = self.registry(slots=1)
        row = self.ready(registry, "active")
        lease = registry.lease({"runId": "run", "algorithmId": row["id"]})["leaseId"]
        worker = registry.leases[lease]["workers"][0]["adapter"]
        entered, resume, result = threading.Event(), threading.Event(), {}
        worker.close_gate = entered, resume
        def release():
            try: result["release"] = registry.release(lease)
            except Exception as exc: result["error"] = exc
        thread = threading.Thread(target=release); thread.start()
        try:
            self.assertTrue(entered.wait(3))
            self.assertFalse(registry.leases[lease]["released"])
            with self.assertRaises(ContractError): registry.execute(lease, self.frame())
            with self.assertRaises(ContractError) as rejected: registry.lease({"runId": "next", "algorithmId": row["id"]})
            self.assertEqual(rejected.exception.code, "slot_pool_busy")
        finally:
            resume.set(); thread.join(3)
        self.assertNotIn("error", result)
        self.assertTrue(result["release"]["released"])

    def test_failed_close_retains_budget_and_retry_uses_original_adapter(self):
        registry = self.registry(slots=1)
        row = self.ready(registry, "active")
        lease = registry.lease({"runId": "run", "algorithmId": row["id"]})["leaseId"]
        worker = registry.leases[lease]["workers"][0]["adapter"]
        worker.fail_close = True
        try:
            with self.assertRaises(ContractError): registry.release(lease)
            self.assertFalse(registry.leases[lease]["released"])
            with self.assertRaises(ContractError): registry.execute(lease, self.frame())
            with self.assertRaises(ContractError): registry.lease({"runId": "next", "algorithmId": row["id"]})
            self.assertIs(registry.leases[lease]["workers"][0]["adapter"], worker)
        finally: worker.fail_close = False
        self.assertTrue(registry.release(lease)["released"])

    def test_unconfirmed_check_close_keeps_budget_and_retries_same_instance(self):
        registry = self.registry(slots=1)
        created = []
        def factory(config):
            adapter = MemoryAdapter(config); adapter.fail_close = True
            created.append(adapter); return adapter
        registry.adapter_factory = factory
        row = registry.register(configuration("check"))
        try:
            result = registry.check(row["id"])
            self.assertEqual(result["state"], "failed")
            self.assertFalse(result["check"]["resourceReleaseConfirmed"])
            other = registry.register(configuration("other"))
            with self.assertRaises(ContractError): registry.check(other["id"])
        finally:
            for adapter in created: adapter.fail_close = False
        result = registry.check(row["id"])
        self.assertTrue(result["check"]["resourceReleaseConfirmed"])
        self.assertEqual(len(created), 1, "cleanup retry must not construct a replacement worker")

    def test_initialization_cancellation_keeps_adapter_owned_until_confirmed_close(self):
        registry = self.registry(slots=1)
        row = self.ready(registry, "active")
        entered, resume, created, result = threading.Event(), threading.Event(), [], {}
        def factory(config):
            adapter = MemoryAdapter(config); created.append(adapter); entered.set()
            if not resume.wait(3): raise RuntimeError("test startup gate timed out")
            return adapter
        registry.adapter_factory = factory
        def lease():
            try: result["lease"] = registry.lease({"runId": "run", "algorithmId": row["id"]})
            except Exception as exc: result["error"] = exc
        thread = threading.Thread(target=lease); thread.start()
        try:
            self.assertTrue(entered.wait(3))
            identity = next(iter(registry.leases))
            with self.assertRaises(ContractError): registry.release(identity)
            self.assertFalse(registry.leases[identity]["released"])
        finally:
            resume.set(); thread.join(3)
        self.assertNotIn("lease", result)
        self.assertIsInstance(result.get("error"), ContractError)
        self.assertIs(registry.leases[identity]["workers"][0]["adapter"], created[0])
        self.assertTrue(created[0].closed)
        self.assertTrue(registry.leases[identity]["released"])

    def test_relative_file_argument_is_frozen_against_declared_cwd(self):
        registry = self.registry()
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory) / "candidate.py"; script.write_text("before", encoding="utf8")
            config = configuration("relative")
            config["transport"].update(command=[sys.executable, "-u", "candidate.py"], cwd=directory)
            row = registry.register(config); registry.check(row["id"])
            script.write_text("after", encoding="utf8")
            with self.assertRaises(ContractError) as rejected: registry.lease({"runId": "run", "algorithmId": row["id"]})
            self.assertEqual(rejected.exception.code, "implementation_changed")
            self.assertIn(str(script.resolve()), [value["path"] for value in registry.records[row["id"]]["implementationArtifacts"]])

    def test_container_inspect_timeout_finishes_blocked_without_launching(self):
        registry = registry_module.ExamRegistry()
        self.addCleanup(registry.close)
        config = configuration("container")
        config["transport"] = {"kind": "container", "image": "fixture@sha256:" + "a" * 64}
        row = registry.register(config)
        with patch.object(adapters.shutil, "which", return_value=sys.executable), patch.object(adapters.subprocess, "run", side_effect=[
                subprocess.CompletedProcess([], 0, b"1", b""), subprocess.TimeoutExpired("inspect", 3), subprocess.CompletedProcess([], 0, b"", b"")]), \
                patch.object(adapters.subprocess, "Popen") as launch:
            result = registry.check(row["id"])
        self.assertEqual(result["state"], "offline")
        self.assertEqual(result["check"]["status"], "blocked")
        self.assertTrue(result["check"]["resourceReleaseConfirmed"])
        launch.assert_not_called()


if __name__ == "__main__": unittest.main()
