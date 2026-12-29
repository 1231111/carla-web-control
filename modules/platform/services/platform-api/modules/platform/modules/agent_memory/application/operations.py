"""Durable execution intents and checkpoints; this module never invokes tools."""
from __future__ import annotations

from ..contracts import requests as c
from ..domain.errors import MemoryError
from ..domain.policy import require_uuid
from .base import jsonb, payload, wire


def operation_view(row):
    return wire({"id": row["id"], "sessionId": row["session_id"], "taskId": row["task_id"],
                 "contextId": row["context_id"], "tool": row["tool"], "payloadHash": row["payload_hash"],
                 "status": row["status"], "revision": row["revision"], "receipt": row["receipt"],
                 "createdAt": row["created_at"], "updatedAt": row["updated_at"]})


def checkpoint_view(row):
    return wire({"taskId": row["task_id"], "revision": row["revision"],
                 "eventCursor": row["event_cursor"], "state": row["state"],
                 "updatedAt": row["updated_at"]})


class Operations:
    @staticmethod
    def _operation(db, owner, identity):
        require_uuid(identity)
        row = db.execute("SELECT * FROM aw_hil_memory.operations WHERE owner_id=%s AND id=%s",
                         (owner, identity)).fetchone()
        if not row:
            raise MemoryError(404, "operation_not_found", "操作记录不存在")
        return row

    @staticmethod
    def _same_scope(context, data):
        session = context.get("session_id", context.get("sessionId"))
        task = context.get("task_id", context.get("taskId"))
        if str(session) != data["sessionId"] or (str(task) if task is not None else None) != data.get("taskId"):
            raise MemoryError(409, "context_scope_mismatch", "上下文与操作会话或任务不一致")

    def prepare_operation(self, actor, data, key):
        data = payload(c.OperationPrepare, data)
        def prepare(db, owner):
            self._scope(db, owner, data)
            context = self._context(db, owner, data["contextId"])
            self._same_scope(context, data)
            identity = self._new_id()
            row = db.execute("INSERT INTO aw_hil_memory.operations(owner_id,id,session_id,task_id,context_id,tool,payload_hash,status,revision) "
                             "VALUES(%s,%s,%s,%s,%s,%s,%s,'prepared',1) RETURNING *",
                             (owner, identity, data["sessionId"], data.get("taskId"), data["contextId"],
                              data["tool"], data["payloadHash"])).fetchone()
            self._emit(db, owner, "operation.prepared", identity)
            return operation_view(row), [identity]
        return self._write(actor, key, "operation.prepare", data, prepare)

    def get_operation(self, actor, identity):
        return self._read(actor, lambda db, owner: operation_view(self._operation(db, owner, identity)))

    def list_operations(self, actor, session_id, limit=50, offset=0):
        self._page(limit, offset)
        def get(db, owner):
            self._session(db, owner, session_id)
            rows = db.execute("SELECT * FROM aw_hil_memory.operations WHERE owner_id=%s AND session_id=%s "
                              "ORDER BY created_at,id LIMIT %s OFFSET %s", (owner, session_id, limit, offset)).fetchall()
            count = db.execute("SELECT count(*) AS count FROM aw_hil_memory.operations WHERE owner_id=%s AND session_id=%s",
                               (owner, session_id)).fetchone()["count"]
            return {"operations": [operation_view(row) for row in rows], "count": count,
                    "limit": limit, "offset": offset}
        return self._read(actor, get)

    def dispatch_operation(self, actor, identity, data, key):
        data = payload(c.RevisionRequest, data)
        def dispatch(db, owner):
            row = self._operation(db, owner, identity)
            self._cas(row, data["expectedRevision"])
            if row["status"] != "prepared":
                raise MemoryError(409, "operation_state_conflict", "仅未发送的操作意图可以标记发送")
            context = self._context(db, owner, str(row["context_id"]))
            self._same_scope(context, {"sessionId": str(row["session_id"]),
                                      "taskId": str(row["task_id"]) if row["task_id"] else None})
            # An unresolved side effect blocks another dispatch in the same task.
            # Session-only operations have their own NULL-task partition.
            pending = db.execute("SELECT id FROM aw_hil_memory.operations WHERE owner_id=%s AND session_id=%s "
                                 "AND task_id IS NOT DISTINCT FROM %s AND id<>%s AND status IN ('dispatched','unknown') LIMIT 1",
                                 (owner, row["session_id"], row["task_id"], identity)).fetchone()
            if pending:
                raise MemoryError(409, "operation_reconciliation_required", "当前任务存在结果未确认的操作，请先只读对账")
            updated = db.execute("UPDATE aw_hil_memory.operations SET status='dispatched',revision=revision+1,updated_at=now() "
                                 "WHERE owner_id=%s AND id=%s RETURNING *", (owner, identity)).fetchone()
            self._emit(db, owner, "operation.dispatched", identity)
            return operation_view(updated), [identity]
        return self._write(actor, key, "operation.dispatch:" + identity, data, dispatch)

    def finish_operation(self, actor, identity, data, key):
        data = payload(c.OperationFinish, data)
        def finish(db, owner):
            row = self._operation(db, owner, identity)
            self._cas(row, data["expectedRevision"])
            if row["status"] == "unknown":
                if data["outcome"] not in {"confirmed", "failed"} or not data["receipt"]:
                    raise MemoryError(409, "operation_reconciliation_required", "未知结果只能凭非空对账回执确认")
            elif row["status"] != "dispatched":
                raise MemoryError(409, "operation_state_conflict", "该操作当前状态不能接纳结果")
            updated = db.execute("UPDATE aw_hil_memory.operations SET status=%s,receipt=%s,revision=revision+1,updated_at=now() "
                                 "WHERE owner_id=%s AND id=%s RETURNING *",
                                 (data["outcome"], jsonb(data["receipt"]), owner, identity)).fetchone()
            self._emit(db, owner, "operation." + data["outcome"], identity)
            # Results remain readable even after the context is invalidated: an
            # invalid context must never hide whether a side effect occurred.
            return operation_view(updated), [identity]
        return self._write(actor, key, "operation.finish:" + identity, data, finish)

    def recover(self, actor, session_id, key):
        require_uuid(session_id)
        def recover(db, owner):
            self._session(db, owner, session_id)
            changed = db.execute("UPDATE aw_hil_memory.operations SET status='unknown',revision=revision+1,updated_at=now() "
                                 "WHERE owner_id=%s AND id IN (SELECT id FROM aw_hil_memory.operations "
                                 "WHERE owner_id=%s AND session_id=%s AND status='dispatched' ORDER BY created_at,id LIMIT 100) RETURNING id",
                                 (owner, owner, session_id)).fetchall()
            for row in changed:
                self._emit(db, owner, "operation.recovery-unknown", str(row["id"]))
            rows = db.execute("SELECT * FROM aw_hil_memory.operations WHERE owner_id=%s AND session_id=%s "
                              "AND status IN ('prepared','unknown') ORDER BY created_at,id LIMIT 100",
                              (owner, session_id)).fetchall()
            remaining = db.execute("SELECT count(*) AS count FROM aw_hil_memory.operations WHERE owner_id=%s AND session_id=%s "
                                   "AND status='dispatched'", (owner, session_id)).fetchone()["count"]
            pending = db.execute("SELECT count(*) AS count FROM aw_hil_memory.operations WHERE owner_id=%s AND session_id=%s "
                                 "AND status IN ('prepared','unknown')", (owner, session_id)).fetchone()["count"]
            return {"sessionId": session_id, "recovered": len(changed), "remainingDispatched": remaining,
                    "operationCount": pending, "truncated": pending > len(rows),
                    "operations": [operation_view(row) for row in rows]}, [str(row["id"]) for row in rows]
        return self._write(actor, key, "session.recover:" + session_id, {}, recover)

    def get_checkpoint(self, actor, task_id):
        def get(db, owner):
            self._task(db, owner, task_id)
            row = db.execute("SELECT * FROM aw_hil_memory.checkpoints WHERE owner_id=%s AND task_id=%s",
                             (owner, task_id)).fetchone()
            if not row:
                raise MemoryError(404, "checkpoint_not_found", "任务尚无检查点")
            return checkpoint_view(row)
        return self._read(actor, get)

    def put_checkpoint(self, actor, task_id, data, key):
        data = payload(c.CheckpointPut, data)
        def put(db, owner):
            self._task(db, owner, task_id)
            previous = db.execute("SELECT * FROM aw_hil_memory.checkpoints WHERE owner_id=%s AND task_id=%s",
                                  (owner, task_id)).fetchone()
            current_revision = previous["revision"] if previous else 0
            if current_revision != data["expectedRevision"]:
                raise MemoryError(409, "revision_conflict", "检查点版本已变化")
            if previous and data["eventCursor"] < previous["event_cursor"]:
                raise MemoryError(409, "checkpoint_cursor_conflict", "检查点事件游标不能倒退")
            maximum = db.execute("SELECT coalesce(max(seq),0) AS seq FROM aw_hil_memory.events WHERE owner_id=%s",
                                 (owner,)).fetchone()["seq"]
            if data["eventCursor"] > maximum:
                raise MemoryError(422, "checkpoint_cursor_invalid", "检查点不能引用尚未提交的事件")
            row = db.execute("INSERT INTO aw_hil_memory.checkpoints(owner_id,task_id,revision,event_cursor,state) "
                             "VALUES(%s,%s,1,%s,%s) ON CONFLICT(owner_id,task_id) DO UPDATE SET "
                             "revision=aw_hil_memory.checkpoints.revision+1,event_cursor=EXCLUDED.event_cursor,"
                             "state=EXCLUDED.state,updated_at=now() RETURNING *",
                             (owner, task_id, data["eventCursor"], jsonb(data["state"]))).fetchone()
            self._emit(db, owner, "checkpoint.saved", task_id, {"revision": row["revision"]})
            return checkpoint_view(row), [task_id]
        return self._write(actor, key, "checkpoint.put:" + task_id, data, put)
