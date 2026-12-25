"""Pure catalog rules shared by the catalog application and API."""
from __future__ import annotations

import copy
import hashlib
import json
import re
from typing import Any

from ..contracts.v1 import AlgorithmSnapshot, AlgorithmVersionRef


ALGORITHM_TYPES = ("perception", "planning", "control", "end_to_end", "other")
ALGORITHM_PROTOCOLS = ("http", "grpc", "ros2", "mcp", "process", "none")
ALGORITHM_HEALTHS = ("unverified", "not_connected", "contract_valid", "failed")
CONTRACT_FIELD_TYPES = ("string", "number", "integer", "boolean", "array", "object")
RESOURCE_HISTORY_LIMIT = 20
SHA = re.compile(r"^[0-9a-f]{64}$")


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("utf-8")


def content_hash(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def configuration(record: dict) -> dict:
    required = ("id", "version", "type", "protocol", "contract", "params", "environment")
    if not all(key in record for key in required):
        raise ValueError("algorithm version lacks a complete configuration snapshot")
    snapshot = {key: copy.deepcopy(record[key]) for key in required}
    for key in ("endpoint", "mode", "entrypoint", "command", "arguments", "image"):
        if key in record:
            snapshot[key] = copy.deepcopy(record[key])
    canonical_bytes(snapshot)
    return snapshot


def version_contract(record: dict) -> dict:
    snapshot = configuration(record)
    digest = content_hash(snapshot)
    ref = AlgorithmVersionRef(id=snapshot["id"], version=snapshot["version"], snapshotHash=digest)
    return AlgorithmSnapshot(schemaVersion=ref.schemaVersion, reference=f"{ref.id}@v{ref.version}",
                             id=ref.id, version=ref.version, snapshotHash=digest,
                             snapshot=snapshot).model_dump()


def public_record(record: dict, *, include_current_file: bool) -> dict:
    """Remove embedded WASM bytes from lists and immutable history views."""
    def without_file(version):
        params = version.get("params") or {}
        plugin = params.get("brakePlugin")
        if not isinstance(plugin, dict) or "moduleBase64" not in plugin:
            return version
        summary = {key: value for key, value in plugin.items() if key != "moduleBase64"}
        return {**version, "params": {**params, "brakePlugin": summary}}
    current = record if include_current_file else without_file(record)
    return {**current, "history": [without_file(item) for item in current.get("history", [])]}


def resolve_reference(reference: str) -> tuple[str, int | None]:
    if type(reference) is not str or not reference:
        raise ValueError("algorithmVersionId: required")
    if "@v" not in reference:
        return reference, None
    algorithm_id, _, raw_version = reference.partition("@v")
    try:
        version = int(raw_version)
    except ValueError as exc:
        raise ValueError(f"algorithmVersionId: bad version in '{reference}'") from exc
    if not algorithm_id or version < 1:
        raise ValueError(f"algorithmVersionId: bad version in '{reference}'")
    return algorithm_id, version
