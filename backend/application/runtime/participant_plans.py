"""Run bounded traffic batches and pedestrian scripts on the existing CARLA world."""
from __future__ import annotations

from dataclasses import dataclass, field
import logging
import math
import threading
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .mutation_gate import MutationDenied

log = logging.getLogger(__name__)


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class ParticipantSource(StrictInput):
    worldId: str = Field(pattern=r"^(0|[1-9][0-9]{0,19})$")
    egoId: int = Field(strict=True, ge=0)
    cameraId: int | None = Field(strict=True, ge=0)


class GatewayBinding(StrictInput):
    gatewayId: UUID
    source: ParticipantSource


class Traffic(StrictInput):
    kind: Literal["traffic"]
    count: int = Field(strict=True, ge=1, le=20)
    distanceM: float = Field(strict=True, ge=5, le=150)
    spacingM: float = Field(strict=True, ge=3, le=30)
    speedKmh: float = Field(strict=True, ge=1, le=60)
    blueprint: str = Field(max_length=128, pattern=r"^vehicle\.[A-Za-z0-9_.-]+$")


class WalkStep(StrictInput):
    durationS: float = Field(strict=True, ge=0.2, le=60)
    speedMps: float = Field(strict=True, ge=0, le=4)
    headingDeg: float = Field(strict=True, ge=-180, le=180)


class Pedestrians(StrictInput):
    kind: Literal["pedestrians"]
    count: int = Field(strict=True, ge=1, le=12)
    distanceM: float = Field(strict=True, ge=5, le=150)
    spacingM: float = Field(strict=True, ge=1, le=20)
    lateralM: float = Field(strict=True, ge=-15, le=15)
    blueprint: str = Field(max_length=128, pattern=r"^walker\.pedestrian\.[A-Za-z0-9_-]+$")
    steps: list[WalkStep] = Field(min_length=1, max_length=12)


class ApplyParticipants(StrictInput):
    requestId: UUID
    expectedGateway: GatewayBinding
    plan: Annotated[Traffic | Pedestrians, Field(discriminator="kind")]


class StopParticipants(StrictInput):
    requestId: UUID
    expectedGateway: GatewayBinding
    planId: UUID


@dataclass
class Batch:
    command: ApplyParticipants
    world: object
    ego: object
    source_token: object
    actors: list = field(default_factory=list)
    state: str = "running"
    spawned: int = 0
    step: int | None = None
    start: float = 0.
    last_time: float | None = None
    yaw: float = 0.
    traffic_manager: object | None = None
    error: str | None = None
    last_request: str = ""

    def row(self):
        key = str(self.command.requestId)
        return dict(planId=key, requestId=key, lastRequestId=self.last_request,
                    kind=self.command.plan.kind, requested=self.command.plan.count, spawned=self.spawned,
                    actorIds=[a.id for a in self.actors], state=self.state, stepIndex=self.step, error=self.error)


def _deny(message):
    raise MutationDenied("participant_conflict", message)


class ParticipantPlans:
    def __init__(self, gate, gateway_id, runtime, native, *, existing_traffic_manager=None, background=True):
        self.gate, self.gateway_id, self.runtime, self.native = gate, gateway_id, runtime, native
        self._existing_traffic_manager = existing_traffic_manager
        self.lock = threading.RLock()
        self.batches: dict[str, Batch] = {}
        self.receipts = {}
        self._background = background
        self._thread = None
        self._closing = threading.Event()

    def _identity(self):
        world, ego, camera = self.runtime()
        return {"worldId": str(world.id) if world is not None else None,
                "egoId": getattr(ego, "id", None), "cameraId": getattr(camera, "id", None)}

    def _match(self, expected):
        if str(expected.gatewayId) != self.gateway_id or expected.source.model_dump() != self._identity():
            _deny("网关、世界或自车已变化，请重新核验当前会话")

    def status(self):
        if not self.lock.acquire(timeout=.2):
            raise MutationDenied("mutation_busy", "参与者操作仍在处理中，请稍后读取回执")
        try:
            source = self._identity()
            rows = []
            token = self.gate.source()
            for batch in self.batches.values():
                row = batch.row()
                if batch.command.expectedGateway.source.model_dump() != source or batch.source_token != token:
                    row.update(state="source_changed", error="此回执属于之前的会话；当前来源不能控制该批参与者")
                rows.append(row)
            return dict(ok=True, gatewayId=self.gateway_id, source=source, plans=rows,
                        capabilities=dict(traffic=True, pedestrians=True))
        finally:
            self.lock.release()

    def blueprints(self):
        """Blueprint ids the current world actually offers, for pre-filling exact ids.

        Read-only: the panel uses it to pick a default that exists on this engine
        build instead of shipping a hard-coded 0.9.x id.
        """
        world = self.runtime()[0]
        if world is None:
            return dict(ok=True, vehicle=[], pedestrian=[])
        library = world.get_blueprint_library()
        return dict(ok=True,
                    vehicle=sorted(item.id for item in library.filter("vehicle.*")),
                    pedestrian=sorted(item.id for item in library.filter("walker.pedestrian.*")))

    def _response(self, key):
        return dict(self.status(), planId=key)

    def _known(self, command):
        entry = self.receipts.get(str(command.requestId))
        if entry is None:
            return None
        original, plan_id = entry
        if original != command:
            _deny("请求编号已用于不同的参与者操作")
        return self._response(plan_id)

    def _guard(self, batch, check):
        check()
        world, ego, _ = self.runtime()
        if world is not batch.world or ego is not batch.ego or self.gate.source() != batch.source_token:
            _deny("参与者所属世界或自车来源已变化")

    def apply(self, command):
        key = str(command.requestId)
        with self.lock:
            self._match(command.expectedGateway)
            known = self._known(command)
            if known is not None:
                return known
            if self._closing.is_set() or len(self.batches) >= 100 or len(self.receipts) >= 400:
                _deny("网关正在关闭或参与者历史已满")
            if sum(bool(batch.actors) and batch.world is self.runtime()[0] for batch in self.batches.values()) >= 4:
                _deny("当前世界最多同时保留四批参与者，请先移除已完成的批次")
            with self.gate.legacy() as ticket:
                self._match(command.expectedGateway)
                world, ego, _ = self.runtime()
                if world is None or ego is None:
                    _deny("当前世界或自车不可用")
                batch = Batch(command, world, ego, self.gate.source(), last_request=key)
                check = lambda: self._guard(batch, lambda: self.gate.check_legacy(ticket))
                self.batches[key] = batch
                self.receipts[key] = (command, key)
                try:
                    self.native.spawn(batch, check)
                    if isinstance(command.plan, Pedestrians):
                        batch.start = self._time(world)
                        self._walk(batch, batch.start, check)
                        self._start_worker()
                except Exception as exc:
                    batch.state, batch.error = "failed", str(exc)
                    self._remove(batch, check)
                return self._response(key)

    @staticmethod
    def _time(world):
        value = world.get_snapshot().timestamp.elapsed_seconds
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            _deny("未取得有效的 CARLA 仿真时间")
        return value

    def _remove(self, batch, guard):
        failures = []
        for actor in list(batch.actors):
            try:
                guard()
                if actor.is_alive and actor.destroy() is not True:
                    raise RuntimeError("引擎未确认移除")
                batch.actors.remove(actor)
            except Exception as exc:
                failures.append(f"{actor.id}: {exc}")
        if failures:
            batch.state = "failed"
            batch.error = ((batch.error + "；") if batch.error else "") + "仍待移除 " + "，".join(failures)

    def stop(self, command):
        key, request = str(command.planId), str(command.requestId)
        with self.lock:
            self._match(command.expectedGateway)
            known = self._known(command)
            if known is not None:
                return known
            batch = self.batches.get(key)
            if batch is None or batch.command.expectedGateway != command.expectedGateway:
                _deny("当前来源没有这个参与者批次")
            if len(self.receipts) >= 400 and not batch.actors:
                _deny("回执历史已满，本批已经清理")
            if batch.state == "stopped" and not batch.actors:
                batch.last_request = request
                self.receipts[request] = (command, key)
                return self._response(key)
            with self.gate.legacy(allow_safety=True) as ticket:
                guard = lambda: self._guard(batch, lambda: self.gate.check_legacy(ticket))
                guard()
                self.receipts[request] = (command, key)
                batch.last_request, batch.error = request, None
                self._remove(batch, guard)
                if not batch.actors:
                    batch.state = "stopped"
                return self._response(key)

    def _walk(self, batch, now, guard):
        plan = batch.command.plan
        elapsed = now - batch.start
        if elapsed < -1e-6 or batch.last_time is not None and now < batch.last_time - 1e-6:
            _deny("CARLA 仿真时间已回退")
        batch.last_time = now
        end = 0.
        index = len(plan.steps)
        for i, step in enumerate(plan.steps):
            end += step.durationS
            if elapsed < end - 1e-7:
                index = i
                break
        if index == batch.step:
            return
        step = plan.steps[index] if index < len(plan.steps) else None
        for actor in batch.actors:
            guard()
            self.native.walk(actor, batch.yaw, step)
        batch.step = index if step is not None else None
        if step is None:
            batch.state = "completed"

    def _advance(self, batch, now, guard):
        try:
            guard()
            self._walk(batch, now, guard)
        except Exception as exc:
            batch.state, batch.error = "failed", str(exc)
            self._remove(batch, guard)
            raise

    def before_owned_tick(self, world, now, guard):
        # Called by the existing lease owner immediately before its only tick.
        with self.lock:
            for batch in self._walkers():
                if batch.world is world:
                    self._advance(batch, now, lambda: self._guard(batch, guard))

    def traffic_clock(self, world, synchronous, guard):
        # Legacy autopilot and traffic batches can share the gateway-owned TM.
        with self.lock:
            managers = {}
            for batch in self.batches.values():
                if batch.world is world and batch.actors and batch.traffic_manager is not None:
                    managers[id(batch.traffic_manager)] = batch
            for batch in managers.values():
                self._guard(batch, guard)
                batch.traffic_manager.set_synchronous_mode(synchronous)
            if self._existing_traffic_manager is not None and self.runtime()[0] is world:
                guard()
                manager = self._existing_traffic_manager()
                if manager is not None and id(manager) not in managers:
                    guard()
                    manager.set_synchronous_mode(synchronous)

    def _walkers(self):
        return [b for b in self.batches.values() if b.state == "running" and isinstance(b.command.plan, Pedestrians)]

    def _start_worker(self):
        if self._background and (self._thread is None or not self._thread.is_alive()):
            self._thread = threading.Thread(target=self._observe, name="carla-pedestrian-scripts", daemon=True)
            self._thread.start()

    def _observe(self):
        # Poll actual simulation time. No browser timer, world.tick or synthetic clock.
        while not self._closing.wait(.05):
            with self.lock:
                walkers = self._walkers()
                if not walkers:
                    self._thread = None
                    return
                if self.gate.snapshot()["owned"]:
                    continue
                for batch in walkers:
                    try:
                        with self.gate.legacy() as ticket:
                            check = lambda: self._guard(batch, lambda: self.gate.check_legacy(ticket))
                            check()
                            self._advance(batch, self._time(batch.world), check)
                    except MutationDenied as exc:
                        if exc.code == "mutation_busy":
                            continue
                        batch.state, batch.error = "failed", str(exc)
                        if exc.code == "safety_latched":
                            try:
                                with self.gate.legacy(allow_safety=True) as ticket:
                                    self._remove(batch, lambda: self._guard(batch, lambda: self.gate.check_legacy(ticket)))
                            except MutationDenied:
                                log.warning("Safety cleanup awaits confirmed world ownership")
                    except Exception as exc:
                        batch.state, batch.error = "failed", str(exc)
                        log.warning("Pedestrian script stopped: %s", exc)
                        try:
                            with self.gate.legacy(allow_safety=True) as ticket:
                                self._remove(batch, lambda: self._guard(batch, lambda: self.gate.check_legacy(ticket)))
                        except MutationDenied:
                            log.warning("Pedestrian cleanup awaits confirmed world ownership")

    def close(self):
        self._closing.set()
        with self.lock:
            for batch in self.batches.values():
                if batch.actors and self.runtime()[0] is batch.world:
                    try:
                        with self.gate.legacy(allow_safety=True) as ticket:
                            self._remove(batch, lambda: self._guard(batch, lambda: self.gate.check_legacy(ticket)))
                    except MutationDenied as exc:
                        log.warning("Participant cleanup requires current world ownership: %s", exc)
