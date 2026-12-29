"""Request metadata copied into worker threads without shared mutable state."""
from contextvars import ContextVar


request_trace: ContextVar[str | None] = ContextVar("agent_memory_request_trace", default=None)
request_operation: ContextVar[str | None] = ContextVar("agent_memory_request_operation", default=None)
