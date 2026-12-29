# Agent memory implementation baseline

This records the scope confirmed in this conversation: PostgreSQL persistence;
isolation by user, Agent session and Agent task; memory read/write/retrieval;
context snapshots; conflicts; recovery; tests; Planner and Executor integration
contracts. A complete business Agent, external model integration and vehicle
control are excluded. The earlier SQLite proposal was superseded by PostgreSQL.

## Ownership and integration

The implementation belongs to the platform-api process under
`modules/platform/modules/agent_memory`. It reuses platform principals, the router
factory, module manifests and the platform release builder. No new listening
port, credential system, CARLA writer or Run data store is introduced.

Agent session/task IDs are independent of login tokens, test tasks, CARLA Runs,
algorithm leases and HIL sessions. `scope` is `user`, `session` or `task`;
`kind` is `working`, `episodic`, `semantic` or `procedural`. Project sharing is
not implied by a project reference. Source references remain unverified
provenance, and memory text does not grant tool authority.

## Confirmed contracts

The versioned request contracts are defined by
`agent_memory/contracts/requests.py`; routes and OpenAPI metadata are defined by
`agent_memory/api/router.py`. Planner/Executor Protocols are published through
`agent_memory/api/ports.py`. The module README lists every endpoint and field.
Runtime authentication precedes bounded request-body processing. A client cannot
choose its owner ID. Viewer access is read-only; administrators do not gain an
implicit cross-user content read.

The platform router resolves the PostgreSQL service from its configured DSN file
on first authenticated use. Integration acceptance covers this default factory,
existing platform authentication and route coexistence, rather than only an
injected memory service. Each HTTP request owns its diagnostic trace metadata;
worker-thread database failures can be correlated without logging memory text,
credentials, SQL parameters or user identifiers. Query documentation and runtime
pagination share the confirmed bounds without changing the version 1 contract.

## Persistence and consistency

`aw_hil_memory` is an independent PostgreSQL schema with explicit versioned
migration. Requests do not create tables or fall back to process memory. Forced
owner RLS and composite foreign keys complement owner predicates. Transaction
advisory locks serialize each user's writes across processes; integer revisions
provide compare-and-swap. Content, revisions, audit metadata and stable receipts
commit together. Reads use repeatable-read snapshots.

Context snapshots pin memory revisions and a digest. A changed, deleted or
expired source makes the snapshot unusable. Expiry hides content but does not
remove the owner's ability to delete it. Explicit deletion erases canonical,
revision, conflict, context and related idempotency text copies. Independently
copied text and old backups require separate lifecycle policies.

Tool operations store intents and submitted receipts only. A dispatched intent
becomes UNKNOWN on explicit recovery; no tool is invoked or replayed. Recovery
requires the future Executor/operator to first quiesce the corresponding
execution and reconcile against the authoritative business service. It is not
an automatic heartbeat or execution-lease replacement.

## Bounded capabilities and production gates

Search is PostgreSQL lexical/literal lookup rather than embedding similarity.
Context budgets are characters rather than model tokens. Source verification,
automatic extraction, summarization, project ACLs and background retention jobs
are outside the confirmed implementation scope.

Request sizes, statement/lock waits, per-process connections and pagination are
bounded. The current offset contract stops at 10000; deployments must account
for that enumeration limit. Large context fan-out during erasure, retention,
capacity, backup restoration, remote TLS and RPO/RTO require deployment-specific
acceptance. Changing pagination or adding an execution lease needs a separate
contract/design decision rather than an implicit implementation change.

Use separate migration and DML runtime roles; the runtime role must not own
tables, be a superuser or have BYPASSRLS. DSN files remain outside the repository.
Remote database connections require verified TLS. See platform DEPLOY.md and
the module README for activation and rollback boundaries.
