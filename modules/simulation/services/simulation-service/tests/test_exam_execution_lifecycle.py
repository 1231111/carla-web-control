"""Execution admission and unknown-write recovery, using explicit software ports."""
from copy import deepcopy
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
from concurrent.futures import ThreadPoolExecutor
import threading
import ast
import os
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from application.runtime.exam_clients import ExamArchiveClient, require_unreserved_exam_world, frozen_exam_hash
from application.runtime.exam_runtime import ExamRuntime
from application.runtime.mutation_gate import MutationGate, MutationDenied
from cluster_runtime.exam_contracts import canonical_hash
from interfaces.http.exam_controller import create_exam_router
from tests.test_authoring_backend import BackendWorld
from tests.test_authoring_transaction import CARLA
from tests.test_exam_script_integration import plan, Archive, Algorithms, Capture, with_collision_blueprint
from tests.test_native_lane_change import Waypoint, CARLA as LANE_CARLA


def setup_runtime(archive=None):
    frozen = plan()
    world = with_collision_blueprint(BackendWorld(frozen["scenario"]["authoringPlan"], 123))
    source, target = Waypoint(-1, -2.), Waypoint(-2, 1.5)
    source.right, target.left = target, source
    world.get_map = lambda: NS(name="TownFixture", to_opendrive=lambda: "fixture-road",
        get_waypoint=lambda location, **kw: source if location.y < -.25 else target)
    carla = NS(**vars(CARLA))
    carla.WorldSettings = lambda: NS()
    carla.Rotation = lambda yaw=0., pitch=0., roll=0.: NS(yaw=yaw, pitch=pitch, roll=roll)
    carla.LaneType, carla.LaneChange = LANE_CARLA.LaneType, LANE_CARLA.LaneChange
    gate = MutationGate(lambda: world.id)
    archive = archive or Archive()
    runtime = ExamRuntime(world, carla, gate, Algorithms(), archive, native_version="1.0",
        traffic_controller_factory=lambda world, actor, spec: NS(step=lambda *args: CARLA.VehicleControl(
            throttle=.2, brake=0., steer=.1)))
    return frozen, world, gate, archive, runtime


def execute(runtime, frozen):
    with patch("application.runtime.exam_runtime.NativeFrameCapture", Capture):
        runtime.start(frozen)
        return runtime.wait(5)


def test_completed_run_is_read_back_without_a_second_native_write_or_thread():
    frozen, world, gate, archive, runtime = setup_runtime()
    first = execute(runtime, frozen)
    assert first["status"] == "completed" and archive.released
    before = deepcopy(world.writes)
    world.get_map = Mock(side_effect=AssertionError("duplicate start may not prepare the world"))
    with patch("application.runtime.exam_runtime.threading.Thread") as thread:
        second = runtime.start(frozen)
    assert second["status"] == "completed" and second["released"]
    assert second["result"] == archive.result and world.writes == before
    thread.assert_not_called()
    assert not gate.snapshot()["owned"]


def test_restarted_runtime_observes_persisted_admission_and_never_resimulates():
    frozen, world, gate, archive, runtime = setup_runtime()
    request = {"contractVersion":"aw-hil.exam-execution-claim/1", "executionId":"12f1a431-ebcc-48ef-b033-315418e324ab",
               "worldId":"123", "frozenSha256":frozen_exam_hash(frozen), "frozen":frozen}
    archive.claim_execution(frozen["runId"], request)
    result = runtime.start(frozen)
    assert result["status"] == "recovery-required" and result["requiresReconciliation"]
    assert result["frames"] == 0 and not world.writes and not world.spawn_count
    assert not gate.snapshot()["owned"]


def test_claim_ack_lost_after_persistence_keeps_ticket_and_does_not_retry():
    class LostClaim(Archive):
        calls = 0
        def claim_execution(self, run, value):
            self.calls += 1
            super().claim_execution(run, value)
            raise OSError("injected lost admission ACK")
    frozen, world, gate, archive, runtime = setup_runtime(LostClaim())
    result = runtime.start(frozen)
    assert result["status"] == "recovery-required" and result["worldLeaseRetained"]
    assert archive.calls == 1 and gate.snapshot()["owned"]
    assert not world.writes and runtime._thread is None
    with pytest.raises(MutationDenied):
        with gate.legacy():
            pytest.fail("unknown admission cannot permit legacy writes")
    # A new executor only reads the already persisted attempt.
    restarted = ExamRuntime(world, CARLA, MutationGate(lambda: world.id), Algorithms(), archive, native_version="1.0")
    assert restarted.start(frozen)["status"] == "recovery-required"
    assert archive.calls == 1 and not world.writes


@pytest.mark.parametrize("change", ["wrong-execution", "wrong-world", "wrong-hash", "malformed"])
def test_invalid_admission_receipt_never_mutates_native_world(change):
    class InvalidClaim(Archive):
        def claim_execution(self, run, value):
            receipt = super().claim_execution(run, value)
            if change == "wrong-execution": receipt["execution"]["executionId"] = "caf1a431-ebcc-48ef-b033-315418e324ab"
            elif change == "wrong-world": receipt["execution"]["worldId"] = "987"
            elif change == "wrong-hash": receipt["execution"]["frozenSha256"] = "0"*64
            else: receipt["accepted"] = 1
            return receipt
    frozen, world, gate, archive, runtime = setup_runtime(InvalidClaim())
    result = runtime.start(frozen)
    assert result["status"] == "recovery-required" and gate.snapshot()["owned"]
    assert not world.writes and not world.spawn_count


def test_thread_start_failure_retains_persisted_attempt_and_zero_native_writes():
    frozen, world, gate, archive, runtime = setup_runtime()
    with patch("application.runtime.exam_runtime.threading.Thread") as thread:
        thread.return_value.start.side_effect = RuntimeError("injected executor startup failure")
        thread.return_value.is_alive.return_value = False
        result = runtime.start(frozen)
    assert result["status"] == "recovery-required" and archive.execution is not None
    assert gate.snapshot()["owned"] and not world.writes


@pytest.mark.parametrize("lost_at", ["seal", "finish"])
def test_terminal_ack_loss_uses_exact_readback_without_repeating_writes(lost_at):
    class LostTerminal(Archive):
        seal_calls = finish_calls = 0
        def seal(self, run, value):
            self.seal_calls += 1
            super().seal(run, value)
            if lost_at == "seal": raise OSError("injected lost seal ACK")
        def finish_execution(self, run, value):
            self.finish_calls += 1
            result = super().finish_execution(run, value)
            if lost_at == "finish": raise OSError("injected lost finish ACK")
            return result
    frozen, world, gate, archive, runtime = setup_runtime(LostTerminal())
    result = execute(runtime, frozen)
    assert result["status"] == "completed" and archive.released and not gate.snapshot()["owned"]
    assert archive.seal_calls == archive.finish_calls == 1
    assert result["executionReceipt"]["result"] == archive.result
    assert result["worldRestoration"]["confirmed"] and world.registry == {}


def test_mismatched_terminal_readback_preserves_world_reservation():
    class WrongSeal(Archive):
        finish_called = False
        def seal(self, run, value):
            super().seal(run, value)
            self.result["frames"] += 1
        def finish_execution(self, run, value):
            self.finish_called = True
            return super().finish_execution(run, value)
    frozen, world, gate, archive, runtime = setup_runtime(WrongSeal())
    result = execute(runtime, frozen)
    assert result["status"] == "recovery-required" and not archive.finish_called
    assert gate.snapshot()["owned"] and not archive.released


def test_append_committed_but_ack_lost_reconciles_without_replay_or_duplicate_append():
    class LostAppend(Archive):
        calls = 0
        def append_frame(self, run, value):
            self.calls += 1
            super().append_frame(run, value)
            raise OSError("injected lost append ACK after durable publication")
    frozen, world, gate, archive, runtime = setup_runtime(LostAppend())
    result = execute(runtime, frozen)
    assert result["status"] == "failed" and archive.released and not gate.snapshot()["owned"]
    assert result["acknowledgedFrames"] == 0 and result["frames"] == 1
    assert result["lastCommittedFrameId"] == archive.frames[0]["frameId"]
    assert archive.calls == len(archive.frames) == 1
    assert "lost append ACK" in archive.result["reason"]


def test_dead_worker_is_reported_from_durable_record_instead_of_running_forever():
    frozen, world, gate, archive, runtime = setup_runtime()
    with patch("application.runtime.exam_runtime.threading.Thread") as thread:
        thread.return_value.is_alive.return_value = False
        result = runtime.start(frozen)
    assert result["status"] == "recovery-required" and result["requiresReconciliation"]
    assert not world.writes and gate.snapshot()["owned"]


@pytest.mark.parametrize("operation", ["claim", "legacy", "reset", "reserve", "queued"])
def test_durable_reservation_blocks_common_admissions_even_after_gateway_restart(operation):
    port = NS(world_execution_status=lambda world: {"contractVersion":"aw-hil.exam-world-execution-status/1",
        "worldId":world, "blocked":True, "execution":{"runId":"retained"}, "productionAccepted":False})
    gate = MutationGate(lambda: 123, admission_guard=lambda owner: require_unreserved_exam_world(port, "123"))
    with pytest.raises(MutationDenied, match="retained exam"):
        if operation == "claim": gate.claim("new-run")
        elif operation == "reserve": gate.reserve()
        elif operation == "queued":
            # A queued operation reserved before a restart still rechecks admission.
            initial = MutationGate(lambda: 123)
            ticket = initial.reserve()
            initial._admission_guard = gate._admission_guard
            with initial.queued(ticket): pytest.fail("queued write bypass")
        else:
            with gate.legacy(allow_safety=operation == "reset"): pytest.fail("legacy/reset bypass")
    # Emergency safety braking remains a distinct source-bound path.
    with gate.safety(123) as brake:
        assert brake


@pytest.mark.parametrize("reply", [OSError("offline"), {}, {"contractVersion":"aw-hil.exam-world-execution-status/1",
    "worldId":"different", "blocked":False, "execution":None, "productionAccepted":False}])
def test_world_admission_unavailable_or_invalid_fails_closed(reply):
    method = Mock(side_effect=reply) if isinstance(reply, Exception) else Mock(return_value=reply)
    with pytest.raises(MutationDenied, match="cannot be confirmed"):
        require_unreserved_exam_world(NS(world_execution_status=method), "123")
    method.assert_called_once_with("123")


def test_http_retry_returns_current_attempt_and_rejects_mutated_freeze_without_new_factory():
    frozen = {"runId":"run", "contractVersion":"software-route-fixture"}
    retained = {"runId":"run", "frozenSha256":canonical_hash(frozen), "status":"running"}
    runtime = NS(start=Mock(return_value=retained), status=lambda: deepcopy(retained))
    factory = Mock(return_value=runtime)
    app = FastAPI()
    app.include_router(create_exam_router(factory, execution_key="fixture-deployment-key", enabled=True))
    client = TestClient(app)
    headers = {"x-aistar-execution-key":"fixture-deployment-key"}
    assert client.post("/api/engine/exam/runs/run/start", json=frozen, headers=headers).json() == retained
    assert client.post("/api/engine/exam/runs/run/start", json=frozen, headers=headers).json() == retained
    changed = {**frozen, "changed":True}
    assert client.post("/api/engine/exam/runs/run/start", json=changed, headers=headers).status_code == 422
    assert factory.call_count == runtime.start.call_count == 1


def test_execution_client_ports_are_bounded_read_only_or_single_write_calls():
    endpoint = Mock()
    client = ExamArchiveClient(endpoint)
    client.execution_status("run")
    client.world_execution_status("123")
    client.claim_execution("run", {"frozen":"fixture"})
    client.finish_execution("run", {"cleanupConfirmed":True})
    assert [call.args[0] for call in endpoint.json.call_args_list] == ["GET", "GET", "POST", "POST"]
    assert all(call.kwargs["max_bytes"] == 4*1024*1024+65536 for call in endpoint.json.call_args_list)
    assert endpoint.json.call_count == 4


def test_large_frozen_configuration_remains_admissible_without_expanding_algorithm_frame_limit():
    value = {"runId":"run", "configuration":{"nativeDirectory":"X"*(360*1024)}}
    with pytest.raises(ValueError, match="frame_too_large"):
        canonical_hash(value)
    digest = frozen_exam_hash(value)
    retained = {"runId":"run", "frozenSha256":digest, "status":"completed"}
    runtime = NS(start=Mock(return_value=retained), status=lambda:deepcopy(retained))
    factory = Mock(return_value=runtime)
    app = FastAPI()
    app.include_router(create_exam_router(factory, execution_key="fixture-deployment-key", enabled=True))
    client = TestClient(app)
    headers = {"x-aistar-execution-key":"fixture-deployment-key"}
    for _ in range(2):
        assert client.post("/api/engine/exam/runs/run/start", json=value, headers=headers).json() == retained
    assert factory.call_count == runtime.start.call_count == 1
    with pytest.raises(ValueError, match="configuration budget"):
        frozen_exam_hash({"runId":"run", "tooLarge":"X"*(4*1024*1024)})


@pytest.mark.parametrize("operation", ["claim", "legacy", "reserve", "queued"])
def test_slow_external_admission_cannot_hold_emergency_safety_lock(operation):
    entered, release, stopped = threading.Event(), threading.Event(), threading.Event()
    def guard(owner):
        entered.set()
        assert release.wait(5), "test must release the injected storage wait"
    gate = MutationGate(lambda: 123)
    queued = gate.reserve() if operation == "queued" else None
    gate._admission_guard = guard
    def ordinary():
        with pytest.raises(MutationDenied):
            if operation == "claim": gate.claim("new-run")
            elif operation == "reserve": gate.reserve()
            elif operation == "queued":
                with gate.queued(queued): pytest.fail("safety invalidated queue admission")
            else:
                with gate.legacy(): pytest.fail("safety invalidated legacy admission")
    def emergency():
        with gate.safety(123) as brake:
            assert brake
            stopped.set()
    with ThreadPoolExecutor(max_workers=2) as pool:
        work = pool.submit(ordinary)
        try:
            assert entered.wait(1)
            safety = pool.submit(emergency)
            assert stopped.wait(1), "emergency braking waited behind a remote admission RPC"
            safety.result(timeout=1)
        finally:
            release.set()
        work.result(timeout=2)


@pytest.mark.parametrize("cached_world", [None, 123, 987])
def test_bootstrap_guard_checks_fresh_native_world_and_refuses_cached_identity_changes(cached_world):
    tree = ast.parse((Path(__file__).parents[1]/"bootstrap.py").read_text(encoding="utf-8-sig"))
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_exam_durable_admission")
    client = NS(get_world=Mock(return_value=NS(id=123)))
    archive = NS(endpoint=NS(close=Mock()), world_execution_status=Mock(return_value={
        "contractVersion":"aw-hil.exam-world-execution-status/1", "worldId":"123",
        "blocked":False, "execution":None, "productionAccepted":False}))
    namespace = {"os":os, "state":NS(client=client, world=None if cached_world is None else NS(id=cached_world))}
    exec(compile(ast.Module(body=[function], type_ignores=[]), "isolated-bootstrap-admission", "exec"), namespace)
    with patch.dict(os.environ, {"AW_HIL_LOCAL_EXAM_REVISION":"fixture"}, clear=True), \
            patch.object(ExamArchiveClient, "from_environment", return_value=archive) as factory:
        if cached_world == 987:
            with pytest.raises(MutationDenied): namespace["_exam_durable_admission"](None)
            factory.assert_not_called()
        else:
            namespace["_exam_durable_admission"](None)
            archive.world_execution_status.assert_called_once_with("123")
            archive.endpoint.close.assert_called_once()
    client.get_world.assert_called_once()
