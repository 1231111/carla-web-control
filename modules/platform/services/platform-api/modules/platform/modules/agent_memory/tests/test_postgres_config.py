"""Connection policy and transaction guards without a listener or credentials."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from . import bootstrap  # noqa: F401
from ..domain.errors import MemoryError
from ..infrastructure.postgres import PostgresStore
from ..infrastructure.schema import SCHEMA, VERSION


class PostgresConfigurationTests(unittest.TestCase):
    def check_rejected(self, dsn, environment=None):
        # libpq defaults are part of the threat boundary. No fixture should
        # inherit a real service-file entry or database endpoint.
        with patch.dict(os.environ, environment or {}, clear=True), \
                patch("psycopg.connect") as connect:
            with self.assertRaises(MemoryError) as caught:
                PostgresStore(dsn)._connect()
            self.assertEqual(caught.exception.status, 503)
            connect.assert_not_called()

    def test_missing_host_cannot_inherit_remote_libpq_host(self):
        for environment in ({}, {"PGHOST": "database.example.invalid"},
                            {"PGHOSTADDR": "192.0.2.1"}):
            with self.subTest(environment=environment):
                self.check_rejected("dbname=memory_test", environment)

    def test_service_file_cannot_hide_a_remote_unverified_endpoint(self):
        self.check_rejected("service=fixture dbname=memory_test")
        self.check_rejected("host=localhost dbname=memory_test", {"PGSERVICE": "fixture"})

    def test_hostaddr_cannot_turn_local_name_into_remote_plaintext_connection(self):
        self.check_rejected("host=localhost hostaddr=192.0.2.1 dbname=memory_test sslmode=disable")
        self.check_rejected("host=localhost dbname=memory_test sslmode=disable", {"PGHOSTADDR": "192.0.2.1"})
        self.check_rejected("host=localhost hostaddr='' dbname=memory_test sslmode=disable",
                            {"PGHOSTADDR": "192.0.2.1"})

    def test_unix_socket_prefix_cannot_hide_a_remote_fallback_host(self):
        self.check_rejected("host=/tmp,database.example.invalid dbname=memory_test sslmode=disable")

    def test_remote_database_requires_explicit_verify_full(self):
        for mode in ("disable", "allow", "prefer", "require", "verify-ca"):
            with self.subTest(mode=mode):
                self.check_rejected("host=database.example.invalid dbname=memory_test sslmode=" + mode)

    def test_loopback_and_verified_remote_have_bounded_driver_connection(self):
        for dsn in ("host=127.0.0.1 dbname=memory_test",
                    "host=127.0.0.1 hostaddr=127.0.0.1 dbname=memory_test",
                    "host=database.example.invalid dbname=memory_test sslmode=verify-full"):
            with self.subTest(dsn=dsn), patch.dict(os.environ, {}, clear=True), \
                    patch("psycopg.connect") as connect:
                result = PostgresStore(dsn)._connect()
                self.assertIs(result, connect.return_value)
                connect.assert_called_once()
                self.assertEqual(connect.call_args.kwargs["connect_timeout"], 5)
                self.assertEqual(connect.call_args.kwargs["application_name"], "aw-hil-agent-memory")

    @contextmanager
    def transaction(self, *, role=None, versions=None):
        store = PostgresStore("host=localhost dbname=memory_test")
        connection = MagicMock()
        connection.__enter__.return_value = connection
        role = role or {"rolsuper": False, "rolbypassrls": False}
        if versions is None:
            versions = [{"version": VERSION, "checksum": hashlib.sha256(SCHEMA.encode()).hexdigest()}]

        def execute(query, params=None):
            if "FROM pg_roles" in query:
                return SimpleNamespace(fetchone=lambda: role)
            if "FROM aw_hil_memory.schema_version" in query:
                return SimpleNamespace(fetchall=lambda: versions)
            return MagicMock()

        connection.execute.side_effect = execute
        with patch.object(store, "_connect", return_value=connection):
            yield store, connection

    def test_superuser_or_bypassrls_role_is_rejected_before_application_query(self):
        for role in ({"rolsuper": True, "rolbypassrls": False},
                     {"rolsuper": False, "rolbypassrls": True}):
            with self.subTest(role=role), self.transaction(role=role) as (store, connection):
                with self.assertRaises(MemoryError) as caught:
                    with store.session("fixture-user"):
                        self.fail("unsafe role reached application transaction")
                self.assertEqual(caught.exception.reason, "memory_role_invalid")
                self.assertEqual(connection.execute.call_count, 1)

    def test_schema_version_or_checksum_mismatch_does_not_yield_database(self):
        variants = ([], [{"version": VERSION + 1, "checksum": "wrong"}],
                    [{"version": VERSION, "checksum": "wrong"}])
        for versions in variants:
            with self.subTest(versions=versions), self.transaction(versions=versions) as (store, _):
                with self.assertRaises(MemoryError) as caught:
                    with store.session("fixture-user"):
                        self.fail("incompatible schema reached application transaction")
                self.assertEqual(caught.exception.reason, "memory_schema_mismatch")

    def test_read_transaction_is_repeatable_and_sets_owner_and_timeouts(self):
        with self.transaction() as (store, connection):
            with store.session("fixture-user", repeatable=True) as opened:
                self.assertIs(opened, connection)
            calls = connection.execute.call_args_list
            self.assertEqual(calls[0].args[0], "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            owner = next(call for call in calls if "set_config" in call.args[0])
            self.assertEqual(owner.args[1], ("fixture-user",))
            statements = [call.args[0] for call in calls]
            self.assertIn("SET LOCAL statement_timeout='5s'", statements)
            self.assertIn("SET LOCAL lock_timeout='2s'", statements)
            self.assertIn("SET LOCAL idle_in_transaction_session_timeout='10s'", statements)

    def test_transaction_database_failure_logs_only_safe_metadata(self):
        from psycopg.errors import SerializationFailure

        marker = "private-query-and-parameter-must-not-be-logged"
        with self.transaction() as (store, _), \
                self.assertLogs("agent_memory.postgres", level="ERROR") as captured:
            with self.assertRaises(MemoryError) as caught:
                with store.session("fixture-user"):
                    raise SerializationFailure(marker)
        self.assertEqual(caught.exception.reason, "memory_store_unavailable")
        self.assertNotIn(marker, str(caught.exception))
        record = captured.records[0]
        self.assertIsNone(record.exc_info)
        data = json.loads(record.getMessage())
        self.assertEqual(data, {"event": "memory_database_failure", "traceId": None,
                                "operation": "write", "exceptionType": "SerializationFailure",
                                "sqlstate": "40001"})
        self.assertNotIn(marker, captured.output[0])
        self.assertNotIn("fixture-user", captured.output[0])

    def test_migration_failure_logs_safe_metadata_without_database_configuration(self):
        from psycopg import OperationalError

        store = PostgresStore("host=localhost dbname=memory_test")
        marker = "private-connection-detail-must-not-be-logged"
        with patch.object(store, "_connect", side_effect=OperationalError(marker)), \
                self.assertLogs("agent_memory.postgres", level="ERROR") as captured:
            with self.assertRaises(MemoryError) as caught:
                store.migrate()
        self.assertEqual(caught.exception.reason, "memory_migration_failed")
        data = json.loads(captured.records[0].getMessage())
        self.assertEqual(data, {"event": "memory_database_failure", "traceId": None,
                                "operation": "schema.migrate", "exceptionType": "OperationalError",
                                "sqlstate": None})
        self.assertNotIn(marker, captured.output[0])
        self.assertNotIn("memory_test", captured.output[0])

    def test_unexpected_sqlstate_is_omitted_from_database_diagnostics(self):
        import psycopg

        class InvalidStateError(psycopg.OperationalError):
            sqlstate = "untrusted-state-must-not-be-logged"

        store = PostgresStore("host=localhost dbname=memory_test")
        with patch.object(store, "_connect", side_effect=InvalidStateError("private detail")), \
                self.assertLogs("agent_memory.postgres", level="ERROR") as captured:
            with self.assertRaises(MemoryError):
                with store.session("fixture-user"):
                    self.fail("failed connection reached transaction")
        data = json.loads(captured.records[0].getMessage())
        self.assertIsNone(data["sqlstate"])
        self.assertNotIn(InvalidStateError.sqlstate, captured.output[0])
        self.assertNotIn("private detail", captured.output[0])


if __name__ == "__main__":
    unittest.main()
