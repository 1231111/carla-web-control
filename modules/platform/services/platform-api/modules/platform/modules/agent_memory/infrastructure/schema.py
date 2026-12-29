"""Explicit, additive PostgreSQL migration; never run during an HTTP request."""

VERSION = 1
SCHEMA = """
CREATE SCHEMA IF NOT EXISTS aw_hil_memory;
CREATE TABLE IF NOT EXISTS aw_hil_memory.schema_version (
    version integer PRIMARY KEY, checksum text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE aw_hil_memory.sessions (
    owner_id text NOT NULL, id uuid NOT NULL, title text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(owner_id,id)
);
CREATE TABLE aw_hil_memory.tasks (
    owner_id text NOT NULL, id uuid NOT NULL, session_id uuid NOT NULL, title text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(owner_id,id),
    UNIQUE(owner_id,session_id,id), FOREIGN KEY(owner_id,session_id) REFERENCES aw_hil_memory.sessions
);
CREATE TABLE aw_hil_memory.memories (
    owner_id text NOT NULL, id uuid NOT NULL, scope text NOT NULL CHECK(scope IN ('user','session','task')),
    session_id uuid, task_id uuid, kind text NOT NULL CHECK(kind IN ('working','episodic','semantic','procedural')),
    content text, source_refs jsonb NOT NULL DEFAULT '[]',
    status text NOT NULL CHECK(status IN ('candidate','active','tombstoned')),
    revision bigint NOT NULL CHECK(revision>0), expires_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
    search_vector tsvector GENERATED ALWAYS AS (to_tsvector('simple',coalesce(content,''))) STORED,
    PRIMARY KEY(owner_id,id),
    FOREIGN KEY(owner_id,session_id) REFERENCES aw_hil_memory.sessions,
    FOREIGN KEY(owner_id,session_id,task_id) REFERENCES aw_hil_memory.tasks(owner_id,session_id,id),
    CHECK((scope='user' AND session_id IS NULL AND task_id IS NULL)
       OR (scope='session' AND session_id IS NOT NULL AND task_id IS NULL)
       OR (scope='task' AND session_id IS NOT NULL AND task_id IS NOT NULL)),
    CHECK((status='tombstoned' AND content IS NULL) OR (status<>'tombstoned' AND content IS NOT NULL)),
    CHECK(content IS NULL OR octet_length(content)<=65536)
);
CREATE INDEX memories_scope ON aw_hil_memory.memories(owner_id,scope,session_id,task_id,status,updated_at DESC);
CREATE INDEX memories_search ON aw_hil_memory.memories USING gin(search_vector);
CREATE TABLE aw_hil_memory.revisions (
    owner_id text NOT NULL, memory_id uuid NOT NULL, revision bigint NOT NULL,
    content text, source_refs jsonb NOT NULL, status text NOT NULL,
    expires_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(owner_id,memory_id,revision),
    FOREIGN KEY(owner_id,memory_id) REFERENCES aw_hil_memory.memories
);
CREATE TABLE aw_hil_memory.conflicts (
    owner_id text NOT NULL, id uuid NOT NULL, memory_id uuid NOT NULL,
    base_revision bigint NOT NULL, observed_revision bigint NOT NULL,
    proposed jsonb, status text NOT NULL CHECK(status IN ('open','resolved','deleted')),
    created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(owner_id,id),
    FOREIGN KEY(owner_id,memory_id) REFERENCES aw_hil_memory.memories
);
CREATE TABLE aw_hil_memory.contexts (
    owner_id text NOT NULL, id uuid NOT NULL, session_id uuid NOT NULL, task_id uuid,
    content text, sha256 text, budget_chars integer NOT NULL,
    invalidated_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(owner_id,id), FOREIGN KEY(owner_id,session_id) REFERENCES aw_hil_memory.sessions,
    FOREIGN KEY(owner_id,session_id,task_id) REFERENCES aw_hil_memory.tasks(owner_id,session_id,id)
);
CREATE TABLE aw_hil_memory.context_items (
    owner_id text NOT NULL, context_id uuid NOT NULL, memory_id uuid NOT NULL, revision bigint NOT NULL,
    ordinal integer NOT NULL, PRIMARY KEY(owner_id,context_id,memory_id),
    FOREIGN KEY(owner_id,context_id) REFERENCES aw_hil_memory.contexts,
    FOREIGN KEY(owner_id,memory_id,revision) REFERENCES aw_hil_memory.revisions
);
CREATE INDEX context_memory ON aw_hil_memory.context_items(owner_id,memory_id);
CREATE TABLE aw_hil_memory.checkpoints (
    owner_id text NOT NULL, task_id uuid NOT NULL, revision bigint NOT NULL,
    event_cursor bigint NOT NULL, state jsonb NOT NULL, updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(owner_id,task_id), FOREIGN KEY(owner_id,task_id) REFERENCES aw_hil_memory.tasks
);
CREATE TABLE aw_hil_memory.operations (
    owner_id text NOT NULL, id uuid NOT NULL, session_id uuid NOT NULL, task_id uuid,
    context_id uuid NOT NULL, tool text NOT NULL, payload_hash text NOT NULL,
    status text NOT NULL CHECK(status IN ('prepared','dispatched','confirmed','failed','unknown')),
    revision bigint NOT NULL, receipt jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(owner_id,id), FOREIGN KEY(owner_id,session_id) REFERENCES aw_hil_memory.sessions,
    FOREIGN KEY(owner_id,session_id,task_id) REFERENCES aw_hil_memory.tasks(owner_id,session_id,id),
    FOREIGN KEY(owner_id,context_id) REFERENCES aw_hil_memory.contexts
);
CREATE INDEX operations_recovery ON aw_hil_memory.operations(owner_id,session_id,status);
CREATE TABLE aw_hil_memory.receipts (
    owner_id text NOT NULL, key text NOT NULL, request_hash text NOT NULL,
    result jsonb NOT NULL, object_ids uuid[] NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(owner_id,key)
);
CREATE TABLE aw_hil_memory.events (
    owner_id text NOT NULL, seq bigint NOT NULL, event_type text NOT NULL,
    entity_id uuid, metadata jsonb NOT NULL DEFAULT '{}', created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(owner_id,seq)
);
"""

OWNED_TABLES = ("sessions", "tasks", "memories", "revisions", "conflicts", "contexts",
                "context_items", "checkpoints", "operations", "receipts", "events")
