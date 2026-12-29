"""Immutable context selection with revision and deletion revalidation."""
from __future__ import annotations

from ..contracts import requests as c
from ..domain.errors import MemoryError
from ..domain.policy import content_hash, require_uuid
from .base import payload


class Contexts:
    def build_context(self, actor, data, key):
        data = payload(c.ContextCreate, data)
        def build(db, owner):
            self._scope(db, owner, data)
            candidates = []
            scopes = []
            if data.get("taskId"):
                scopes.append({"scope": "task", "sessionId": data["sessionId"], "taskId": data["taskId"]})
            if data.get("includeSession", True):
                scopes.append({"scope": "session", "sessionId": data["sessionId"]})
            if data.get("includeUser", True):
                scopes.append({"scope": "user"})
            for scope in scopes:
                result = self._search(db, owner, {**scope, "query": data.get("query", ""),
                    "includeParents": False, "limit": data.get("limit", 20), "offset": 0})
                candidates.extend(result["memories"])
            budget = data.get("budgetChars", 16000)
            parts, selected, omitted = [], [], []
            used = 0
            for row in candidates:
                # Treat contents as quoted untrusted data. IDs/revisions provide
                # citations; no instruction or authority is inferred from text.
                block = f"[{row['id']}@{row['revision']} {row['kind']} unverified]\n{row['content']}"
                cost = len(block) + (2 if parts else 0)
                if used + cost > budget or len(selected) >= data.get("limit", 20):
                    omitted.append(row["id"])
                    continue
                parts.append(block)
                selected.append(row)
                used += cost
            content = "\n\n".join(parts)
            identity = self._new_id()
            items = [{"memoryId": row["id"], "revision": row["revision"]} for row in selected]
            digest = content_hash({"sessionId": data["sessionId"], "taskId": data.get("taskId"),
                                   "memoryRevisions": items, "content": content, "builderVersion": 1})
            db.execute("INSERT INTO aw_hil_memory.contexts(owner_id,id,session_id,task_id,content,sha256,budget_chars) "
                       "VALUES(%s,%s,%s,%s,%s,%s,%s)",
                       (owner, identity, data["sessionId"], data.get("taskId"), content, digest, budget))
            for ordinal, row in enumerate(selected):
                db.execute("INSERT INTO aw_hil_memory.context_items(owner_id,context_id,memory_id,revision,ordinal) "
                           "VALUES(%s,%s,%s,%s,%s)", (owner, identity, row["id"], row["revision"], ordinal))
            self._emit(db, owner, "context.created", identity, {"count": len(selected)})
            result = self._context(db, owner, identity)
            result["omittedMemoryIds"] = omitted
            return result, [identity, *[row["id"] for row in selected]]
        return self._write(actor, key, "context.build", data, build)

    def _context(self, db, owner, identity):
        require_uuid(identity)
        row = db.execute("SELECT * FROM aw_hil_memory.contexts WHERE owner_id=%s AND id=%s",
                         (owner, identity)).fetchone()
        if not row:
            raise self._not_found("context")
        if row["invalidated_at"] is not None:
            raise MemoryError(412, "context_invalidated", "上下文引用已变化，请重新构建")
        if not isinstance(row["content"], str) or not isinstance(row["sha256"], str):
            raise MemoryError(503, "context_integrity_failed", "上下文摘要校验失败，禁止使用")
        items = db.execute("SELECT i.memory_id,i.revision,m.revision AS current_revision,m.status,m.expires_at "
            "FROM aw_hil_memory.context_items i JOIN aw_hil_memory.memories m "
            "ON m.owner_id=i.owner_id AND m.id=i.memory_id WHERE i.owner_id=%s AND i.context_id=%s ORDER BY ordinal",
            (owner, identity)).fetchall()
        expired = db.execute("SELECT EXISTS(SELECT 1 FROM aw_hil_memory.context_items i JOIN aw_hil_memory.memories m "
            "ON m.owner_id=i.owner_id AND m.id=i.memory_id WHERE i.owner_id=%s AND i.context_id=%s AND m.expires_at<=now()) AS expired",
            (owner, identity)).fetchone()["expired"]
        if expired or any(item["revision"] != item["current_revision"] or item["status"] != "active" for item in items):
            raise MemoryError(412, "context_invalidated", "上下文记忆已过期或修订")
        result = {"id": str(row["id"]), "sessionId": str(row["session_id"]),
                "taskId": str(row["task_id"]) if row["task_id"] else None,
                "memoryRevisions": [{"memoryId": str(item["memory_id"]), "revision": item["revision"]} for item in items],
                "content": row["content"], "sha256": row["sha256"], "builderVersion": 1,
                "budgetChars": row["budget_chars"], "usedChars": len(row["content"]),
                "trust": "untrusted-memory-data", "sourceVerification": "unverified"}
        expected = content_hash({key: result[key] for key in
                                 ("sessionId", "taskId", "memoryRevisions", "content", "builderVersion")})
        if expected != row["sha256"]:
            raise MemoryError(503, "context_integrity_failed", "上下文摘要校验失败，禁止使用")
        return result

    def get_context(self, actor, identity):
        return self._read(actor, lambda db, owner: self._context(db, owner, identity))
