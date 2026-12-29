"""Public synchronous use cases; HTTP adapters run them outside the event loop."""
from __future__ import annotations

from ..contracts import requests as c
from ..infrastructure.postgres import PostgresStore
from .base import BaseService, payload
from .contexts import Contexts
from .memories import Memories
from .operations import Operations


class MemoryService(Memories, Contexts, Operations, BaseService):
    @classmethod
    def from_environment(cls):
        return cls(PostgresStore.from_environment())

    def create_session(self, actor, data, key):
        data = payload(c.SessionCreate, data)
        def create(db, owner):
            identity = self._new_id()
            db.execute("INSERT INTO aw_hil_memory.sessions(owner_id,id,title) VALUES(%s,%s,%s)",
                       (owner, identity, data["title"]))
            self._emit(db, owner, "session.created", identity)
            return {"id": identity, "title": data["title"]}, [identity]
        return self._write(actor, key, "session.create", data, create)

    def get_session(self, actor, identity):
        def get(db, owner):
            row = self._session(db, owner, identity)
            return {"id": row["id"], "title": row["title"], "createdAt": row["created_at"]}
        return self._read(actor, get)

    def list_sessions(self, actor, limit=50, offset=0):
        self._page(limit, offset)
        def get(db, owner):
            rows = db.execute("SELECT id,title,created_at FROM aw_hil_memory.sessions WHERE owner_id=%s "
                              "ORDER BY created_at DESC,id LIMIT %s OFFSET %s", (owner, limit, offset)).fetchall()
            return {"sessions": [{"id": row["id"], "title": row["title"], "createdAt": row["created_at"]} for row in rows]}
        return self._read(actor, get)

    def create_task(self, actor, session_id, data, key):
        data = payload(c.TaskCreate, data)
        def create(db, owner):
            self._session(db, owner, session_id)
            identity = self._new_id()
            db.execute("INSERT INTO aw_hil_memory.tasks(owner_id,id,session_id,title) VALUES(%s,%s,%s,%s)",
                       (owner, identity, session_id, data["title"]))
            self._emit(db, owner, "task.created", identity)
            return {"id": identity, "sessionId": session_id, "title": data["title"]}, [identity]
        return self._write(actor, key, "task.create:" + session_id, data, create)

    def list_tasks(self, actor, session_id, limit=50, offset=0):
        self._page(limit, offset)
        def get(db, owner):
            self._session(db, owner, session_id)
            rows = db.execute("SELECT id,title,created_at FROM aw_hil_memory.tasks WHERE owner_id=%s AND session_id=%s "
                              "ORDER BY created_at DESC,id LIMIT %s OFFSET %s", (owner, session_id, limit, offset)).fetchall()
            return {"tasks": [{"id": row["id"], "sessionId": session_id, "title": row["title"], "createdAt": row["created_at"]} for row in rows]}
        return self._read(actor, get)
