from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EventRecord:
    event_type: str
    message: str
    timestamp_ms: int


@dataclass(frozen=True)
class TestResult:
    task_id: str
    passed: bool
    events: tuple[EventRecord, ...] = ()


