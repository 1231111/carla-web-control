"""Scoped execution principals. Never forward browser credentials to CARLA."""
from contextvars import ContextVar
import hashlib
import hmac
import json
import os
import re

from fastapi import HTTPException


principal = ContextVar("run_principal", default=None)
request_id = ContextVar("run_request_id", default=None)
_USER = re.compile(r"[A-Za-z0-9_.@-]{1,128}")
_BEARER = re.compile(r"Bearer ([A-Za-z0-9_-]{43,128})")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_RUN = "/api/v1/engine/run"
_TASK = "/api/v1/test-tasks"
_HEALTH = {"/api/v1/engine/status", _RUN + "/state"}
_EXIT = {"stop", "abort-stop-test", "release", "reconcile", "cancel"}


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("duplicate key")
    return data


def _policy():
    # This deployment setting contains digests only. Read it per management
    # request, never per simulator tick. Do not log malformed input.
    raw = os.environ.get("AW_HIL_RUN_IDENTITIES", "")
    try:
        if not raw or len(raw) > 65536:
            raise ValueError
        rows = json.loads(raw, object_pairs_hook=_unique)
        if not isinstance(rows, dict) or not rows:
            raise ValueError
        digests = set()
        for user, row in rows.items():
            if (not _USER.fullmatch(user) or not isinstance(row, dict)
                    or set(row) != {"sha256", "role"} or row["role"] not in ("operator", "viewer")
                    or not _DIGEST.fullmatch(row["sha256"]) or row["sha256"] in digests):
                raise ValueError
            digests.add(row["sha256"])
        return rows
    except (ValueError, TypeError, RecursionError):
        raise HTTPException(503, "run_identity_unavailable: 请检查运行身份配置，禁止匿名执行") from None


def authenticate(headers, users):
    ids, proofs = headers.getlist("x-aw-user"), headers.getlist("authorization")
    denied = HTTPException(401, "run_identity_invalid: 请在系统管理中选择用户并提供有效的运行凭据")
    if len(ids) != 1 or len(proofs) != 1 or not _USER.fullmatch(ids[0]):
        raise denied
    match = _BEARER.fullmatch(proofs[0])
    if not match:
        raise denied
    user_id = ids[0]
    policy = _policy().get(user_id)
    user = users.get(user_id)
    digest = hashlib.sha256(match[1].encode("ascii")).hexdigest()
    if (not hmac.compare_digest(digest, policy["sha256"] if policy else "0" * 64)
            or not policy or not user or user.get("role") not in ("viewer", "operator", "admin")
            or hmac.compare_digest(match[1].encode(), os.getenv("AW_HIL_CARLA_EXECUTION_KEY", "").encode())):
        raise denied
    # Neither the browser account selector nor an editable user role can
    # promote a viewer into an operator, even for a seeded administrator.
    role = "viewer" if "viewer" in (policy["role"], user["role"]) else "operator"
    return {"id": user_id, "role": role, "name": user.get("name", user_id)}


def released_terminal(record):
    if not record or record.get("state") not in ("COMPLETED", "FAILED", "STOPPED"):
        return False
    execution = record.get("gatewayExecution")
    return (not record.get("gatewayOutcomeUnknown") and isinstance(execution, dict)
            and execution.get("released") is True and not execution.get("recoveryOnly")
            and execution.get("lease") is None and execution.get("pending") is None)


def authorize(connection, users, record, session_resolver=None):
    if connection.scope["type"] != "http":
        return None
    # Use the matched template, not the raw URL or the client-supplied body.
    path = connection.scope["route"].path
    action = path.rsplit("/", 1)[-1]
    write = connection.scope["method"] != "GET" or action == "reconcile"
    if path in _HEALTH:
        if record is None:
            return None  # idle launcher probe, no Run data or authority
        if (path == "/api/v1/engine/status" and "authorization" not in connection.headers
                and "x-aw-user" not in connection.headers and released_terminal(record)):
            return None  # endpoint projects only the terminal state for ego restore
    elif not (path == _RUN or path.startswith(_RUN + "/")
              or path.startswith("/api/v1/dynamics/report/")
              or write and (path == _TASK or path.startswith(_TASK + "/"))):
        return None
    session_actor = getattr(connection.state, "platform_session_actor", None)
    if session_actor is not None:
        actor = {**session_actor, "role": session_actor["runRole"]}
    else:
        # Compatibility for isolated legacy tests/development with the session
        # middleware disabled. Production start_all enables required sessions.
        clients = connection.headers.getlist("x-aw-service-client")
        proofs = connection.headers.getlist("authorization")
        if clients:
            identities = connection.headers.getlist("x-aw-user")
            match = _BEARER.fullmatch(proofs[0]) if len(proofs) == 1 else None
            if (clients != ["scene-editor"] or not match or len(identities) != 1
                    or connection.headers.getlist("origin") or session_resolver is None):
                raise HTTPException(401, "run_identity_invalid: 场景 SSO 会话无效")
            resolved = session_resolver(match[1], "scene-editor")
            if resolved["id"] != identities[0]:
                raise HTTPException(401, "run_identity_invalid: 场景 SSO 用户与会话不匹配")
            actor = {**resolved, "role": resolved["runRole"]}
        else:
            actor = authenticate(connection.headers, users)
    if write and actor["role"] != "operator":
        raise HTTPException(403, "run_permission_denied: 当前运行身份只允许查看")
    # Submit/cancel may enter the same manager without going through /run.
    controls = path.startswith(_RUN + "/") or (
        action in ("submit", "retry", "cancel") and record is not None
        and record.get("taskId") == connection.path_params.get("task_id"))
    if (write and controls and record is not None and record.get("ownerId") != actor["id"]):
        raise HTTPException(409, "run_owner_mismatch: 仅原操作人可控制或恢复该运行，禁止代领")
    return actor, path, write, action in _EXIT
