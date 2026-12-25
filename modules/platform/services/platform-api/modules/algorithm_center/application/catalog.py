"""Registration, version history, contract health and immutable resolution."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import threading
import uuid
from collections.abc import MutableMapping
from typing import Any

from ..domain.catalog import (ALGORITHM_PROTOCOLS, ALGORITHM_TYPES, CONTRACT_FIELD_TYPES,
                              RESOURCE_HISTORY_LIMIT, configuration, content_hash,
                              public_record, resolve_reference, version_contract)
from ..domain.braking_contract import validate_braking_registration
from ..domain.process_contract import (is_algorithm_process, trial_run as process_trial_run,
                                       validate_algorithm_process_registration)
from ..domain.sensor_rest_contract import validate_sensor_rest_registration
from ..infrastructure.json_store import JsonAlgorithmRepository


class AlgorithmCatalogError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _contract_checks(record: dict) -> list[dict]:
    checks: list[dict] = []
    for label, validator in (("braking.standard_contract", validate_braking_registration),
                             ("sensor_rest.standard_contract", validate_sensor_rest_registration)):
        try:
            validator(record)
        except ValueError as exc:
            checks.append({"name": label, "passed": False, "detail": str(exc)})
    try:
        validate_algorithm_process_registration(record)
        if is_algorithm_process(record):
            result = process_trial_run(record)
            checks.append({"name": "algorithm_process.trial_run", "passed": True,
                           "detail": f"trial {result['frames']} frames ok, package {result['package']} {result['packageVersion']}"})
    except ValueError as exc:
        checks.append({"name": "algorithm_process.trial_run", "passed": False, "detail": str(exc)})
    contract = record.get("contract") or {}
    for side in ("input", "output"):
        fields = contract.get(side)
        if not isinstance(fields, dict) or not fields:
            checks.append({"name": f"contract.{side}", "passed": False,
                           "detail": f"{side} must be a non-empty object"})
            continue
        for name, spec in fields.items():
            valid = isinstance(spec, dict) and isinstance(spec.get("type"), str) and spec["type"] in CONTRACT_FIELD_TYPES
            checks.append({"name": f"contract.{side}.{name}", "passed": valid,
                           "detail": f"type {spec.get('type')}" if valid else
                                     f"field '{name}' must declare type in {', '.join(CONTRACT_FIELD_TYPES)}"})
    protocol = record.get("protocol")
    if protocol not in ALGORITHM_PROTOCOLS:
        checks.append({"name": "protocol", "passed": False, "detail": f"unknown protocol '{protocol}'"})
    elif protocol == "none":
        checks.append({"name": "protocol", "passed": True,
                       "detail": "no protocol declared — algorithm is not connected (not_connected)"})
    else:
        checks.append({"name": "protocol", "passed": True,
                       "detail": f"protocol {protocol} declared (contract only — not a live connection)"})
    return checks


def check_contract(record: dict) -> list[dict]:
    """Contract/trial validation; success never means the live algorithm is connected."""
    return _contract_checks(record)


class AlgorithmCatalog:
    """The single in-process owner for algorithms and their immutable history."""
    def __init__(self, repository: JsonAlgorithmRepository | None = None):
        self.repository = repository or JsonAlgorithmRepository()
        self._records = {row["id"]: row for row in self.repository.list()}
        self._lock = threading.RLock()

    def list(self, *, include_current_file: bool = False) -> list[dict]:
        with self._lock:
            return [public_record(row, include_current_file=include_current_file)
                    for row in sorted(self._records.values(), key=lambda item: item["id"])]

    def records_by_id(self) -> dict[str, dict]:
        """Read port for lineage/index adapters; callers receive detached snapshots."""
        with self._lock:
            return deepcopy(self._records)

    def get_record(self, algorithm_id: str) -> dict | None:
        with self._lock:
            value = self._records.get(algorithm_id)
            return deepcopy(value) if value is not None else None

    def replace_for_compatibility(self, rows: dict[str, dict]) -> None:
        """Test-only compatibility hook while old platform tests are migrated."""
        if not isinstance(rows, dict):
            raise ValueError("algorithm compatibility replacement must be a mapping")
        with self._lock:
            candidate = deepcopy(rows)
            for key, record in candidate.items():
                if record.get("id") != key:
                    raise ValueError("algorithm mapping key differs from record id")
            for record in candidate.values():
                self.repository.save(record)
            self._records = candidate

    def get(self, algorithm_id: str, *, include_current_file: bool = True) -> dict:
        with self._lock:
            record = self._records.get(algorithm_id)
            if record is None:
                raise AlgorithmCatalogError(404, f"algorithm {algorithm_id} not found")
            return deepcopy(public_record(record, include_current_file=include_current_file))

    @staticmethod
    def _validate_registration(record: dict) -> None:
        if record.get("type") not in ALGORITHM_TYPES:
            raise AlgorithmCatalogError(400, f"type: must be one of {', '.join(ALGORITHM_TYPES)}")
        if record.get("protocol") not in ALGORITHM_PROTOCOLS:
            raise AlgorithmCatalogError(400, f"protocol: must be one of {', '.join(ALGORITHM_PROTOCOLS)}")
        contract = record.get("contract") or {}
        if (not isinstance(contract, dict) or not isinstance(contract.get("input"), dict)
                or not contract["input"] or not isinstance(contract.get("output"), dict) or not contract["output"]):
            raise AlgorithmCatalogError(400, "contract: must declare non-empty input and output objects")
        try:
            validate_braking_registration(record)
            validate_sensor_rest_registration(record)
            validate_algorithm_process_registration(record)
        except ValueError as exc:
            raise AlgorithmCatalogError(400, str(exc)) from exc

    def create(self, body: dict) -> dict:
        record = {"id": str(uuid.uuid4()), "name": (body.get("name") or "").strip() or "Untitled Algorithm",
                  "type": body.get("type"), "protocol": body.get("protocol"), "version": 1,
                  "contract": body.get("contract") or {}, "params": body.get("params") or {},
                  "environment": body.get("environment") or {}, "status": "registered",
                  "health": "not_connected" if body.get("protocol") == "none" else "unverified",
                  "healthDetail": None, "history": [], "createdAt": _now(), "updatedAt": _now()}
        self._validate_registration(record)
        with self._lock:
            self.repository.save(record, must_not_exist=True)
            self._records[record["id"]] = record
        return deepcopy(public_record(record, include_current_file=True))

    def update(self, algorithm_id: str, body: dict) -> tuple[dict, dict, bool]:
        with self._lock:
            current = self._records.get(algorithm_id)
            if current is None:
                raise AlgorithmCatalogError(404, f"algorithm {algorithm_id} not found")
            if body.get("expectedVersion") is not None and body["expectedVersion"] != current["version"]:
                raise AlgorithmCatalogError(409, "算法版本已更新，请刷新后核对配置再保存")
            candidate = {**current, **{key: body[key] for key in ("type", "protocol", "contract", "params") if body.get(key) is not None}}
            self._validate_registration(candidate)
            previous = deepcopy(current)
            updated = deepcopy(current)
            changed = False
            if body.get("name") is not None:
                updated["name"] = body["name"].strip() or updated["name"]
            for key in ("type", "protocol", "contract", "params", "environment"):
                value = body.get(key)
                if value is not None and value != updated.get(key):
                    updated[key] = value; changed = True
            if changed:
                updated["history"] = ([configuration(previous)] + updated.get("history", []))[:RESOURCE_HISTORY_LIMIT]
                updated["version"] += 1
                updated["health"] = "not_connected" if updated["protocol"] == "none" else "unverified"
                updated["healthDetail"] = None
            updated["updatedAt"] = _now()
            self.repository.save(updated)
            self._records[algorithm_id] = updated
            return deepcopy(public_record(updated, include_current_file=True)), previous, changed

    def health_check(self, algorithm_id: str) -> tuple[dict, list[dict], dict]:
        with self._lock:
            current = self._records.get(algorithm_id)
            if current is None:
                raise AlgorithmCatalogError(404, f"algorithm {algorithm_id} not found")
            previous = deepcopy(current)
            updated = deepcopy(current)
            checks = _contract_checks(updated)
            failed = [row for row in checks if not row["passed"]]
            if failed:
                updated["health"] = "failed"
            elif updated.get("protocol") == "none":
                updated["health"] = "not_connected"
            else:
                updated["health"] = "contract_valid"
            updated["healthDetail"] = {"checks": checks, "checkedAt": _now()}
            updated["updatedAt"] = _now()
            self.repository.save(updated)
            self._records[algorithm_id] = updated
            return deepcopy(public_record(updated, include_current_file=True)), checks, previous

    def resolve_version(self, reference: str) -> dict:
        try:
            algorithm_id, version = resolve_reference(reference)
        except ValueError as exc:
            raise AlgorithmCatalogError(400, str(exc)) from exc
        with self._lock:
            record = self._records.get(algorithm_id)
            if record is None:
                raise AlgorithmCatalogError(404, f"algorithm {algorithm_id} not found")
            version = record["version"] if version is None else version
            if version < 1 or version > record["version"]:
                raise AlgorithmCatalogError(404, f"algorithm version {version} not found for {algorithm_id}")
            if version == record["version"]:
                snapshot = configuration(record)
            else:
                snapshot = next((deepcopy(row) for row in record.get("history", []) if row.get("version") == version), None)
                required = ("id", "version", "type", "protocol", "contract", "params", "environment")
                if snapshot is None or not all(key in snapshot for key in required):
                    raise AlgorithmCatalogError(400, f"algorithm version {version} lacks a complete configuration snapshot; current content cannot substitute for an old version")
                snapshot = configuration(snapshot)
            digest = content_hash(snapshot)
            return {"schemaVersion": "aw-hil.algorithm-snapshot/1", "reference": f"{algorithm_id}@v{version}",
                    "id": algorithm_id, "version": version, "snapshotHash": digest, "snapshot": snapshot}


class CompatibilityRecords(MutableMapping):
    """Temporary legacy mapping view; writes still go through the module owner."""
    def __init__(self, catalog: AlgorithmCatalog):
        self.catalog = catalog

    def __getitem__(self, key):
        value = self.catalog.get_record(key)
        if value is None:
            raise KeyError(key)
        return value

    def __setitem__(self, key, value):
        if value.get("id") != key:
            raise ValueError("algorithm mapping key differs from record id")
        with self.catalog._lock:
            self.catalog.repository.save(value)
            self.catalog._records[key] = deepcopy(value)

    def __delitem__(self, key):
        with self.catalog._lock:
            if key not in self.catalog._records:
                raise KeyError(key)
            self.catalog.repository.delete(key)
            del self.catalog._records[key]

    def __iter__(self):
        return iter(self.catalog.records_by_id())

    def __len__(self):
        return len(self.catalog.records_by_id())
