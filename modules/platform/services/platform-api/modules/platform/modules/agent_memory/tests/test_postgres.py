"""Real PostgreSQL contract tests; never select a production DSN or delete shared data."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import threading
import unittest
from uuid import uuid4

from . import bootstrap  # noqa: F401 -- does not import the platform application


class PostgresMemoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configured = os.environ.get("AW_HIL_MEMORY_TEST_DSN_FILE")
        if not configured:
            raise unittest.SkipTest("Set AW_HIL_MEMORY_TEST_DSN_FILE to a dedicated test database")
        import psycopg
        cls.dsn = Path(configured).read_text(encoding="utf8").strip()
        with psycopg.connect(cls.dsn) as connection:
            database, superuser, bypass = connection.execute(
                "SELECT current_database(), rolsuper, rolbypassrls FROM pg_roles WHERE rolname=current_user"
            ).fetchone()
        if "memory" not in database.lower() or "test" not in database.lower():
            raise RuntimeError("Refusing PostgreSQL tests outside an explicitly named memory test database")
        if superuser or bypass:
            raise RuntimeError("RLS tests require a non-superuser role without BYPASSRLS")
        from ..infrastructure.postgres import PostgresStore
        from ..application.service import MemoryService
        from ..domain.errors import MemoryError
        cls.store_type, cls.service_type, cls.memory_error = PostgresStore, MemoryService, MemoryError
        cls.store_type(cls.dsn).migrate()

    def setUp(self):
        # Every test owns unique users and objects; no TRUNCATE or bulk cleanup.
        self.service = self.service_type(self.store_type(self.dsn))
        self.actor = {"id": "memory-test-" + uuid4().hex, "role": "operator"}
        self.other = {"id": "memory-test-" + uuid4().hex, "role": "operator"}
        self.session = self.service.create_session(self.actor, {"title": "test session"}, self.key())
        self.task = self.service.create_task(self.actor, self.session["id"], {"title": "task A"}, self.key())

    @staticmethod
    def key():
        return "test-" + uuid4().hex

    def memory(self, content="制动算法校验结果", **changes):
        data = {"scope": "task", "sessionId": self.session["id"], "taskId": self.task["id"],
                "kind": "semantic", "content": content, "status": "active", "sourceRefs": []}
        data.update(changes)
        return self.service.create_memory(self.actor, data, self.key())

    def search(self, **changes):
        query = {"scope": "task", "sessionId": self.session["id"], "taskId": self.task["id"],
                 "query": "", "includeParents": False, "limit": 20, "offset": 0}
        query.update(changes)
        return self.service.search(self.actor, query)

    def error(self, status, callback):
        with self.assertRaises(self.memory_error) as caught:
            callback()
        self.assertEqual(caught.exception.status, status)
        return caught.exception

    def test_postgres_migration_is_repeatable_and_rls_is_forced(self):
        import psycopg
        self.store_type(self.dsn).migrate()
        with psycopg.connect(self.dsn) as connection:
            tables = connection.execute(
                "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class c "
                "JOIN pg_namespace n ON n.oid=c.relnamespace "
                "WHERE n.nspname='aw_hil_memory' AND c.relkind='r'"
            ).fetchall()
        secured = [row for row in tables if row[1]]
        self.assertTrue(secured, "User data must be protected by PostgreSQL RLS")
        self.assertTrue(all(row[2] for row in secured), "Table owners must also obey RLS")
        created = self.memory()
        with self.store_type(self.dsn).session(self.other["id"]) as connection:
            # Bypass the service's owner predicate to verify the database boundary itself.
            for table, _, _ in secured:
                from psycopg import sql
                records = connection.execute(sql.SQL("SELECT * FROM aw_hil_memory.{} WHERE owner_id=%s").format(
                    sql.Identifier(table)), (self.actor["id"],)).fetchall()
                self.assertEqual(records, [], table)
        self.assertIsNotNone(created["id"])

    def test_transaction_rollback_and_cross_owner_write_rejection(self):
        identifier = str(uuid4())
        store = self.store_type(self.dsn)
        with self.assertRaisesRegex(RuntimeError, "injected rollback"):
            with store.session(self.actor["id"]) as connection:
                connection.execute("INSERT INTO aw_hil_memory.sessions(owner_id,id,title) VALUES(%s,%s,%s)",
                                   (self.actor["id"], identifier, "uncommitted"))
                raise RuntimeError("injected rollback")
        with store.session(self.actor["id"]) as connection:
            self.assertIsNone(connection.execute(
                "SELECT id FROM aw_hil_memory.sessions WHERE id=%s", (identifier,)).fetchone())
        with self.assertRaises(self.memory_error):
            with store.session(self.actor["id"]) as connection:
                connection.execute("INSERT INTO aw_hil_memory.sessions(owner_id,id,title) VALUES(%s,%s,%s)",
                                   (self.other["id"], str(uuid4()), "forged owner"))

    def test_crud_search_and_reopen_preserve_memory(self):
        created = self.memory("release checklist includes 中文验证")
        reopened = self.service_type(self.store_type(self.dsn))
        self.assertEqual(reopened.get_memory(self.actor, created["id"])["content"], created["content"])
        rows = self.search(query="中文验证")["memories"]
        self.assertIn(created["id"], [row["id"] for row in rows])
        updated = self.service.update_memory(self.actor, created["id"], {
            "expectedRevision": created["revision"], "content": "修订后的校验结果"}, self.key())
        self.assertGreater(updated["revision"], created["revision"])
        self.assertEqual(reopened.get_memory(self.actor, created["id"])["content"], "修订后的校验结果")
        self.service.forget_memory(self.actor, created["id"], {"expectedRevision": updated["revision"]}, self.key())
        self.error(404, lambda: self.service.get_memory(self.actor, created["id"]))
        self.assertNotIn(created["id"], [row["id"] for row in self.search()["memories"]])

    def test_owner_session_and_task_boundaries(self):
        created = self.memory()
        self.error(404, lambda: self.service.get_memory(self.other, created["id"]))
        second = self.service.create_task(self.actor, self.session["id"], {"title": "task B"}, self.key())
        self.assertEqual(self.search(taskId=second["id"])["memories"], [])
        other_session = self.service.create_session(self.actor, {"title": "second session"}, self.key())
        self.error(404, lambda: self.search(sessionId=other_session["id"]))
        self.error(404, lambda: self.service.create_task(self.other, self.session["id"], {"title": "forged"}, self.key()))

    def test_parent_scopes_are_included_only_when_explicitly_requested(self):
        task_memory = self.memory("task-only")
        session_memory = self.memory("session-parent", scope="session", taskId=None)
        user_memory = self.memory("user-parent", scope="user", sessionId=None, taskId=None)
        self.assertEqual({row["id"] for row in self.search()["memories"]}, {task_memory["id"]})
        self.assertEqual({row["id"] for row in self.search(includeParents=True)["memories"]},
                         {task_memory["id"], session_memory["id"], user_memory["id"]})

    def test_interleaved_task_snapshots_and_checkpoints_keep_independent_state(self):
        task_a_memory = self.memory("only-task-a-constraint")
        task_b = self.service.create_task(self.actor, self.session["id"], {"title": "task B"}, self.key())
        task_b_memory = self.memory("only-task-b-constraint", taskId=task_b["id"])
        shared = self.memory("shared-session-constraint", scope="session", taskId=None)
        contexts = {}
        for task, own_memory, foreign_memory in (
                (task_b, task_b_memory, task_a_memory), (self.task, task_a_memory, task_b_memory)):
            context = self.service.build_context(self.actor, {
                "sessionId": self.session["id"], "taskId": task["id"], "includeUser": False}, self.key())
            contexts[task["id"]] = context
            self.assertEqual({item["memoryId"] for item in context["memoryRevisions"]},
                             {own_memory["id"], shared["id"]})
            self.assertIn(own_memory["content"], context["content"])
            self.assertNotIn(foreign_memory["content"], context["content"])
            self.service.put_checkpoint(self.actor, task["id"], {
                "expectedRevision": 0, "eventCursor": 0,
                "state": {"contextId": context["id"], "taskMarker": task["id"]}}, self.key())
        reopened = self.service_type(self.store_type(self.dsn))
        for task in (self.task, task_b):
            state = reopened.get_checkpoint(self.actor, task["id"])["state"]
            self.assertEqual(state, {"contextId": contexts[task["id"]]["id"], "taskMarker": task["id"]})
            self.error(404, lambda: reopened.get_checkpoint(self.other, task["id"]))
        self.service.update_memory(self.actor, task_b_memory["id"], {
            "expectedRevision": task_b_memory["revision"], "content": "revised-task-b-constraint"}, self.key())
        self.error(412, lambda: reopened.get_context(self.actor, contexts[task_b["id"]]["id"]))
        self.assertEqual(reopened.get_context(self.actor, contexts[self.task["id"]]["id"])["sha256"],
                         contexts[self.task["id"]]["sha256"])

    def test_interleaved_operations_reconcile_per_task_and_recover_only_selected_session(self):
        task_b = self.service.create_task(self.actor, self.session["id"], {"title": "task B"}, self.key())
        other_session = self.service.create_session(self.actor, {"title": "other session"}, self.key())
        other_task = self.service.create_task(self.actor, other_session["id"], {"title": "other task"}, self.key())
        operations, requests = {}, {}
        for session, task in ((self.session, self.task), (self.session, task_b), (other_session, other_task)):
            context = self.service.build_context(self.actor, {
                "sessionId": session["id"], "taskId": task["id"],
                "includeUser": False, "includeSession": False}, self.key())
            request = {"sessionId": session["id"], "taskId": task["id"],
                       "tool": "fixture.unexecuted", "payloadHash": "a" * 64, "contextId": context["id"]}
            requests[task["id"]] = request
            prepared = self.service.prepare_operation(self.actor, request, self.key())
            operations[task["id"]] = self.service.dispatch_operation(self.actor, prepared["id"], {
                "expectedRevision": prepared["revision"]}, self.key())
        second_a = self.service.prepare_operation(self.actor, requests[self.task["id"]], self.key())
        blocked = self.error(409, lambda: self.service.dispatch_operation(self.actor, second_a["id"], {
            "expectedRevision": second_a["revision"]}, self.key()))
        self.assertEqual(blocked.reason, "operation_reconciliation_required")
        self.error(404, lambda: self.service.recover(self.other, self.session["id"], self.key()))
        reopened = self.service_type(self.store_type(self.dsn))
        recovered = reopened.recover(self.actor, self.session["id"], self.key())
        self.assertEqual(recovered["recovered"], 2)
        pending = {row["id"]: row for row in recovered["operations"]}
        for task in (self.task, task_b):
            self.assertEqual(pending[operations[task["id"]]["id"]]["status"], "unknown")
        self.assertEqual(pending[second_a["id"]]["status"], "prepared")
        self.assertEqual(reopened.get_operation(self.actor, operations[other_task["id"]]["id"])["status"], "dispatched")
        unknown_a = pending[operations[self.task["id"]]["id"]]
        reopened.finish_operation(self.actor, unknown_a["id"], {
            "expectedRevision": unknown_a["revision"], "outcome": "confirmed",
            "receipt": {"readbackId": "fixture-only"}}, self.key())
        next_a = reopened.dispatch_operation(self.actor, second_a["id"], {
            "expectedRevision": second_a["revision"]}, self.key())
        self.assertEqual(next_a["status"], "dispatched")
        self.assertEqual(reopened.get_operation(self.actor, operations[task_b["id"]]["id"])["status"], "unknown")

    def test_candidates_need_confirmation_and_query_text_is_not_sql(self):
        candidate = self.memory("candidate report", status="candidate")
        self.assertNotIn(candidate["id"], [row["id"] for row in self.search()["memories"]])
        confirmed = self.service.confirm_memory(self.actor, candidate["id"], {
            "expectedRevision": candidate["revision"]}, self.key())
        self.assertEqual(confirmed["status"], "active")
        self.assertIn(candidate["id"], [row["id"] for row in self.search(query="candidate")["memories"]])
        self.assertEqual(self.search(query="' OR 1=1 --")["memories"], [])

    def test_same_idempotency_key_returns_original_and_rejects_changed_payload(self):
        key = self.key()
        original = self.service.create_session(self.actor, {"title": "stable"}, key)
        self.assertEqual(self.service.create_session(self.actor, {"title": "stable"}, key), original)
        self.error(409, lambda: self.service.create_session(self.actor, {"title": "different"}, key))

    def test_concurrent_revision_updates_have_one_winner(self):
        created = self.memory()
        barrier = threading.Barrier(2)
        def update(index):
            service = self.service_type(self.store_type(self.dsn))
            barrier.wait(timeout=10)
            try:
                result = service.update_memory(self.actor, created["id"], {
                    "expectedRevision": created["revision"], "content": f"writer {index}"}, self.key())
                return (200, result)
            except self.memory_error as exc:
                return (exc.status, exc)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(update, (1, 2)))
        self.assertEqual(sorted(result[0] for result in results), [200, 409])
        self.assertEqual(self.service.get_memory(self.actor, created["id"])["revision"], created["revision"] + 1)

    def test_context_is_immutable_and_invalidated_by_deleted_memory(self):
        created = self.memory("context evidence")
        context = self.service.build_context(self.actor, {
            "sessionId": self.session["id"], "taskId": self.task["id"], "query": "",
            "includeUser": True, "includeSession": True, "budgetChars": 16000, "limit": 20}, self.key())
        self.assertEqual(self.service.get_context(self.actor, context["id"])["sha256"], context["sha256"])
        self.error(404, lambda: self.service.get_context(self.other, context["id"]))
        self.service.forget_memory(self.actor, created["id"], {"expectedRevision": created["revision"]}, self.key())
        self.error(412, lambda: self.service.get_context(self.actor, context["id"]))

    def test_forgetting_erases_historical_content_and_idempotency_copies(self):
        secret = "fixture-erasure-" + uuid4().hex
        created = self.memory(secret)
        updated = self.service.update_memory(self.actor, created["id"], {
            "expectedRevision": created["revision"], "content": secret + " updated"}, self.key())
        self.error(409, lambda: self.service.update_memory(self.actor, created["id"], {
            "expectedRevision": created["revision"], "content": secret + " proposed"}, self.key()))
        context = self.service.build_context(self.actor, {
            "sessionId": self.session["id"], "taskId": self.task["id"], "query": "",
            "includeUser": False, "includeSession": False, "budgetChars": 16000, "limit": 20}, self.key())
        self.service.forget_memory(self.actor, created["id"], {"expectedRevision": updated["revision"]}, self.key())
        with self.store_type(self.dsn).session(self.actor["id"]) as connection:
            rows = connection.execute("SELECT content FROM aw_hil_memory.revisions WHERE memory_id=%s",
                                      (created["id"],)).fetchall()
            self.assertTrue(rows)
            self.assertTrue(all(row["content"] is None for row in rows))
            self.assertTrue(all(row["proposed"] is None for row in connection.execute(
                "SELECT proposed FROM aw_hil_memory.conflicts WHERE memory_id=%s", (created["id"],)).fetchall()))
            self.assertIsNone(connection.execute("SELECT content FROM aw_hil_memory.contexts WHERE id=%s",
                                                (context["id"],)).fetchone()["content"])
            count = connection.execute("SELECT count(*) AS count FROM aw_hil_memory.receipts WHERE result::text LIKE %s",
                                       ("%" + secret + "%",)).fetchone()["count"]
            self.assertEqual(count, 0)

    def test_checkpoint_survives_a_new_service_and_cas_prevents_overwrite(self):
        checkpoint = self.service.put_checkpoint(self.actor, self.task["id"], {
            "expectedRevision": 0, "eventCursor": 0, "state": {"nextStep": "read-report"}}, self.key())
        reopened = self.service_type(self.store_type(self.dsn))
        self.assertEqual(reopened.get_checkpoint(self.actor, self.task["id"])["state"], checkpoint["state"])
        self.error(409, lambda: reopened.put_checkpoint(self.actor, self.task["id"], {
            "expectedRevision": 0, "eventCursor": 0, "state": {}}, self.key()))

    def test_persistent_conflict_can_accept_proposed_content(self):
        original = self.memory("original")
        current = self.service.update_memory(self.actor, original["id"], {
            "expectedRevision": original["revision"], "content": "current"}, self.key())
        conflict = self.error(409, lambda: self.service.update_memory(self.actor, original["id"], {
            "expectedRevision": original["revision"], "content": "proposed"}, self.key()))
        conflict_id = conflict.details["conflictId"]
        reopened = self.service_type(self.store_type(self.dsn))
        self.assertEqual(reopened.get_conflict(self.actor, conflict_id)["id"], conflict_id)
        self.error(404, lambda: reopened.get_conflict(self.other, conflict_id))
        resolved = reopened.resolve_conflict(self.actor, conflict_id, {
            "expectedRevision": current["revision"], "choice": "proposed"}, self.key())
        self.assertEqual(resolved["content"], "proposed")
        self.assertGreater(resolved["revision"], current["revision"])

    def test_recovery_marks_dispatched_unknown_and_does_not_dispatch_prepared(self):
        context = self.service.build_context(self.actor, {
            "sessionId": self.session["id"], "taskId": self.task["id"], "query": "",
            "includeUser": True, "includeSession": True, "budgetChars": 16000, "limit": 20}, self.key())
        payload = {"sessionId": self.session["id"], "taskId": self.task["id"],
                   "tool": "fixture.read-report", "payloadHash": "a" * 64, "contextId": context["id"]}
        prepared = self.service.prepare_operation(self.actor, payload, self.key())
        dispatched = self.service.prepare_operation(self.actor, payload, self.key())
        self.service.dispatch_operation(self.actor, dispatched["id"], {
            "expectedRevision": dispatched["revision"]}, self.key())
        reopened = self.service_type(self.store_type(self.dsn))
        result = reopened.recover(self.actor, self.session["id"], self.key())
        operations = {row["id"]: row for row in result["operations"]}
        self.assertEqual(operations[prepared["id"]]["status"], "prepared")
        self.assertEqual(operations[dispatched["id"]]["status"], "unknown")
        self.assertEqual(result["recovered"], 1)
        again = reopened.recover(self.actor, self.session["id"], self.key())
        self.assertEqual(again["recovered"], 0)
        self.error(409, lambda: reopened.dispatch_operation(self.actor, prepared["id"], {
            "expectedRevision": prepared["revision"]}, self.key()))
        unknown = operations[dispatched["id"]]
        self.error(409, lambda: reopened.finish_operation(self.actor, unknown["id"], {
            "expectedRevision": unknown["revision"], "outcome": "confirmed", "receipt": {}}, self.key()))
        confirmed = reopened.finish_operation(self.actor, unknown["id"], {
            "expectedRevision": unknown["revision"], "outcome": "confirmed", "receipt": {"readbackId": "fixture"}}, self.key())
        self.assertEqual(confirmed["status"], "confirmed")
        reopened.dispatch_operation(self.actor, prepared["id"], {"expectedRevision": prepared["revision"]}, self.key())

    def test_operation_rejects_context_from_another_task_and_stale_context(self):
        memory = self.memory("pinned source")
        context = self.service.build_context(self.actor, {
            "sessionId": self.session["id"], "taskId": self.task["id"], "query": "",
            "includeUser": False, "includeSession": False, "budgetChars": 16000, "limit": 20}, self.key())
        second = self.service.create_task(self.actor, self.session["id"], {"title": "task B"}, self.key())
        data = {"sessionId": self.session["id"], "taskId": second["id"], "tool": "fixture.read",
                "payloadHash": "a" * 64, "contextId": context["id"]}
        self.error(409, lambda: self.service.prepare_operation(self.actor, data, self.key()))
        data["taskId"] = self.task["id"]
        operation = self.service.prepare_operation(self.actor, data, self.key())
        self.service.update_memory(self.actor, memory["id"], {
            "expectedRevision": memory["revision"], "content": "source changed"}, self.key())
        self.error(412, lambda: self.service.dispatch_operation(self.actor, operation["id"], {
            "expectedRevision": operation["revision"]}, self.key()))

    def test_checkpoint_rejects_future_event_cursor(self):
        self.error(422, lambda: self.service.put_checkpoint(self.actor, self.task["id"], {
            "expectedRevision": 0, "eventCursor": 2**63 - 1, "state": {}}, self.key()))

    def test_stale_dispatch_receipt_cannot_be_replayed_after_recovery(self):
        context = self.service.build_context(self.actor, {
            "sessionId": self.session["id"], "taskId": self.task["id"], "query": "",
            "includeUser": False, "includeSession": False, "budgetChars": 256, "limit": 1}, self.key())
        operation = self.service.prepare_operation(self.actor, {
            "sessionId": self.session["id"], "taskId": self.task["id"], "tool": "fixture.read",
            "payloadHash": "a" * 64, "contextId": context["id"]}, self.key())
        key = self.key()
        request = {"expectedRevision": operation["revision"]}
        dispatched = self.service.dispatch_operation(self.actor, operation["id"], request, key)
        self.assertEqual(self.service.dispatch_operation(self.actor, operation["id"], request, key), dispatched)
        self.service.recover(self.actor, self.session["id"], self.key())
        error = self.error(409, lambda: self.service.dispatch_operation(self.actor, operation["id"], request, key))
        self.assertEqual(error.reason, "operation_state_changed")

    def test_expiry_blocks_get_search_context_and_idempotent_creation_replay(self):
        key = self.key()
        request = {"scope": "task", "sessionId": self.session["id"], "taskId": self.task["id"],
                   "kind": "working", "status": "active", "content": "expires soon",
                   "expiresAt": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()}
        created = self.service.create_memory(self.actor, request, key)
        context = self.service.build_context(self.actor, {
            "sessionId": self.session["id"], "taskId": self.task["id"], "query": "",
            "includeUser": False, "includeSession": False, "budgetChars": 16000, "limit": 20}, self.key())
        # Advance only this isolated fixture's effective expiry; no timing sleeps.
        with self.store_type(self.dsn).session(self.actor["id"]) as connection:
            connection.execute("UPDATE aw_hil_memory.memories SET expires_at=now()-interval '1 second' WHERE id=%s",
                               (created["id"],))
        self.error(404, lambda: self.service.get_memory(self.actor, created["id"]))
        self.assertEqual(self.search()["memories"], [])
        self.error(412, lambda: self.service.get_context(self.actor, context["id"]))
        self.error(410, lambda: self.service.create_memory(self.actor, request, key))

    def test_literal_like_metacharacters_do_not_expand_search(self):
        ordinary = self.memory("plain content without punctuation")
        for literal in ("%", "_", "\\"):
            with self.subTest(literal=literal):
                stored = self.memory("literal marker " + literal)
                result = {row["id"] for row in self.search(query=literal)["memories"]}
                self.assertIn(stored["id"], result)
                self.assertNotIn(ordinary["id"], result)
                self.assertEqual(result, {stored["id"]})

    def test_expired_memory_can_still_be_erased_without_becoming_readable(self):
        marker = "expired-erasure-" + uuid4().hex
        created = self.memory(marker)
        context = self.service.build_context(self.actor, {
            "sessionId": self.session["id"], "taskId": self.task["id"]}, self.key())
        with self.store_type(self.dsn).session(self.actor["id"]) as connection:
            connection.execute("UPDATE aw_hil_memory.memories SET expires_at=now()-interval '1 second' WHERE id=%s",
                               (created["id"],))
        self.error(404, lambda: self.service.get_memory(self.actor, created["id"]))
        self.error(404, lambda: self.service.forget_memory(self.other, created["id"],
            {"expectedRevision": created["revision"]}, self.key()))
        self.error(409, lambda: self.service.forget_memory(self.actor, created["id"],
            {"expectedRevision": created["revision"] + 1}, self.key()))
        key = self.key()
        request = {"expectedRevision": created["revision"]}
        deleted = self.service.forget_memory(self.actor, created["id"], request, key)
        self.assertTrue(deleted["deleted"])
        self.assertEqual(self.service.forget_memory(self.actor, created["id"], request, key), deleted)
        self.error(412, lambda: self.service.get_context(self.actor, context["id"]))
        with self.store_type(self.dsn).session(self.actor["id"]) as connection:
            row = connection.execute("SELECT content,status FROM aw_hil_memory.memories WHERE id=%s",
                                     (created["id"],)).fetchone()
            self.assertEqual(row, {"content": None, "status": "tombstoned"})
            self.assertTrue(all(row["content"] is None for row in connection.execute(
                "SELECT content FROM aw_hil_memory.revisions WHERE memory_id=%s", (created["id"],)).fetchall()))
            self.assertEqual(connection.execute(
                "SELECT count(*) AS count FROM aw_hil_memory.receipts WHERE result::text LIKE %s",
                ("%" + marker + "%",)).fetchone()["count"], 0)

    def test_context_digest_rejects_direct_content_corruption(self):
        self.memory("valid snapshot content")
        context = self.service.build_context(self.actor, {
            "sessionId": self.session["id"], "taskId": self.task["id"], "query": "",
            "includeUser": False, "includeSession": False, "budgetChars": 16000, "limit": 20}, self.key())
        with self.store_type(self.dsn).session(self.actor["id"]) as connection:
            connection.execute("UPDATE aw_hil_memory.contexts SET content='tampered fixture' WHERE id=%s",
                               (context["id"],))
        error = self.error(503, lambda: self.service.get_context(self.actor, context["id"]))
        self.assertEqual(error.reason, "context_integrity_failed")

    def test_context_with_null_content_returns_stable_integrity_error(self):
        context = self.service.build_context(self.actor, {
            "sessionId": self.session["id"], "taskId": self.task["id"]}, self.key())
        with self.store_type(self.dsn).session(self.actor["id"]) as connection:
            connection.execute("UPDATE aw_hil_memory.contexts SET content=NULL WHERE id=%s", (context["id"],))
        error = self.error(503, lambda: self.service.get_context(self.actor, context["id"]))
        self.assertEqual(error.reason, "context_integrity_failed")

    def test_operation_listing_is_scoped_paginated_and_recovery_reports_truncation(self):
        context = self.service.build_context(self.actor, {
            "sessionId": self.session["id"], "taskId": self.task["id"], "query": "",
            "includeUser": False, "includeSession": False, "budgetChars": 256, "limit": 1}, self.key())
        identities = [str(uuid4()) for _ in range(101)]
        with self.store_type(self.dsn).session(self.actor["id"]) as connection:
            with connection.cursor() as cursor:
                cursor.executemany("INSERT INTO aw_hil_memory.operations(owner_id,id,session_id,task_id,context_id,tool,payload_hash,status,revision) "
                                   "VALUES(%s,%s,%s,%s,%s,'fixture.unexecuted',%s,'prepared',1)",
                                   [(self.actor["id"], identity, self.session["id"], self.task["id"], context["id"], "a" * 64)
                                    for identity in identities])
        first = self.service.list_operations(self.actor, self.session["id"], limit=100, offset=0)
        tail = self.service.list_operations(self.actor, self.session["id"], limit=100, offset=100)
        self.assertEqual((first["count"], len(first["operations"]), len(tail["operations"])), (101, 100, 1))
        self.assertEqual({row["id"] for row in first["operations"] + tail["operations"]}, set(identities))
        self.error(404, lambda: self.service.list_operations(self.other, self.session["id"]))
        other_session = self.service.create_session(self.actor, {"title": "other session"}, self.key())
        self.assertEqual(self.service.list_operations(self.actor, other_session["id"])["operations"], [])
        for limit, offset in ((0, 0), (101, 0), (10, -1), (10, 10001)):
            self.error(422, lambda: self.service.list_operations(self.actor, self.session["id"], limit=limit, offset=offset))
        recovered = self.service.recover(self.actor, self.session["id"], self.key())
        self.assertEqual((recovered["recovered"], recovered["remainingDispatched"], recovered["operationCount"]), (0, 0, 101))
        self.assertTrue(recovered["truncated"])
        self.assertEqual(len(recovered["operations"]), 100)
        self.assertTrue(all(row["status"] == "prepared" for row in recovered["operations"]))

    def test_real_http_postgres_memory_lifecycle(self):
        from types import SimpleNamespace
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from ..api.router import build_router

        current_actor = {**self.actor, "client": "platform"}
        runtime = SimpleNamespace(principal_from_request=lambda *_: current_actor, users={})
        app = FastAPI()
        app.include_router(build_router(runtime, self.service))
        def request(client, method, path, value=None):
            kwargs = {"headers": {"Idempotency-Key": self.key()}}
            if value is not None:
                kwargs["json"] = value
            return client.request(method, "/api/v1/agent" + path, **kwargs)
        with TestClient(app) as client:
            response = request(client, "POST", "/sessions", {"title": "HTTP session"})
            self.assertEqual(response.status_code, 200)
            session = response.json()["data"]
            response = request(client, "POST", "/sessions/" + session["id"] + "/tasks", {"title": "HTTP task"})
            self.assertEqual(response.status_code, 200)
            task = response.json()["data"]
            response = request(client, "POST", "/memories", {"scope": "task", "sessionId": session["id"],
                "taskId": task["id"], "kind": "working", "content": "HTTP 中文链路", "status": "active"})
            self.assertEqual(response.status_code, 200)
            memory = response.json()["data"]
            response = request(client, "POST", "/memories/search", {"scope": "task", "sessionId": session["id"],
                "taskId": task["id"], "query": "中文链路"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual([row["id"] for row in response.json()["data"]["memories"]], [memory["id"]])
            response = request(client, "POST", "/contexts", {"sessionId": session["id"], "taskId": task["id"]})
            self.assertEqual(response.status_code, 200)
            context = response.json()["data"]
            self.assertIn("HTTP 中文链路", context["content"])
            current_actor = {**self.other, "client": "platform"}
            self.assertEqual(request(client, "GET", "/memories/" + memory["id"]).status_code, 404)
            current_actor = {**self.actor, "client": "platform"}
            self.assertEqual(request(client, "DELETE", "/memories/" + memory["id"],
                                     {"expectedRevision": memory["revision"]}).status_code, 200)
            self.assertEqual(request(client, "GET", "/memories/" + memory["id"]).status_code, 404)
            self.assertEqual(request(client, "GET", "/contexts/" + context["id"]).status_code, 412)


if __name__ == "__main__":
    unittest.main()
