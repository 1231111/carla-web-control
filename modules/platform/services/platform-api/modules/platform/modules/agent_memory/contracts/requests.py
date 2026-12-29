"""Version 1 request contracts; principals and source verification are server-owned."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator


MemoryKind = Literal["working", "episodic", "semantic", "procedural"]
ScopeKind = Literal["user", "session", "task"]
Digest = Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9a-f]{64}$")]
Identifier = Annotated[str, StringConstraints(
    strict=True,
    pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
)]
Title = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=256)]
Content = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=16000)]
Revision = Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]


class StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    @model_validator(mode="before")
    @classmethod
    def postgres_text(cls, value):
        # PostgreSQL text/jsonb cannot persist NUL or invalid UTF-8. Reject at
        # the contract boundary rather than turn a client error into DB 503.
        def visit(current, depth=0):
            if depth > 32:
                raise ValueError("JSON 嵌套超过 32 层")
            if isinstance(current, str):
                try:
                    current.encode("utf-8")
                except UnicodeEncodeError:
                    raise ValueError("文本必须可编码为 UTF-8") from None
                if "\x00" in current:
                    raise ValueError("文本不能包含 NUL")
            elif isinstance(current, dict):
                for key, item in current.items():
                    if not isinstance(key, str):
                        raise ValueError("JSON 对象字段名须为字符串")
                    visit(key, depth + 1)
                    visit(item, depth + 1)
            elif isinstance(current, list):
                for item in current:
                    visit(item, depth + 1)
        visit(value)
        return value


def _bounded_json(value: dict) -> dict:
    try:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False,
                             separators=(",", ":")).encode("utf-8")
    except (ValueError, TypeError, RecursionError, UnicodeEncodeError):
        raise ValueError("须为有限、可编码的 JSON 对象") from None
    if len(encoded) > 16 * 1024:
        raise ValueError("JSON 对象超过 16 KiB")
    return value


def _content(value: str) -> str:
    try:
        if not value.strip() or len(value.encode("utf-8")) > 64 * 1024:
            raise ValueError()
    except (UnicodeEncodeError, ValueError):
        raise ValueError("记忆内容须非空且不超过 64 KiB UTF-8") from None
    return value


def _expiry(value):
    if value is None:
        return None
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00")) if type(value) is str else value
        if not isinstance(result, datetime) or result.tzinfo is None or result.utcoffset() is None:
            raise ValueError()
        return result.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        raise ValueError("expiresAt 必须是带时区的时间") from None


class SessionCreate(StrictRequest):
    title: Title

    @field_validator("title")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("title 不能为空白")
        return value


class TaskCreate(SessionCreate):
    pass


class Scope(StrictRequest):
    scope: ScopeKind
    sessionId: Identifier | None = None
    taskId: Identifier | None = None

    @model_validator(mode="after")
    def relationships(self):
        if self.scope == "user" and (self.sessionId is not None or self.taskId is not None):
            raise ValueError("user 作用域不接受 sessionId 或 taskId")
        if self.scope == "session" and (self.sessionId is None or self.taskId is not None):
            raise ValueError("session 作用域须仅提供 sessionId")
        if self.scope == "task" and (self.sessionId is None or self.taskId is None):
            raise ValueError("task 作用域须同时提供 sessionId 和 taskId")
        return self


class SourceRef(StrictRequest):
    """Unverified provenance; an input reference never proves a business fact."""

    entityType: Literal["user-message", "test-task", "run", "scenario-version", "algorithm-version",
                        "modeling-job", "project", "document"]
    entityId: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=128)]
    version: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=128)] | None = None
    sha256: Digest | None = None

    @field_validator("entityId", "version")
    @classmethod
    def bounded_reference(cls, value):
        if value is not None and (not value.strip() or any(ord(char) < 32 for char in value)):
            raise ValueError("来源标识不能为空白或包含控制字符")
        return value


class MemoryCreate(Scope):
    kind: MemoryKind
    content: Content
    status: Literal["candidate", "active"] = "candidate"
    sourceRefs: list[SourceRef] = Field(default_factory=list, max_length=16)
    expiresAt: datetime | None = None

    _validate_content = field_validator("content")(_content)
    _validate_expiry = field_validator("expiresAt", mode="before")(_expiry)


class MemoryUpdate(StrictRequest):
    expectedRevision: Revision
    content: Content
    sourceRefs: list[SourceRef] | None = Field(default=None, max_length=16)
    expiresAt: datetime | None = None

    _validate_content = field_validator("content")(_content)
    _validate_expiry = field_validator("expiresAt", mode="before")(_expiry)


class RevisionRequest(StrictRequest):
    expectedRevision: Revision


class SearchRequest(Scope):
    query: Annotated[str, StringConstraints(strict=True, max_length=256)] = ""
    includeParents: bool = False
    limit: Annotated[int, Field(strict=True, ge=1, le=100)] = 20
    offset: Annotated[int, Field(strict=True, ge=0, le=10000)] = 0
    kinds: list[MemoryKind] | None = Field(default=None, max_length=4)


class ContextCreate(StrictRequest):
    sessionId: Identifier
    taskId: Identifier | None = None
    query: Annotated[str, StringConstraints(strict=True, max_length=256)] = ""
    includeUser: bool = True
    includeSession: bool = True
    budgetChars: Annotated[int, Field(strict=True, ge=256, le=64000)] = 16000
    limit: Annotated[int, Field(strict=True, ge=1, le=50)] = 20


class ConflictResolve(RevisionRequest):
    choice: Literal["current", "proposed"]


class CheckpointPut(StrictRequest):
    expectedRevision: Annotated[int, Field(strict=True, ge=0, le=2**63 - 1)]
    eventCursor: Annotated[int, Field(strict=True, ge=0, le=2**63 - 1)]
    state: dict

    _validate_state = field_validator("state")(_bounded_json)


class OperationPrepare(StrictRequest):
    sessionId: Identifier
    taskId: Identifier | None = None
    tool: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=128)]
    payloadHash: Digest
    contextId: Identifier

    @field_validator("tool")
    @classmethod
    def tool_identifier(cls, value):
        if not value.strip() or any(ord(char) < 32 for char in value):
            raise ValueError("tool 不能为空白或包含控制字符")
        return value


class OperationFinish(RevisionRequest):
    outcome: Literal["confirmed", "failed", "unknown"]
    receipt: dict

    _validate_receipt = field_validator("receipt")(_bounded_json)
