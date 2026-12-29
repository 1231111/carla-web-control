"""Shared transactional use-case boundary; no ambient user or task state."""
from __future__ import annotations

from datetime import datetime
import re
from uuid import UUID, uuid4

from pydantic import ValidationError

from ..domain.errors import MemoryError
from ..domain.policy import content_hash, require_uuid


def wire(value):
    if isinstance(value, (datetime, UUID)):
        return value.isoformat() if isinstance(value, datetime) else str(value)
    if isinstance(value, dict):
        return {key: wire(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [wire(item) for item in value]
    return value


def payload(model, data):
    try:
        return model.model_validate(data).model_dump(mode="json", exclude_unset=True)
    except (ValidationError, ValueError, RecursionError):
        raise MemoryError(422, "memory_contract_invalid", "请求字段、类型或取值无效") from None


def jsonb(value):
    from psycopg.types.json import Jsonb
    return Jsonb(value)


class BaseService:
    def __init__(self, store):
        self.store = store

    @staticmethod
    def _actor(actor, write=False):
        if not isinstance(actor, dict) or not isinstance(actor.get("id"), str) or not actor["id"]:
            raise MemoryError(401, "agent_auth_required", "请先登录平台")
        if actor.get("role") not in {"admin", "operator", "viewer"}:
            raise MemoryError(403, "memory_scope_denied", "记忆访问权限不足")
        if write and actor["role"] == "viewer":
            raise MemoryError(403, "memory_scope_denied", "当前身份只允许读取记忆")
        return actor["id"]

    def _read(self, actor, callback):
        owner = self._actor(actor)
        with self.store.session(owner, repeatable=True) as db:
            return wire(callback(db, owner))

    def _write(self, actor, key, action, data, callback):
        owner = self._actor(actor, True)
        if type(key) is not str or re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", key) is None:
            raise MemoryError(428, "idempotency_required", "必须提供稳定幂等键")
        digest = content_hash([action, data])
        with self.store.session(owner) as db:
            # Serialize a principal's mutations across processes. Different
            # principals remain concurrent; RLS is additional containment.
            db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("agent-memory:" + owner,))
            previous = db.execute("SELECT * FROM aw_hil_memory.receipts WHERE owner_id=%s AND key=%s",
                                  (owner, key)).fetchone()
            if previous:
                if previous["request_hash"] != digest:
                    raise MemoryError(409, "idempotency_conflict", "幂等键已用于不同请求")
                result = previous["result"]
                self._validate_replay(db, owner, previous["object_ids"], result)
            else:
                result, refs = callback(db, owner)
                result = wire(result)
                db.execute("INSERT INTO aw_hil_memory.receipts(owner_id,key,request_hash,result,object_ids) "
                           "VALUES(%s,%s,%s,%s,%s::uuid[])", (owner, key, digest, jsonb(result), refs))
        # Conflict candidates and their stable error receipts must commit,
        # rather than disappearing when a 409 is raised at the API boundary.
        if "_error" in result:
            error = result["_error"]
            raise MemoryError(error["status"], error["reason"], error["message"], error.get("details"))
        return result

    def _validate_replay(self, db, owner, refs, result):
        if not refs:
            return
        dead = db.execute("SELECT id FROM aw_hil_memory.memories WHERE owner_id=%s AND id=ANY(%s::uuid[]) "
                          "AND (status='tombstoned' OR expires_at<=now())", (owner, refs)).fetchone()
        if dead:
            raise MemoryError(410, "memory_unavailable", "该幂等结果所含记忆已删除或过期")
        contexts = db.execute("SELECT id FROM aw_hil_memory.contexts WHERE owner_id=%s AND id=ANY(%s::uuid[])",
                              (owner, refs)).fetchall()
        for context in contexts:
            self._context(db, owner, str(context["id"]))
        if result.get("id") and "status" in result:
            operation = db.execute("SELECT revision,status FROM aw_hil_memory.operations WHERE owner_id=%s AND id=%s",
                                   (owner, result["id"])).fetchone()
            if operation and (operation["revision"] != result.get("revision") or operation["status"] != result["status"]):
                raise MemoryError(409, "operation_state_changed", "操作状态已变化，请读取当前回执，禁止重复执行")

    @staticmethod
    def _emit(db, owner, event_type, entity_id, metadata=None):
        # The owner advisory lock is already held by _write.
        seq = db.execute("SELECT coalesce(max(seq),0)+1 AS seq FROM aw_hil_memory.events WHERE owner_id=%s",
                         (owner,)).fetchone()["seq"]
        db.execute("INSERT INTO aw_hil_memory.events(owner_id,seq,event_type,entity_id,metadata) "
                   "VALUES(%s,%s,%s,%s,%s)", (owner, seq, event_type, entity_id, jsonb(metadata or {})))
        return seq

    @staticmethod
    def _session(db, owner, identity):
        require_uuid(identity)
        row = db.execute("SELECT * FROM aw_hil_memory.sessions WHERE owner_id=%s AND id=%s",
                         (owner, identity)).fetchone()
        if not row:
            raise MemoryError(404, "session_not_found", "会话不存在")
        return row

    @staticmethod
    def _task(db, owner, identity, session_id=None):
        require_uuid(identity)
        row = db.execute("SELECT * FROM aw_hil_memory.tasks WHERE owner_id=%s AND id=%s",
                         (owner, identity)).fetchone()
        if not row or session_id is not None and str(row["session_id"]) != session_id:
            raise MemoryError(404, "task_not_found", "任务不存在或不属于当前会话")
        return row

    def _scope(self, db, owner, data):
        if data.get("sessionId"):
            self._session(db, owner, data["sessionId"])
        if data.get("taskId"):
            self._task(db, owner, data["taskId"], data.get("sessionId"))

    @staticmethod
    def _not_found(kind="memory"):
        return MemoryError(404, kind + "_not_found", "记录不存在")

    @staticmethod
    def _cas(row, expected):
        if row["revision"] != expected:
            raise MemoryError(409, "revision_conflict", "版本已变化，请重新读取")

    @staticmethod
    def _new_id():
        return str(uuid4())

    @staticmethod
    def _page(limit, offset):
        if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or not 0 <= offset <= 10000:
            raise MemoryError(422, "memory_contract_invalid", "分页范围无效")
