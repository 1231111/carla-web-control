# PostgreSQL Agent memory verification

Status: implementation and isolated functional verification completed. Production deployment and operational acceptance are not claimed.

## Scope

Added a platform-hosted `agent_memory` module with PostgreSQL persistence, user/session/task isolation, memory CRUD and lexical search, context snapshots, revision conflicts, checkpoints, operation intents and explicit recovery. Planner/Executor are Protocol contracts only. No complete Agent, external model, tool invocation or vehicle-control behavior was added.

Production authentication is resolved through the existing platform principal. Anonymous legacy fallback is not used. Existing management JSON, Run SQLite, CARLA execution contracts and service ports were not migrated. Pre-existing unrelated workspace modifications were preserved.

## Environment

- Python 3.12.14, isolated temporary test virtual environment.
- PostgreSQL 16.16, dedicated Docker test container bound only to loopback port 25432.
- Psycopg/binary 3.3.11, FastAPI 0.165.0, Pydantic 2.10.4, HTTPX 0.28.1.
- Separate test database; no existing business database was selected. DSNs/passwords were kept in temporary private fixture files, never committed or printed.

## Executed checks

The following commands were executed from the repository root. `python` below denotes the isolated test interpreter; the test DSN environment variable selected only the dedicated fixture database.

```text
python -B modules/platform/services/platform-api/modules/platform/modules/agent_memory/deploy/check.py --test
```

Result: **63 tests passed**: 19 HTTP-boundary tests, 14 contract/policy tests, 21 real PostgreSQL tests and 9 database-configuration tests. The real database suite includes FastAPI-to-PostgreSQL lifecycle coverage. A Starlette TestClient HTTPX deprecation warning was reported; no tests failed or were skipped in this run.

```text
python -B -m pytest modules/platform/services/platform-api/modules/platform/modules/system/tests/test_auth_sessions.py -q -p no:cacheprovider
python -B -m unittest discover -s tools -p test_verify_module_boundaries.py -v
python -B tools/verify_module_boundaries.py
python -B modules/platform/services/platform-api/deploy/check.py
```

Results: existing authentication regression **16 passed**; boundary regression **12 passed**; repository module boundaries passed; platform release-source check passed with 408 declared runtime files. Existing OpenTelemetry/Starlette deprecation warnings were not suppressed.

Additional executed checks:

- Explicit migration CLI succeeded and repeat migration was unchanged.
- Non-superuser schema-owner tests confirmed FORCE RLS, rejected cross-owner reads/writes, transaction rollback and one-winner concurrent CAS.
- A separate non-owner runtime role with only schema USAGE and table SELECT/INSERT/UPDATE completed CRUD/context/deletion. It had no schema CREATE permission; direct reads without owner context returned no user rows.
- Platform ZIP built and extracted in a temporary directory. Isolated imports and OpenAPI routes passed with network connections prohibited. Migration/schema files were included; test and live-data directories were excluded.
- Context digest corruption, expired/deleted content, old dispatch receipts, recovery pagination, literal Chinese/%/_/backslash search and idempotency conflicts were exercised.
- Scoped `git diff --check` passed for the modified platform integration files.

## Design decisions and limits

- PostgreSQL uses forced owner RLS, composite owner/parent foreign keys, short transactions, per-owner transaction advisory locks and integer revisions. Read-only requests use repeatable-read snapshots. Concurrent processes do not rely on Python locks for correctness.
- Runtime connections are bounded. Remote DSNs require explicit single-host verified TLS; implicit service/default-address redirection is rejected. Actual remote CA/server-name integration was not tested against an external PostgreSQL server.
- Schema creation is an explicit additive migration. Requests validate schema version/checksum and never auto-migrate or fall back to memory storage. Runtime roles must not own tables, be superusers or have BYPASSRLS.
- Search is PostgreSQL lexical plus literal substring lookup, not vector similarity. Context budgeting is in characters, not model tokens.
- Source references and operation receipts are submitted provenance, not proof of verified external facts. Memory does not authorize business actions.
- Expiry excludes memories from reads/search/context. Explicit deletion clears canonical/history/conflict/context/idempotency text copies; it cannot discover arbitrary text copied by a caller into an unrelated checkpoint/receipt or erase old backups automatically.
- Recovery records unconfirmed dispatches as UNKNOWN and never replays an external action. Recovery is bounded and operation history is paginated.
- Project sharing, model extraction/summarization, background retention jobs and a complete Agent runtime are not included in this implementation.
- Production capacity, backup/restore drills, real TLS/credential rotation and RPO/RTO remain deployment acceptance work. No throughput, availability or latency guarantee was inferred from functional tests.

## Activation

Install platform requirements, provision a dedicated PostgreSQL database and migration/runtime roles, explicitly run the packaged migration with a private migration DSN file, then configure `AW_HIL_MEMORY_DSN_FILE` for the runtime role. See the module README and platform DEPLOY.md. No production migration or service restart was performed by this task.

The task-owned test container was stopped after verification. Automatic approval review rejected the combined container/directory deletion command with only `blocked by policy`; the stopped container and temporary fixture directory were therefore retained.
