"""Planner/Executor integration contracts without an Agent implementation.

Memory content is untrusted input. An Executor must independently authorize
every tool action; a context snapshot or remembered permission is no authority.
"""
from __future__ import annotations

from typing import Any, Mapping, Protocol, TypedDict


class ContextSnapshot(TypedDict):
    id: str
    sessionId: str
    taskId: str | None
    memoryRevisions: list[dict[str, Any]]
    content: str
    sha256: str


class Planner(Protocol):
    def plan(self, context: ContextSnapshot) -> Mapping[str, Any]:
        """Return a plan; do not write memories or execute business actions."""
        ...


class Executor(Protocol):
    def execute(self, step: Mapping[str, Any], context: ContextSnapshot) -> Mapping[str, Any]:
        """Return an observable receipt after current authorization checks."""
        ...


# Explicit names for adapters that distinguish contracts from implementations.
PlannerPort = Planner
ExecutorPort = Executor
