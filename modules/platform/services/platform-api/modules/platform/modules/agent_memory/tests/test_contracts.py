"""Pure request/policy regression tests; no database or platform startup."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import unittest

from . import bootstrap  # noqa: F401 -- locate only this service's source
from ..contracts import requests as c
from ..domain.errors import MemoryError
from ..domain.policy import (
    bounded_context, canonical_json, content_hash, filter_expired, is_expired,
    require_revision, require_uuid, utc_datetime, validate_scope,
)
from pydantic import ValidationError


SESSION = "00000000-0000-0000-0000-000000000001"
TASK = "00000000-0000-0000-0000-000000000002"
NOW = datetime(2027, 1, 1, tzinfo=timezone.utc)


class RequestContractsTests(unittest.TestCase):
    def assert_invalid(self, model, body):
        with self.assertRaises(ValidationError):
            model.model_validate(body)

    def test_unknown_owner_or_status_fields_are_rejected(self):
        for model, body in (
            (c.SessionCreate, {"title": "fixture", "ownerId": "other"}),
            (c.MemoryCreate, {"scope": "user", "kind": "semantic", "content": "fact", "ownerUserId": "other"}),
            (c.MemoryUpdate, {"expectedRevision": 1, "content": "fact", "status": "active"}),
        ):
            with self.subTest(model=model.__name__):
                self.assert_invalid(model, body)

    def test_scope_associations_are_explicit(self):
        for body in (
            {"scope": "user", "sessionId": SESSION},
            {"scope": "user", "taskId": TASK},
            {"scope": "session"},
            {"scope": "session", "sessionId": SESSION, "taskId": TASK},
            {"scope": "task", "sessionId": SESSION},
            {"scope": "task", "taskId": TASK},
        ):
            with self.subTest(body=body):
                self.assert_invalid(c.Scope, body)
        for body in (
            {"scope": "user"},
            {"scope": "session", "sessionId": SESSION},
            {"scope": "task", "sessionId": SESSION, "taskId": TASK},
        ):
            self.assertEqual(c.Scope.model_validate(body).scope, body["scope"])

    def test_uuid_fields_require_canonical_strings(self):
        for value in ("not-uuid", SESSION.upper().replace("0001", "ABCD"), "{" + SESSION + "}", 1):
            with self.subTest(value=value):
                self.assert_invalid(c.ContextCreate, {"sessionId": value})
        self.assertEqual(c.ContextCreate(sessionId=SESSION).sessionId, SESSION)

    def test_integer_and_boolean_fields_do_not_coerce(self):
        for revision in (True, False, "1", 1.0, 0, -1, 2**63):
            with self.subTest(revision=revision):
                self.assert_invalid(c.RevisionRequest, {"expectedRevision": revision})
        self.assert_invalid(c.SearchRequest, {"scope": "user", "includeParents": "true"})
        self.assert_invalid(c.SearchRequest, {"scope": "user", "limit": True})
        self.assert_invalid(c.ContextCreate, {"sessionId": SESSION, "includeUser": 1})
        self.assertEqual(c.CheckpointPut(expectedRevision=0, eventCursor=0, state={}).expectedRevision, 0)

    def test_bounds_cover_content_titles_queries_and_lists(self):
        self.assert_invalid(c.SessionCreate, {"title": "  "})
        self.assert_invalid(c.TaskCreate, {"title": "x" * 257})
        base = {"scope": "user", "kind": "semantic"}
        for text in ("", " \n", "x" * 16001):
            with self.subTest(length=len(text)):
                self.assert_invalid(c.MemoryCreate, {**base, "content": text})
        # Non-BMP text exercises UTF-8 at the largest accepted character count.
        text = "\U0001f697" * 16000
        self.assertEqual(len(c.MemoryCreate(**base, content=text).content.encode("utf-8")), 64000)
        for body in (
            {"scope": "user", "query": "x" * 257},
            {"scope": "user", "limit": 101},
            {"scope": "user", "offset": 10001},
            {"scope": "user", "kinds": ["working"] * 5},
        ):
            self.assert_invalid(c.SearchRequest, body)
        for budget in (255, 64001):
            self.assert_invalid(c.ContextCreate, {"sessionId": SESSION, "budgetChars": budget})

    def test_source_reference_is_bounded_unverified_data(self):
        base = {"scope": "user", "kind": "semantic", "content": "fact"}
        for reference in (
            {"entityType": "url", "entityId": "https://example.invalid"},
            {"entityType": "run", "entityId": "\n"},
            {"entityType": "run", "entityId": "x", "sha256": "A" * 64},
            {"entityType": "run", "entityId": "x", "verified": True},
        ):
            with self.subTest(reference=reference):
                self.assert_invalid(c.MemoryCreate, {**base, "sourceRefs": [reference]})
        self.assert_invalid(c.MemoryCreate, {**base, "sourceRefs": [
            {"entityType": "run", "entityId": "fixture"}] * 17})
        accepted = c.SourceRef(entityType="run", entityId="fixture", sha256="a" * 64)
        self.assertNotIn("verified", accepted.model_dump())

    def test_expiry_requires_timezone_and_serializes_utc(self):
        body = {"scope": "user", "kind": "working", "content": "fact"}
        for value in ("2027-01-01T00:00:00", datetime(2027, 1, 1), "bad-time", 1):
            self.assert_invalid(c.MemoryCreate, {**body, "expiresAt": value})
        result = c.MemoryCreate(**body, expiresAt="2027-01-01T08:00:00+08:00")
        self.assertEqual(result.expiresAt, NOW)
        self.assertEqual(result.model_dump(mode="json")["expiresAt"], "2027-01-01T00:00:00Z")

    def test_update_distinguishes_unspecified_and_clear_expiry(self):
        body = {"expectedRevision": 1, "content": "fact"}
        self.assertNotIn("expiresAt", c.MemoryUpdate(**body).model_dump(mode="json", exclude_unset=True))
        self.assertIsNone(c.MemoryUpdate(**body, expiresAt=None).model_dump(mode="json", exclude_unset=True)["expiresAt"])

    def test_postgres_text_rejects_nul_surrogates_and_nonstring_keys(self):
        for model, body in (
            (c.SessionCreate, {"title": "bad\x00"}),
            (c.SearchRequest, {"scope": "user", "query": "bad\x00"}),
            (c.MemoryCreate, {"scope": "user", "kind": "semantic", "content": "bad\ud800"}),
            (c.CheckpointPut, {"expectedRevision": 0, "eventCursor": 0, "state": {"nested": ["bad\x00"]}}),
            (c.CheckpointPut, {"expectedRevision": 0, "eventCursor": 0, "state": {1: "value"}}),
        ):
            with self.subTest(model=model.__name__, body=repr(body)):
                self.assert_invalid(model, body)

    def test_checkpoint_and_receipt_json_are_finite_and_bounded(self):
        for value in (float("nan"), float("inf"), float("-inf"), "x" * 16384):
            self.assert_invalid(c.CheckpointPut, {"expectedRevision": 0, "eventCursor": 0, "state": {"x": value}})
            self.assert_invalid(c.OperationFinish, {"expectedRevision": 1, "outcome": "confirmed", "receipt": {"x": value}})
        nested = {}
        for _ in range(40):
            nested = {"nested": nested}
        self.assert_invalid(c.CheckpointPut, {"expectedRevision": 0, "eventCursor": 0, "state": nested})


class PurePolicyTests(unittest.TestCase):
    def test_canonical_hash_is_order_stable(self):
        self.assertEqual(canonical_json({"b": 2, "a": 1}), b'{"a":1,"b":2}')
        self.assertEqual(content_hash({"b": 2, "a": 1}), content_hash({"a": 1, "b": 2}))
        self.assertNotEqual(content_hash({"a": 1}), content_hash({"a": 2}))
        for value in (float("nan"), float("inf"), object()):
            with self.subTest(value=repr(value)), self.assertRaises(MemoryError):
                canonical_json({"value": value})

    def test_uuid_revision_and_scope_helpers(self):
        self.assertEqual(require_uuid(SESSION), SESSION)
        self.assertEqual(require_revision(1), 1)
        for value in (True, "1", 0, -1, 2**63):
            with self.subTest(value=value), self.assertRaises(MemoryError):
                require_revision(value)
        for value in ("not-a-uuid", "{" + SESSION + "}", None):
            with self.subTest(value=value), self.assertRaises(MemoryError):
                require_uuid(value)
        validate_scope("user", None, None)
        validate_scope("session", SESSION, None)
        validate_scope("task", SESSION, TASK)
        for args in (("user", SESSION, None), ("task", SESSION, None), ("session", SESSION, TASK)):
            with self.subTest(args=args), self.assertRaises(MemoryError):
                validate_scope(*args)

    def test_expiry_boundaries_are_utc_and_explicit(self):
        self.assertEqual(utc_datetime("2027-01-01T08:00:00+08:00"), NOW)
        self.assertFalse(is_expired(None, NOW))
        self.assertTrue(is_expired(NOW, NOW))
        self.assertTrue(is_expired(NOW - timedelta(seconds=1), NOW))
        self.assertFalse(is_expired(NOW + timedelta(seconds=1), NOW))
        with self.assertRaises(MemoryError):
            utc_datetime("2027-01-01T00:00:00")
        rows = [
            {"id": "keep", "status": "active", "expiresAt": NOW + timedelta(seconds=1)},
            {"id": "candidate", "status": "candidate", "expiresAt": None},
            {"id": "expired", "status": "active", "expiresAt": NOW},
            {"id": "deleted", "status": "tombstoned", "expiresAt": None},
        ]
        self.assertEqual([row["id"] for row in filter_expired(rows, NOW)], ["keep", "candidate"])

    def test_context_selection_keeps_whole_claims_and_continues(self):
        rows = [{"id": "a", "content": "abcd"}, {"id": "b", "content": "too-large"},
                {"id": "c", "content": "xy"}]
        selected, omitted = bounded_context(rows, 6)
        self.assertEqual([row["id"] for row in selected], ["a", "c"])
        self.assertEqual(omitted, ["b"])
        self.assertEqual(rows[1]["content"], "too-large")
        selected[0]["content"] = "detached"
        self.assertEqual(rows[0]["content"], "abcd")
        for budget in (True, 0, 100001):
            with self.subTest(budget=budget), self.assertRaises(MemoryError):
                bounded_context(rows, budget)


if __name__ == "__main__":
    unittest.main()
