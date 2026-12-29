"""Scoped memory revisions, persistent CAS conflicts and content erasure."""
from __future__ import annotations

from ..contracts import requests as c
from ..domain.errors import MemoryError
from ..domain.policy import require_uuid
from .base import jsonb, payload, wire


def memory_view(row):
    return wire({"id": row["id"], "scope": row["scope"], "sessionId": row["session_id"],
        "taskId": row["task_id"], "kind": row["kind"], "content": row["content"],
        "status": row["status"], "revision": row["revision"], "sourceRefs": row["source_refs"],
        "verification": "user_stated", "sourceVerification": "unverified",
        "expiresAt": row["expires_at"], "createdAt": row["created_at"], "updatedAt": row["updated_at"]})


class Memories:
    def _memory(self, db, owner, identity, *, include_expired=False):
        require_uuid(identity)
        available = "" if include_expired else " AND (expires_at IS NULL OR expires_at>now())"
        row = db.execute("SELECT * FROM aw_hil_memory.memories WHERE owner_id=%s AND id=%s "
                         "AND status<>'tombstoned'" + available,
                         (owner, identity)).fetchone()
        if not row:
            raise self._not_found()
        return row

    @staticmethod
    def _revision(db, row):
        db.execute("INSERT INTO aw_hil_memory.revisions(owner_id,memory_id,revision,content,source_refs,status,expires_at) "
                   "VALUES(%s,%s,%s,%s,%s,%s,%s)",
                   (row["owner_id"], row["id"], row["revision"], row["content"], jsonb(row["source_refs"]),
                    row["status"], row["expires_at"]))

    @staticmethod
    def _invalidate(db, owner, identity):
        ids = [row["context_id"] for row in db.execute(
            "SELECT context_id FROM aw_hil_memory.context_items WHERE owner_id=%s AND memory_id=%s",
            (owner, identity)).fetchall()]
        if ids:
            db.execute("UPDATE aw_hil_memory.contexts SET invalidated_at=now(),content=NULL "
                       "WHERE owner_id=%s AND id=ANY(%s)", (owner, ids))
            db.execute("UPDATE aw_hil_memory.receipts SET result=%s WHERE owner_id=%s AND object_ids && %s::uuid[]",
                       (jsonb({"_error": {"status": 412, "reason": "context_invalidated", "message": "上下文已失效"}}), owner, ids))

    def create_memory(self, actor, data, key):
        data = payload(c.MemoryCreate, data)
        def create(db, owner):
            self._scope(db, owner, data)
            identity = self._new_id()
            row = db.execute("INSERT INTO aw_hil_memory.memories(owner_id,id,scope,session_id,task_id,kind,content,"
                "source_refs,status,revision,expires_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,1,%s) RETURNING *",
                (owner, identity, data["scope"], data.get("sessionId"), data.get("taskId"), data["kind"],
                 data["content"], jsonb(data.get("sourceRefs", [])), data.get("status", "candidate"), data.get("expiresAt"))).fetchone()
            self._revision(db, row)
            self._emit(db, owner, "memory.created", identity)
            return memory_view(row), [identity]
        return self._write(actor, key, "memory.create", data, create)

    def get_memory(self, actor, identity):
        return self._read(actor, lambda db, owner: memory_view(self._memory(db, owner, identity)))

    def _apply_update(self, db, owner, row, data, *, status=None):
        identity = str(row["id"])
        updated = db.execute("UPDATE aw_hil_memory.memories SET content=%s,source_refs=%s,expires_at=%s,"
            "status=%s,revision=revision+1,updated_at=now() WHERE owner_id=%s AND id=%s RETURNING *",
            (data.get("content", row["content"]), jsonb(data.get("sourceRefs") if data.get("sourceRefs") is not None else row["source_refs"]),
             data.get("expiresAt", row["expires_at"]), status or row["status"], owner, identity)).fetchone()
        self._revision(db, updated)
        self._invalidate(db, owner, identity)
        self._emit(db, owner, "memory.revised", identity, {"revision": updated["revision"]})
        return memory_view(updated)

    def update_memory(self, actor, identity, data, key):
        data = payload(c.MemoryUpdate, data)
        def update(db, owner):
            row = self._memory(db, owner, identity)
            if row["revision"] != data["expectedRevision"]:
                conflict = self._new_id()
                db.execute("INSERT INTO aw_hil_memory.conflicts(owner_id,id,memory_id,base_revision,observed_revision,proposed,status) "
                           "VALUES(%s,%s,%s,%s,%s,%s,'open')", (owner, conflict, identity, data["expectedRevision"], row["revision"], jsonb(data)))
                self._emit(db, owner, "memory.conflict", identity, {"conflictId": conflict})
                return {"_error": {"status": 409, "reason": "revision_conflict", "message": "版本已变化，候选已保存", "details": {"conflictId": conflict}}}, [identity, conflict]
            return self._apply_update(db, owner, row, data), [identity]
        return self._write(actor, key, "memory.update:" + identity, data, update)

    def confirm_memory(self, actor, identity, data, key):
        data = payload(c.RevisionRequest, data)
        def confirm(db, owner):
            row = self._memory(db, owner, identity)
            self._cas(row, data["expectedRevision"])
            # Confirmation activates user-owned data; it does not verify source
            # objects or confer authority on procedures or remembered actions.
            return self._apply_update(db, owner, row, {}, status="active"), [identity]
        return self._write(actor, key, "memory.confirm:" + identity, data, confirm)

    def forget_memory(self, actor, identity, data, key):
        data = payload(c.RevisionRequest, data)
        def forget(db, owner):
            # Expiry excludes retrieval, not the owner's right to erase content.
            row = self._memory(db, owner, identity, include_expired=True)
            self._cas(row, data["expectedRevision"])
            self._invalidate(db, owner, identity)
            db.execute("UPDATE aw_hil_memory.revisions SET content=NULL,source_refs='[]' WHERE owner_id=%s AND memory_id=%s", (owner, identity))
            db.execute("UPDATE aw_hil_memory.conflicts SET proposed=NULL,status='deleted' WHERE owner_id=%s AND memory_id=%s", (owner, identity))
            db.execute("UPDATE aw_hil_memory.memories SET content=NULL,source_refs='[]',status='tombstoned',revision=revision+1,updated_at=now() "
                       "WHERE owner_id=%s AND id=%s", (owner, identity))
            db.execute("UPDATE aw_hil_memory.receipts SET result=%s WHERE owner_id=%s AND %s=ANY(object_ids)",
                       (jsonb({"_error": {"status": 410, "reason": "memory_deleted", "message": "记忆已删除"}}), owner, identity))
            self._emit(db, owner, "memory.deleted", identity)
            # The deletion receipt must remain replayable and contain no text.
            return {"id": identity, "deleted": True, "revision": row["revision"] + 1}, []
        return self._write(actor, key, "memory.forget:" + identity, data, forget)

    def _conflict(self, db, owner, identity):
        require_uuid(identity)
        row = db.execute("SELECT * FROM aw_hil_memory.conflicts WHERE owner_id=%s AND id=%s AND status<>'deleted'",
                         (owner, identity)).fetchone()
        if not row:
            raise self._not_found("conflict")
        self._memory(db, owner, str(row["memory_id"]))
        return row

    def get_conflict(self, actor, identity):
        def get(db, owner):
            row = self._conflict(db, owner, identity)
            return {"id": row["id"], "memoryId": row["memory_id"], "baseRevision": row["base_revision"],
                    "observedRevision": row["observed_revision"], "proposed": row["proposed"], "status": row["status"]}
        return self._read(actor, get)

    def resolve_conflict(self, actor, identity, data, key):
        data = payload(c.ConflictResolve, data)
        def resolve(db, owner):
            conflict = self._conflict(db, owner, identity)
            if conflict["status"] != "open":
                raise MemoryError(409, "conflict_resolved", "冲突已经处理")
            row = self._memory(db, owner, str(conflict["memory_id"]))
            self._cas(row, data["expectedRevision"])
            result = (self._apply_update(db, owner, row, conflict["proposed"])
                      if data["choice"] == "proposed" else memory_view(row))
            db.execute("UPDATE aw_hil_memory.conflicts SET status='resolved' WHERE owner_id=%s AND id=%s", (owner, identity))
            self._emit(db, owner, "memory.conflict-resolved", str(row["id"]), {"conflictId": identity, "choice": data["choice"]})
            return result, [str(row["id"]), identity]
        return self._write(actor, key, "conflict.resolve:" + identity, data, resolve)

    def _search(self, db, owner, data):
        self._scope(db, owner, data)
        scope = data["scope"]
        clauses, args = [], [owner]
        if scope == "user":
            clauses.append("scope='user'")
        elif scope == "session":
            clauses.append("(scope='session' AND session_id=%s)")
            args.append(data["sessionId"])
        else:
            clauses.append("(scope='task' AND session_id=%s AND task_id=%s)")
            args.extend((data["sessionId"], data["taskId"]))
        if data.get("includeParents"):
            if scope == "task":
                clauses.append("(scope='session' AND session_id=%s)")
                args.append(data["sessionId"])
            if scope != "user":
                clauses.append("scope='user'")
        query = data.get("query", "").strip()
        where = "owner_id=%s AND (" + " OR ".join(clauses) + ") AND status='active' AND (expires_at IS NULL OR expires_at>now())"
        if data.get("kinds") is not None:
            where += " AND kind=ANY(%s)"
            args.append(data["kinds"])
        if query:
            # LIKE is escaped and parameterized. The substring branch provides
            # literal Chinese lookup; no embedding similarity is claimed.
            literal = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            where += " AND (search_vector @@ plainto_tsquery('simple',%s) OR content ILIKE %s)"
            args.extend((query, "%" + literal + "%"))
        count = db.execute("SELECT count(*) AS count FROM aw_hil_memory.memories WHERE " + where, args).fetchone()["count"]
        rows = db.execute("SELECT * FROM aw_hil_memory.memories WHERE " + where +
                          " ORDER BY updated_at DESC,id LIMIT %s OFFSET %s",
                          [*args, data.get("limit", 20), data.get("offset", 0)]).fetchall()
        return {"memories": [memory_view(row) for row in rows], "count": count,
                "limit": data.get("limit", 20), "offset": data.get("offset", 0), "retrieval": "postgres-simple-fts+literal-v1"}

    def search(self, actor, data):
        data = payload(c.SearchRequest, data)
        return self._read(actor, lambda db, owner: self._search(db, owner, data))
