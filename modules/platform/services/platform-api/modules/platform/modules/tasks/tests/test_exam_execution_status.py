"""Durable status fallback is read-only, owner-gated and never infers liveness."""
from copy import deepcopy
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from modules.platform.modules.tasks.api.exam import build_exam_router
from modules.platform.modules.tasks.domain import exam_archive_reader as reader
from modules.platform.modules.tasks.domain.exam_tasks import ExamTasks
from modules.platform.modules.tasks.tests.test_exam_archive_reader import fixture as archive_fixture


EXECUTION_ID = "f231bd85-baf4-43ea-b825-84eaee5cd059"


def durable(status="recovery-required", *, claimed=True, released=False, frames=3):
    sealed = status in {"completed", "failed", "stopped", "blocked"}
    return {"contractVersion": "aw-hil.exam-execution-status/1", "runId": "run",
        "executionId": EXECUTION_ID if claimed else None, "worldId": "123" if claimed or frames else None,
        "frozenSha256": "a" * 64, "status": status, "reason": "fixture gateway unavailable",
        "frames": frames, "lastFrameId": 100 if frames else None,
        "requiresReconciliation": (claimed and not released) if sealed else status == "recovery-required",
        "sealSha256": "b" * 64 if sealed else None,
        "result": {"runId": "run", "status": status, "reason": "actual sealed reason", "cleanup": {"confirmed": released}}
                  if sealed else None,
        "released": released, "productionAccepted": False}


@pytest.mark.parametrize("value", [
    durable(), durable(claimed=False, frames=0), durable("frozen-not-started", claimed=False, frames=0),
    durable("completed"), durable("failed", released=True), durable("stopped", claimed=False),
    durable("blocked", released=True, frames=0),
])
def test_read_execution_preserves_durable_result_and_reconciliation_with_finite_read(value):
    port = Mock(json=Mock(return_value=deepcopy(value)))
    assert reader.read_execution(port, "run") == value
    port.json.assert_called_once_with("GET", "/internal/v1/exam/runs/run/execution", timeout=30,
                                      max_bytes=4 * 1024 * 1024 + 64 * 1024)


@pytest.mark.parametrize("change", [
    lambda v: v.update(contractVersion="aw-hil.exam-execution-status/0"),
    lambda v: v.update(runId="other"), lambda v: v.update(productionAccepted=True),
    lambda v: v.update(status="running"), lambda v: v.update(status="preparing"),
    lambda v: v.update(status=[]), lambda v: v.update(frames=True), lambda v: v.update(frames=-1),
    lambda v: v.update(frames=100001), lambda v: v.update(lastFrameId=None),
    lambda v: v.update(lastFrameId=True), lambda v: v.update(lastFrameId=2**53),
    lambda v: v.update(frames=0), lambda v: v.update(lastFrameId=1),
    lambda v: v.update(executionId="not-a-uuid"), lambda v: v.update(worldId=123),
    lambda v: v.update(worldId="unknown"), lambda v: v.update(worldId=None),
    lambda v: v.update(frozenSha256="z" * 64), lambda v: v.update(requiresReconciliation=False),
    lambda v: v.update(requiresReconciliation=1), lambda v: v.update(released=True),
    lambda v: v.update(result={"runId": "run", "status": "completed"}),
    lambda v: v.update(sealSha256="b" * 64), lambda v: v.update(reason={}),
    lambda v: v.update(unknownField=True), lambda v: v.pop("released"),
])
def test_read_execution_rejects_corrupt_identity_bounds_or_false_liveness(change):
    value = durable(); change(value)
    with pytest.raises(ValueError):
        reader.read_execution(Mock(json=Mock(return_value=value)), "run")


@pytest.mark.parametrize("change", [
    lambda v: v.update(sealSha256=None), lambda v: v["result"].update(runId="other"),
    lambda v: v["result"].update(status="running"), lambda v: v["result"].update(productionAccepted=True),
    lambda v: v.update(requiresReconciliation=False), lambda v: v.update(result=None),
    lambda v: v.update(executionId=None, released=True),
])
def test_read_execution_rejects_unsealed_or_inconsistent_terminal_claims(change):
    value = durable("completed"); change(value)
    with pytest.raises(ValueError):
        reader.read_execution(Mock(json=Mock(return_value=value)), "run")


def test_read_execution_rejects_oversize_even_if_adapter_does_not_enforce_bound():
    value = durable("failed")
    value["result"]["reason"] = "x" * reader.MAX_EXECUTION_BYTES
    with pytest.raises(ValueError):
        reader.read_execution(Mock(json=Mock(return_value=value)), "run")


def test_read_execution_validates_requested_id_before_network():
    port = Mock()
    with pytest.raises(ValueError): reader.read_execution(port, "../other")
    port.json.assert_not_called()


class GatewayOffline(Exception):
    pass


def status_client(tmp_path, actor, port):
    store = ExamTasks(tmp_path / "exam")
    store._publish("runs", "run", {"id": "run", "ownerId": "owner"})
    gateway = NS(exam_request=AsyncMock(side_effect=GatewayOffline("gateway disconnected")))
    runtime = NS(principal_from_request=lambda *_: actor, users={}, management_store=NS(base_dir=tmp_path),
                 gateway_client=gateway, EngineGatewayError=GatewayOffline, ok=lambda value: {"code": 0, "data": value})
    app = FastAPI()
    app.include_router(build_exam_router(runtime, store=store, archive_endpoint=port))
    return TestClient(app), gateway


@pytest.mark.parametrize("actor,expected", [(None, 401), ({"id": "other", "role": "operator"}, 403)])
def test_status_checks_identity_and_owner_before_gateway_or_durable_read(tmp_path, actor, expected):
    port = Mock()
    client, gateway = status_client(tmp_path, actor, port)
    assert client.get("/api/v1/exam/runs/run").status_code == expected
    gateway.exam_request.assert_not_called(); port.json.assert_not_called()


def test_live_gateway_status_keeps_existing_path_and_does_not_read_archive(tmp_path):
    port = Mock(); client, gateway = status_client(tmp_path, {"id": "owner", "role": "operator"}, port)
    actual = {"runId": "run", "status": "running", "frames": 7}
    gateway.exam_request.side_effect = None; gateway.exam_request.return_value = actual
    response = client.get("/api/v1/exam/runs/run")
    assert response.status_code == 200 and response.json()["data"] == actual
    port.json.assert_not_called()


@pytest.mark.parametrize("value", [durable(), durable(claimed=False, frames=0), durable("completed"), durable("failed", released=True)])
def test_gateway_disconnect_returns_exact_durable_state_without_false_live_status(tmp_path, value):
    port = Mock(json=Mock(return_value=value))
    client, gateway = status_client(tmp_path, {"id": "owner", "role": "operator"}, port)
    response = client.get("/api/v1/exam/runs/run")
    assert response.status_code == 200 and response.json()["data"] == value
    assert port.json.call_count == 1
    assert port.json.call_args.args == ("GET", "/internal/v1/exam/runs/run/execution")
    gateway.exam_request.assert_awaited_once_with("GET", "run")


@pytest.mark.parametrize("error,expected", [(ConnectionError("archive offline"), 503), (TimeoutError("deadline"), 503)])
def test_durable_read_errors_do_not_retry_or_fall_back_to_old_seal(tmp_path, error, expected):
    port = Mock(json=Mock(side_effect=error))
    client, _ = status_client(tmp_path, {"id": "owner", "role": "operator"}, port)
    response = client.get("/api/v1/exam/runs/run")
    assert response.status_code == expected and "data" not in response.json()
    assert port.json.call_count == 1


def test_invalid_execution_response_is_rejected_without_sealed_fallback(tmp_path):
    value = durable(); value["status"] = "running"
    port = Mock(json=Mock(return_value=value))
    client, _ = status_client(tmp_path, {"id": "owner", "role": "operator"}, port)
    assert client.get("/api/v1/exam/runs/run").status_code == 422
    assert port.json.call_count == 1


def test_old_archive_404_capability_keeps_exact_verified_sealed_result(tmp_path):
    port, manifest, _, _ = archive_fixture()
    original = port.json.side_effect

    def response(method, path, **options):
        if path.endswith("/execution"): raise FileNotFoundError("old archive has no execution route")
        return original(method, path, **options)

    port.json.side_effect = response
    client, _ = status_client(tmp_path, {"id": "owner", "role": "operator"}, port)
    actual = client.get("/api/v1/exam/runs/run")
    assert actual.status_code == 200 and actual.json()["data"] == manifest["archive"]["result"]
    assert port.json.call_args_list[0].args[1].endswith("/execution")
    assert port.json.call_args_list[1].args[1].endswith("/archive/manifest")


def test_execution_404_without_old_seal_remains_missing_never_not_started_or_completed(tmp_path):
    port = Mock(json=Mock(side_effect=FileNotFoundError("no durable Run evidence")))
    client, _ = status_client(tmp_path, {"id": "owner", "role": "operator"}, port)
    response = client.get("/api/v1/exam/runs/run")
    assert response.status_code == 404 and "data" not in response.json()
    assert [call.args[1].rsplit("/", 1)[-1] for call in port.json.call_args_list] == ["execution", "manifest"]
