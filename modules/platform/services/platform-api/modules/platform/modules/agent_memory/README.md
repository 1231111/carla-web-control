# Agent memory

Agent memory is a platform-hosted PostgreSQL module. It stores user, session and
task-scoped memories, immutable context snapshots, optimistic revision conflicts,
checkpoints and tool-operation receipts. It does not implement a complete business
Agent, call an external model or control a vehicle. Planner and Executor contracts
are published through `api/ports.py`.

## Deployment

Install the platform's pinned requirements. The PostgreSQL adapter uses Psycopg 3
with parameterized SQL; no ORM or vector service is required. Use a dedicated
database and role. The runtime role must not be a superuser or have `BYPASSRLS`.
Keep credentials outside the checkout in a file readable only by the service
account. Set `AW_HIL_MEMORY_DSN_FILE` to its absolute path. The file contains a
libpq PostgreSQL connection string with an explicit host. Service aliases and
implicit `PGHOST`/`PGSERVICE` routing are not accepted; do not use `hostaddr` to
bypass server-name validation. Nonlocal connections require `sslmode=verify-full`
and a trusted CA. Exact loopback hosts and an explicit Unix socket directory can
use their local deployment boundary.
Never put the DSN on a command line, in source control or in a browser.

Apply the schema explicitly before enabling clients, from the platform service
directory:

```powershell
python -B modules/platform/modules/agent_memory/deploy/migrate.py
```

Migration owns only the `aw_hil_memory` schema and records its version. It does not
alter the existing Run catalogue, CARLA data or management JSON. Requests never
create tables or silently switch to an in-memory store. An absent database or
incompatible schema reports an unavailable module without starting CARLA.

Use a separate migration owner in production. It needs permission to create the
schema, tables, indexes and policies. The runtime role only needs schema usage,
SELECT on `schema_version`, and SELECT/INSERT/UPDATE on the owned data tables;
it does not need schema CREATE, DELETE, TRUNCATE, role administration or table
ownership. Apply grants explicitly after migration. For example, an administrator
can grant schema usage to an existing runtime role and DML on the exact table
names in `infrastructure/schema.py::OWNED_TABLES`; do not grant public access or
use a login role shared with end users. The integration fixture intentionally
uses a non-superuser owner to prove that FORCE RLS also protects table owners.

All owned data tables use forced row-level security with the transaction-local
authenticated owner. Runtime operations still validate that sessions and tasks
belong to that owner. Setting a SQL owner context is trusted application behavior,
not a credential for direct untrusted database clients. PostgreSQL advisory locks
serialize one owner's writes across API processes; different users can proceed
concurrently. Reads use a consistent read-only snapshot. Queries, lock waits and
in-process connections have explicit bounds; no singleton SQLite writer is used.

For rollback, stop new memory writes and disable its clients while retaining the
schema for investigation or restoration. There is no automatic destructive down
migration. Before a schema upgrade, take a consistent PostgreSQL backup of this
schema and rehearse restoration on an isolated database. Existing business API
and Run contracts remain unchanged.

## Access and lifecycle

- Every API requires a verified platform principal even when legacy platform
  session enforcement is disabled. A claimed owner in the request is rejected.
- Data is private to the authenticated user. An administrator does not obtain an
  implicit cross-user memory read. `viewer` is read-only.
- A session cannot use another session's task. Searches are scoped before
  matching content; parent user/session scope is included only when requested.
- Project sharing and project membership ACLs are not introduced by this module.
- Writes require a stable idempotency key. Reusing it for different content is a
  conflict. Updates require the current integer revision.
- A stale update creates a persistent conflict; the owner can explicitly keep
  current content or accept the proposed content against the latest revision.
- Context snapshots pin memory revisions and a content digest. Deleting a memory
  makes dependent snapshots unusable; old context cannot bypass deletion.
- Expired memories remain unavailable to reads and search, but their owner may
  still explicitly erase them with the last known revision.
- Source references are provenance supplied with a memory, not authorization or
  proof that the referenced business entity was verified. No arbitrary URL or
  filesystem source fetch is performed.

Context size is bounded in characters. This module has no model-specific token
counter, so `budgetChars` is not a token-limit guarantee. Search uses PostgreSQL
lexical matching, including bounded substring matching for Chinese text; it is
not embedding/semantic similarity search. Semantic is a memory category.

## HTTP contract

Routes are mounted under `/api/v1/agent`. Responses use the existing platform
`{code,message,data,traceId}` envelope and `Cache-Control: no-store`. Creation,
mutation, context building and recovery require one `Idempotency-Key` header.
Canonical UUID path/body IDs and strict request models reject unknown fields.
The actor comes only from the current platform login session. Neither imports
nor router registration opens a PostgreSQL connection; unconfigured memory
requests return 503 after authentication, while the rest of the platform can
continue to start.

Each memory request receives a server-generated `traceId` before authentication.
The same ID accompanies database-failure logs across the worker-thread boundary;
request metadata is reset when the request exits. PostgreSQL failures keep the
existing sanitized 503 response. Server logs contain only the event name, trace
ID, operation, exception class and validated SQLSTATE, without DSNs, SQL, request
content, actor identifiers or driver exception messages. Explicit CLI migration
failures have no HTTP trace ID. List-route OpenAPI metadata publishes the same
`limit` and `offset` defaults and bounds enforced after authentication.

| Method and route | Request / result |
| --- | --- |
| `POST /sessions` | `{title}` → private session |
| `GET /sessions` | `limit`, `offset` → private sessions |
| `GET /sessions/{id}` | session metadata |
| `POST /sessions/{id}/tasks` | `{title}` → session-owned Agent task |
| `GET /sessions/{id}/tasks` | `limit`, `offset` → tasks in this session |
| `POST /memories` | `{scope,sessionId?,taskId?,kind,content,status?,sourceRefs?,expiresAt?}` |
| `POST /memories/search` | `{scope,sessionId?,taskId?,query?,includeParents?,kinds?,limit?,offset?}` |
| `GET /memories/{id}` | current available memory |
| `PATCH /memories/{id}` | `{expectedRevision,content,sourceRefs?,expiresAt?}` → new revision |
| `POST /memories/{id}/confirm` | `{expectedRevision}` → active user-stated memory |
| `DELETE /memories/{id}` | `{expectedRevision}` → tombstone and content erasure |
| `GET /conflicts/{id}` | persistent proposed update and observed revision |
| `POST /conflicts/{id}/resolve` | `{expectedRevision,choice:"current"\|"proposed"}` |
| `POST /contexts` | `{sessionId,taskId?,query?,includeUser?,includeSession?,budgetChars?,limit?}` |
| `GET /contexts/{id}` | pinned snapshot or 412 when invalidated |
| `PUT /tasks/{id}/checkpoint` | `{expectedRevision,eventCursor,state}`; creation expects revision 0 |
| `GET /tasks/{id}/checkpoint` | persisted checkpoint |
| `POST /operations` | `{sessionId,taskId?,tool,payloadHash,contextId}` → prepared intent |
| `GET /operations/{id}` | latest operation metadata and supplied receipt |
| `POST /operations/{id}/dispatch` | `{expectedRevision}` → record dispatch after context recheck |
| `POST /operations/{id}/outcome` | `{expectedRevision,outcome,receipt}` |
| `POST /sessions/{id}/recover` | empty body → unresolved operations, dispatched becomes unknown |
| `GET /sessions/{id}/operations` | bounded `limit`/`offset` pages and total count, private to that session's owner |

`scope` is `user`, `session` or `task`; task scope requires both parent IDs.
`kind` is `working`, `episodic`, `semantic` or `procedural`. Sources remain marked
unverified. Status is initially `candidate` unless explicitly set to `active` by
the authenticated user. `expiresAt` is a timezone-qualified ISO timestamp.
An omitted update expiry keeps the existing value; explicit null removes it.
Search defaults to active, unexpired rows in the exact scope; `includeParents`
explicitly adds the current session/user scope, never another task.

Example request bodies, to send through the existing authenticated platform API
client (replace IDs with the returned private session/task IDs):

```json
{"scope":"task","sessionId":"<session-id>","taskId":"<task-id>","kind":"working","content":"Compare the two selected scene versions","status":"active"}
```

```json
{"scope":"task","sessionId":"<session-id>","taskId":"<task-id>","query":"scene versions","includeParents":false,"limit":20,"offset":0}
```

Expected errors include 401 for missing login, 403 for a read-only role attempting
a write, 404 for unavailable/cross-user objects, 409 for revision/idempotency/state
conflicts, 412 for stale contexts, 422 for invalid fields, 428 for a missing
idempotency key, and 503 for database/configuration failure. A stale memory update
returns a committed `data.conflictId`; resolve it against the current revision.
After recovery or completion, replaying an old dispatch receipt is rejected with
`operation_state_changed`; it is not permission to execute the tool again.

Tool-operation records capture an intent and a supplied receipt. The module does
not execute the tool or claim that a supplied receipt proves an external action.
An accepted `dispatched` operation becomes `unknown` on explicit recovery; a
`prepared` intent remains prepared. Recovery never replays a business write.
The future Executor must reconcile unknown operations against the owning
business service before making another side-effecting call.

Recovery changes at most 100 dispatched records per transaction and returns
`remainingDispatched`, `operationCount` and `truncated`. Use a new recovery key
for another recovery batch and the operations list to discover every record.
An idempotent recovery replay is a historical receipt: fetch each operation's
current state before making a decision. Every transition also checks revision.
Recovery is an explicit reconciliation step after the Executor/operator has
quiesced that execution. It is not an automatic liveness detector or an
execution lease; do not call it concurrently with an active tool dispatch.

No bearer token, service credential, raw private reasoning or certificate should
be submitted as memory. This module does not promise automatic secret discovery
inside arbitrary text. Content submitted to an external Planner remains subject
to that integration's separately reviewed data policy.

## Validation

From the platform service directory:

```powershell
python -B modules/platform/modules/agent_memory/deploy/check.py
python -B modules/platform/modules/agent_memory/deploy/check.py --test
```

The static check parses source without starting the platform or opening business
data. The test command removes inherited business environment settings. Real
PostgreSQL tests require `AW_HIL_MEMORY_TEST_DSN_FILE`, pointing to a separate
database whose name contains both `memory` and `test`. Its role must be
non-superuser and have no RLS bypass. The tests create unique owner IDs and never
truncate tables or drop a schema. Do not use a production database for tests.

The PostgreSQL suite checks forced RLS, CRUD, scoped search, cross-user/session/
task denial, idempotency, simultaneous compare-and-swap writers, persistent
conflicts, context invalidation, checkpoint reopening and unknown-result
recovery. A missing test DSN is an explicitly reported skip, not PostgreSQL
verification. Record the real command, database version and test results in the
delivery report.

Tests require the platform runtime requirements plus `httpx==0.28.1` for the
FastAPI TestClient. Install these in an isolated test virtual environment:

```powershell
python -m pip install -r requirements.txt httpx==0.28.1
```

Packaging uses the existing platform release:

```powershell
python -B modules/platform/modules/agent_memory/deploy/package.py --output release/platform-api.zip
```

Backups, credential rotation, retention periods, capacity targets and recovery
RPO/RTO must be configured and measured for the deployment environment. No
automatic background deletion or production availability guarantee is implied.
The confirmed offset pagination contract stops at 10000. Large histories and
high-fan-out context erasure need capacity validation and a future reviewed
cursor/retention policy; this implementation does not silently change that
contract or claim unbounded enumeration.
