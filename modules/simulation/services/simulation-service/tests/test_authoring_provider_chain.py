"""Actual coordinator/provider/backend integration with explicit SDK substitutes.

No running server, native asset, physical calibration or engine acceptance is
established by these deterministic protocol tests.
"""
import asyncio
from copy import deepcopy
from pathlib import Path
import json
import time
from types import SimpleNamespace as NS
from unittest.mock import patch
import uuid

import pytest

from application.runtime.authoring_run_contract_v1 import canonical_plan, plan_hash
from application.runtime.carla_runtime_provider import CarlaRuntimeProvider
from application.runtime.execution_service import ExecutionService
from application.runtime.mutation_gate import MutationGate
from tests.test_authoring_backend import Fixture
from tests.test_authoring_transaction import make_plan


@pytest.fixture
def anyio_backend():
    return "asyncio"


class Chain:
    def __init__(self, tmp_path, *, sensors=True):
        self.fixture = f = Fixture(sensors=sensors)
        self.native_world = f.initial
        # Separate native-world changes from the gateway's local adoption.
        f.client.get_world = lambda: self.native_world
        def generate(text):
            f.generate_calls += 1
            self.native_world = f.generated
            if f.unknown_generation:
                raise RuntimeError("isolated lost generation acknowledgement")
            return self.native_world
        f.client.generate_opendrive_world = generate
        f.gate = MutationGate(f.identity)
        f.backend.gate = f.gate
        f.backend._ticket = lambda: self.service.read_ticket()
        f.backend.capture_preparation_source()
        self.algorithm = {"params": {"runtime": "carla-pid-baseline/v1"},
                          "provenance": "explicit protocol substitute, not an AI or native controller"}
        f.binding["algorithmSnapshotHash"] = plan_hash(self.algorithm)
        f.payload["algorithmSnapshot"] = self.algorithm
        self.provider = CarlaRuntimeProvider(lambda: f.runtime, self.session, f.gate,
            lambda: self.service.read_ticket(), control_factory=lambda **kw: NS(**kw),
            baseline_factory=self.baseline, authoring_backend=f.backend)
        self.provider_errors = []
        execute = self.provider.execute
        def capture_error(**kwargs):
            try:
                return execute(**kwargs)
            except BaseException as error:
                self.provider_errors.append(repr(error))
                raise
        self.provider.execute = capture_error
        self.service = ExecutionService(self.session, self.provider, f.gate, enabled=True,
            owner_file=Path(tmp_path) / "execution-owner.json",
            read_preparation_session=f.backend.read_preparation_source,
            capture_preparation_source=f.backend.capture_preparation_source)
        admitted = self.service.lease({"requestId": str(uuid.uuid4()), "binding": f.binding, "ttl": 120.})
        assert admitted["status"] == "succeeded", admitted
        self.lease = admitted["lease"]
        self.service.stage_authoring_input(self.lease["leaseId"], self.lease["fence"], plan_hash(f.plan), "plan", canonical_plan(f.plan))
        from tests.test_opendrive_loads import MAP
        self.service.stage_authoring_input(self.lease["leaseId"], self.lease["fence"], f.plan["road"]["fileSha256"], "road", MAP)

    def session(self):
        f = self.fixture
        frame, seconds = f.runtime["world"].frame, f.runtime["world"].elapsed
        return {"connected": f.runtime["ego"] is not None, **f.identity(),
                "clock": {"frame": frame, "simulationTime": seconds, "ageMs": 0.},
                "capabilities": {"runLifecycle": True, "pause": True, "synchronousStep": True}}

    def baseline(self, world, ego, snapshot):
        def step():
            return {"control": {"throttle": 0., "brake": 1., "steer": 0.},
                    "observation": {"frame": world.frame, "simulationTime": world.elapsed},
                    "timing": {"totalMs": 0.}}
        return NS(step=step, close=lambda: None)

    def envelope(self, action, state):
        return {"commandId": str(uuid.uuid4()), "leaseId": self.lease["leaseId"], "fence": self.lease["fence"],
                "binding": self.fixture.binding, "action": action, "expectedState": state,
                "deadlineAt": time.time() + (90 if action == "initialize" else 30 if action == "stop" else 1.5),
                "payload": self.fixture.payload if action == "initialize" else {}}

    async def action(self, action, state):
        command = self.envelope(action, state)
        receipt = await self.service.command(command)
        assert receipt["status"] == "succeeded", (receipt, self.provider_errors)
        return command, receipt


@pytest.mark.anyio
async def test_formal_coordinator_provider_backend_one_clock_and_exact_replay(tmp_path):
    chain = Chain(tmp_path)
    command, receipt = await chain.action("initialize", "LEASED")
    assert len(receipt["result"]["sourceHandoffs"]) == 4
    assert receipt["result"]["authoringPreparation"]["productionAccepted"] is False
    f = chain.fixture
    assert chain.service.status()["lease"]["binding"] == f.binding
    assert chain.service.status()["lease"]["runtimeIdentity"] == f.identity()
    ready_status = chain.service.status()
    count = len(f.generated.writes)
    replay = await chain.service.command(command)
    assert replay["replayed"] is True and len(f.generated.writes) == count and f.generate_calls == 1
    await chain.action("start", "READY")
    _, advanced = await chain.action("advance", "RUNNING")
    assert advanced["result"]["authoringFrame"]["step"] == 1
    clock = advanced["result"]["frame"], advanced["result"]["simulationTime"]
    stop, cleaned = await chain.action("stop", "RUNNING")
    assert (cleaned["result"]["frame"], cleaned["result"]["simulationTime"]) == clock
    assert cleaned["result"]["authoringCleanup"]["cleanupConfirmed"] is True
    assert cleaned["result"]["runtimeIdentity"]["source"]["egoId"] is None
    wire = {"fixture": "SDK protocol substitutes; not native CARLA or physical acceptance",
            "plan": f.plan, "initializeCommand": command, "initializeReceipt": receipt,
            "readyStatus": ready_status, "advanceReceipt": advanced,
            "stopCommand": stop, "stopReceipt": cleaned, "stopStatus": chain.service.status()}
    evidence = tmp_path / "formal-chain-interoperability.json"
    evidence.write_text(json.dumps(wire, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2), encoding="utf-8")
    print("Interoperability fixture: " + str(evidence))
    assert f.generated.registry == {} and f.generated.get_settings().synchronous_mode is False
    count = len(f.generated.writes)
    assert (await chain.service.command(stop))["replayed"] is True
    assert len(f.generated.writes) == count
    released = chain.service.release({"requestId": str(uuid.uuid4()), "leaseId": chain.lease["leaseId"], "fence": chain.lease["fence"]})
    assert released["status"] == "succeeded", released
    assert chain.service._authoring_inputs is None and f.gate.snapshot()["owned"] is False


@pytest.mark.anyio
async def test_formal_chain_known_partial_failure_can_only_abort_owned_objects(tmp_path):
    chain = Chain(tmp_path)
    chain.fixture.fail_registration = True
    failed = await chain.service.command(chain.envelope("initialize", "LEASED"))
    assert failed["status"] == "unknown", failed
    assert chain.service.status()["lease"]["phase"] == "UNKNOWN"
    assert chain.fixture.gate.snapshot()["owned"] is True
    _, cleaned = await chain.action("stop", "UNKNOWN")
    assert cleaned["result"]["authoringCleanup"]["cleanupConfirmed"] is True
    assert chain.fixture.generate_calls == 1 and chain.fixture.generated.registry == {}


@pytest.mark.anyio
async def test_formal_chain_unknown_generation_retains_ownership_and_never_retries(tmp_path):
    chain = Chain(tmp_path)
    chain.fixture.unknown_generation = True
    command = chain.envelope("initialize", "LEASED")
    failed = await chain.service.command(command)
    assert failed["status"] == "unknown", failed
    assert (await chain.service.command(command))["status"] == "unknown"
    assert chain.fixture.generate_calls == 1 and chain.fixture.gate.snapshot()["owned"] is True
    released = chain.service.release({"requestId": str(uuid.uuid4()), "leaseId": chain.lease["leaseId"], "fence": chain.lease["fence"]})
    assert released["status"] == "rejected"


@pytest.mark.anyio
async def test_formal_chain_pure_payload_rejection_releases_without_native_cleanup(tmp_path):
    chain = Chain(tmp_path)
    command = chain.envelope("initialize", "LEASED")
    command["payload"] = {**command["payload"], "planHash": "0" * 64}
    rejected = await chain.service.command(command)
    assert rejected["status"] == "rejected", rejected
    assert chain.provider.has_authoring_custody is False
    assert chain.fixture.generate_calls == 0 and chain.fixture.initial.writes == []
    replay = await chain.service.command(command)
    assert replay["status"] == "rejected" and replay["replayed"] is True
    released = chain.service.release({"requestId": str(uuid.uuid4()), "leaseId": chain.lease["leaseId"], "fence": chain.lease["fence"]})
    assert released["status"] == "succeeded", released
    assert chain.fixture.gate.snapshot()["owned"] is False


@pytest.mark.anyio
async def test_zero_friction_uses_explicit_native_range_and_preserves_original_restore(tmp_path):
    plan = make_plan()
    resource = plan["dynamics"][0]
    resource["config"]["nativePhysics"]["params"]["wheels"] = [
        {"position": position, "frictionMultiplier": 0.} for position in ("FL", "FR", "RL", "RR")]
    resource["configSha256"] = plan_hash(resource["config"])
    with patch("tests.test_authoring_backend.make_plan", return_value=plan):
        chain = Chain(tmp_path)
    command, receipt = await chain.action("initialize", "LEASED")
    mu = receipt["result"]["authoringPreparation"]["roadMu"]["actors"][0]
    assert mu["baselineFriction"] == mu["targetFriction"] == mu["readbackFriction"] == [0.] * 4
    ready_status = chain.service.status()
    stop, cleaned = await chain.action("stop", "READY")
    assert cleaned["result"]["authoringCleanup"]["dynamicsRestored"] is True
    wire = {"fixture": "Explicit zero native-range protocol fixture, not a physical grip claim",
            "plan": chain.fixture.plan, "initializeCommand": command, "initializeReceipt": receipt,
            "readyStatus": ready_status, "stopCommand": stop, "stopReceipt": cleaned, "stopStatus": chain.service.status()}
    evidence = tmp_path / "zero-friction-interoperability.json"
    evidence.write_text(json.dumps(wire, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2), encoding="utf-8")
    print("Zero interoperability fixture: " + str(evidence))
