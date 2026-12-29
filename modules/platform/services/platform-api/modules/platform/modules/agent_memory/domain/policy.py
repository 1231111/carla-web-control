"""Pure validation and context selection shared by memory adapters.

Database ownership is enforced by the repository. These helpers never infer a
principal, resolve source URLs, or authorize a business operation.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from typing import Any, Iterable, Mapping
import uuid

from .errors import MemoryError


CONTRACT_VERSION = "aw-hil.agent-memory/1"
KINDS = frozenset({"working", "episodic", "semantic", "procedural"})
SCOPES = frozenset({"user", "session", "task"})
TIERS = frozenset({"short", "medium", "long"})
STATUSES = frozenset({"candidate", "active", "superseded", "expired", "tombstoned", "disputed"})


def canonical_json(value: Any) -> bytes:
    """Serialize only finite JSON; the result is stable across key ordering."""
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                          separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, RecursionError, UnicodeEncodeError):
        raise MemoryError(422, "memory_contract_invalid", "内容必须是有限、可编码的 JSON") from None


def content_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


def require_uuid(value: Any, field: str = "id") -> str:
    """Require a canonical textual UUID, without accepting arbitrary paths."""
    try:
        if type(value) is not str or str(uuid.UUID(value)) != value:
            raise ValueError()
    except (ValueError, AttributeError, TypeError):
        raise MemoryError(422, "memory_contract_invalid", f"{field} 必须是规范 UUID") from None
    return value


def require_revision(value: Any) -> int:
    if type(value) is not int or not 1 <= value <= 2**63 - 1:
        raise MemoryError(428, "revision_required", "必须提供有效的 expectedRevision")
    return value


def validate_scope(scope: str, session_id: str | None, task_id: str | None) -> None:
    """Validate associations; actual owner/parent membership needs a DB check."""
    if scope not in SCOPES:
        raise MemoryError(422, "memory_contract_invalid", "记忆作用域无效")
    if scope == "user" and (session_id is not None or task_id is not None):
        raise MemoryError(422, "memory_contract_invalid", "用户记忆不能绑定会话或任务")
    if scope == "session" and (session_id is None or task_id is not None):
        raise MemoryError(422, "memory_contract_invalid", "会话记忆须仅绑定会话")
    if scope == "task" and (session_id is None or task_id is None):
        raise MemoryError(422, "memory_contract_invalid", "任务记忆须绑定会话和任务")
    if session_id is not None:
        require_uuid(session_id, "sessionId")
    if task_id is not None:
        require_uuid(task_id, "taskId")


def utc_datetime(value: datetime | str | None, *, field: str = "expiresAt") -> datetime | None:
    if value is None:
        return None
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00")) if type(value) is str else value
        if not isinstance(result, datetime) or result.tzinfo is None or result.utcoffset() is None:
            raise ValueError()
        return result.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        raise MemoryError(422, "memory_contract_invalid", f"{field} 必须包含时区") from None


def is_expired(expires_at: datetime | str | None, now: datetime | None = None) -> bool:
    expiry = utc_datetime(expires_at)
    current = utc_datetime(now or datetime.now(timezone.utc), field="now")
    return expiry is not None and expiry <= current


def filter_expired(rows: Iterable[Mapping[str, Any]], now: datetime | None = None) -> list[Mapping[str, Any]]:
    """Keep explicit active/candidate records within their validity window."""
    return [row for row in rows if row.get("status") in {"active", "candidate"}
            and not is_expired(row.get("expiresAt"), now)]


def bounded_context(rows: Iterable[Mapping[str, Any]], max_chars: int) -> tuple[list[dict], list[str]]:
    """Select whole entries within a character budget; never truncate a claim.

    This is deliberately a character budget, not an estimated model token
    count. A model adapter may supply its own tokenizer before execution.
    """
    if type(max_chars) is not int or not 1 <= max_chars <= 100_000:
        raise MemoryError(422, "memory_contract_invalid", "上下文字符预算须为1到100000")
    selected: list[dict] = []
    omitted: list[str] = []
    used = 0
    for row in rows:
        content = row.get("content", "")
        text = content if type(content) is str else canonical_json(content).decode("utf-8")
        identifier = str(row.get("id", ""))
        if used + len(text) > max_chars:
            omitted.append(identifier)
            continue
        selected.append(dict(row))
        used += len(text)
    return selected, omitted
