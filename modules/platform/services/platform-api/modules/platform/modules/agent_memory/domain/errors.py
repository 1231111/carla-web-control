"""Stable public errors without database details or credential payloads."""


class MemoryError(Exception):
    """An expected memory failure safe to translate at the HTTP boundary."""

    def __init__(self, status: int, reason: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.status = status
        self.reason = reason
        self.message = message
        self.details = details
