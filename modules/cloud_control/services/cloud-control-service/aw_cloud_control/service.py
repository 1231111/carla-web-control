"""Sequential four-car group transaction processing and restart replay."""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
import threading
import time

from fastapi import HTTPException

from .journal import Journal
from .policy import cooperative_commands, validate_state
from .protocol import Settings, VUTS, check, digest, validate_plan, verify_batch


@dataclass
class Group:
    step: int = 0
    frame: int | None = None
    sim_ms: int | None = None
    plan: dict | None = None
    last_batch: dict = field(default_factory=dict)
    trusted: dict = field(default_factory=dict)
    last_schedule: dict = field(default_factory=dict)
    last_ack: dict = field(default_factory=dict)
    invalid: list = field(default_factory=list)
    alerts: list = field(default_factory=list)
    deadline: int | None = None
    retries: int = 0
    last_seen: int = 0
    counts: Counter = field(default_factory=Counter)
    audit_hash: str = ""

    def replay(self, event, signature):
        name = event["event"]
        self.counts[name] += 1
        self.audit_hash = signature
        if name == "inject":
            self.plan = event["plan"]
        elif name == "schedule":
            self.last_schedule = event
            self.last_batch = event["authenticated"]
            self.last_ack = {}
            self.step += 1
            self.frame = event["frame"]
            self.sim_ms = event["reply"]["timestampMs"]
            self.invalid = event["invalid"]
            self.alerts = event["reply"]["alerts"]
            self.last_seen = event["wallMs"]
            self.retries = 0
            self.deadline = event["deadlineMs"]
            self.plan = None
            self.trusted.update({v: b for v, b in self.last_batch.items() if v not in self.invalid})
        elif name == "retry":
            self.retries += 1
        elif name == "ack":
            self.last_ack = event
            self.deadline = None
            self.alerts = self.alerts + event["alerts"]
        elif name == "timeout":
            self.deadline = None
            self.alerts = self.alerts + ["ack_timeout"]
        elif name == "rejected":
            if event["reason"] not in self.alerts:
                self.alerts = self.alerts + [event["reason"]]
        else:
            raise ValueError("invalid journal event")


class ControlService:
    def __init__(self, settings: Settings, clock=lambda: time.time_ns() // 1_000_000):
        self.settings = settings
        self.clock = clock
        self.journal = Journal(settings)
        self.groups: dict[str, Group] = {}
        self.pending: set[str] = set()
        self.lock = threading.RLock()
        self.ready = False

    @contextmanager
    def running(self):
        self.groups.clear()
        self.pending.clear()
        self.journal = Journal(self.settings)
        with self.journal.open(self._apply):
            self.expire()
            self.ready = True
            try:
                yield self
            finally:
                with self.lock:
                    self.ready = False

    def _apply(self, event, signature):
        run = event["runId"]
        group = self.groups.setdefault(run, Group())
        group.replay(event, signature)
        if group.deadline is None:
            self.pending.discard(run)
        else:
            self.pending.add(run)

    def _commit(self, event):
        try:
            self._apply(event, self.journal.append(event))
        except Exception:
            self.journal.failed = True
            raise

    def expire(self):
        with self.lock:
            now = self.clock()
            for run in tuple(self.pending):
                group = self.groups[run]
                if now >= group.deadline or now < group.last_seen:
                    self._commit({"runId": run, "event": "timeout", "wallMs": now,
                                  "frame": group.frame, "deadlineMs": group.deadline})
            return now

    def execute(self, run, operation, body=None):
        # Verify signatures before serializing commits. Failed payloads never enter the state estimate.
        try:
            if operation == "inject":
                validate_plan(body)
            elif operation in ("schedule", "ack"):
                verified = verify_batch(self.settings, run, operation, body)
            with self.lock:
                check(self.ready and not self.journal.failed, "audit_unavailable", 503)
                now = self.expire()
                group = self.groups.get(run)
                if operation == "query":
                    check(group is not None, "unknown_run", 404)
                    return self._query(run, group, now)
                frame = body["frame"]
                event = {"runId": run, "event": operation, "wallMs": now, "frame": frame}
                if operation == "inject":
                    check(self.settings.mode == "isolated", "injection_disabled", 403)
                    check(group and group.frame is not None and group.deadline is None
                          and frame == group.frame + 1 and body["step"] == group.step + 1,
                          "invalid_injection_slot", 409)
                    if group.plan is None:
                        self._commit(event | {"plan": body})
                    else:
                        check(group.plan == body, "injection_conflict", 409)
                    return {"runId": run, "frame": frame, "accepted": True}
                event["requestHash"] = digest(body)
                if operation == "schedule":
                    return self._schedule(group or Group(), event, body, verified)
                check(group is not None, "unknown_run", 404)
                return self._ack(group, event, verified)
        except HTTPException as error:
            with self.lock:
                if self.ready and not self.journal.failed and operation != "query" and run in self.groups:
                    self._commit({"runId": run, "event": "rejected", "wallMs": self.clock(),
                                  "operation": operation, "reason": error.detail})
            raise

    def _schedule(self, group, event, body, authenticated):
        run, frame, sim_ms = event["runId"], event["frame"], body["timestampMs"]
        if frame == group.frame:
            check(group.last_schedule["requestHash"] == event["requestHash"], "schedule_conflict", 409)
            check(group.deadline is not None, "schedule_closed", 409)
            check(group.retries < 2, "retry_limit", 409)
            self._commit(event | {"event": "retry"})
            return group.last_schedule["reply"]
        check(group.deadline is None, "ack_required", 409)
        if group.frame is not None:
            check(frame == group.frame + 1, "nonconsecutive_frame", 409)
            check(49 <= sim_ms - group.sim_ms <= 51, "simulation_time_jump", 409)
        step = group.step + 1
        batch = dict(authenticated)
        injection = None
        if group.plan:
            check(self.settings.mode == "isolated" and group.plan["frame"] == frame
                  and group.plan["step"] == step, "plan_mismatch", 409)
            from .isolated import altered_bsm
            injection = altered_bsm(group.plan, authenticated, group.last_batch)
            batch[injection["vutId"]] = injection["after"]
        alerts, invalid = validate_state(batch, group.trusted, step, frame, sim_ms)
        if injection:
            invalid.add(injection["vutId"])
            alerts.append(f"{injection['vutId']}.isolated_{injection['kind']}")
        if "ack_timeout" in group.alerts or any(a.endswith(".not_applied") for a in group.alerts):
            alerts.append("ack_recovery_stop")
        commands = cooperative_commands(run, frame, batch, alerts)
        reply = {"runId": run, "frame": frame, "timestampMs": sim_ms, "commands": commands,
                 "alerts": alerts, "status": "degraded" if alerts else "normal", "injection": injection}
        self._commit(event | {"authenticated": authenticated, "reply": reply, "invalid": sorted(invalid),
                              "deadlineMs": event["wallMs"] + self.settings.ack_timeout_ms,
                              "recovered": bool(group.alerts and not alerts)})
        return reply

    def _ack(self, group, event, verified):
        check(group.frame == event["frame"], "ack_frame_mismatch", 409)
        if group.last_ack:
            check(event["requestHash"] == group.last_ack["requestHash"], "ack_conflict", 409)
            return group.last_ack["reply"]
        check(group.deadline is not None, "ack_expired", 409)
        alerts, errors = [], {}
        for command in group.last_schedule["reply"]["commands"]:
            vut = command["vutId"]
            ack = verified[vut]
            check(ack["commandId"] == command["commandId"] and ack["frame"] == group.frame,
                  "ack_command_mismatch", 409)
            if not ack["applied"]:
                alerts.append(vut + ".not_applied")
            errors[vut] = ack["speedMps"] - command["targetSpeedMps"]
        reply = {"runId": event["runId"], "frame": event["frame"],
                 "accepted": True, "acks": list(verified.values())}
        self._commit(event | {"reply": reply, "alerts": alerts, "speedErrorMps": errors,
                              "ackLatencyMs": event["wallMs"] - group.last_seen})
        return reply

    def _query(self, run, group, now):
        online = (0 <= now - group.last_seen < self.settings.ack_timeout_ms
                  and "ack_timeout" not in group.alerts)
        vuts = []
        for v in VUTS:
            vuts.append({"vutId": v, "online": online and v not in group.invalid,
                         "isolated": v in group.invalid, "lastTrustedBsm": group.trusted.get(v)})
        return {**self.journal.context, "runId": run, "frame": group.frame, "step": group.step,
                "timestampMs": group.sim_ms, "vuts": vuts,
                "status": "degraded" if group.alerts else "normal", "alerts": group.alerts,
                "commands": group.last_schedule["reply"]["commands"],
                "acks": group.last_ack.get("reply", {}).get("acks", []),
                "speedErrorMps": group.last_ack.get("speedErrorMps"),
                "ackLatencyMs": group.last_ack.get("ackLatencyMs"), "pendingAck": group.deadline is not None,
                "events": dict(group.counts), "auditHash": group.audit_hash}
