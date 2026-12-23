"""Leased content-pack RPCs on the gateway's existing native client.

Every admitted native intent is durable before dispatch. A lost native reply
retains custody and never causes an automatic retry or a guessed rollback.
"""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import threading
import uuid

from .content_pack_manifest import validate_pack
from .execution_kernel import ExecutionError, ExecutionNotApplied, _canonical

CONTENT_PACK_ACTIONS = {"mount-content-pack", "unmount-content-pack", "verify-content-pack"}
CONTENT_PACK_SECONDS = {"mount-content-pack": 90, "unmount-content-pack": 30, "verify-content-pack": 90}
MAX_PACK_RECEIPTS = 512


def _uuid(value):
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value
    except (ValueError, AttributeError):
        return False


def _blueprints(values):
    if (type(values) is not list or not 1 <= len(values) <= 32 or len(values) != len(set(values))
            or any(not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,160}", value) for value in values)):
        raise ExecutionNotApplied("invalid_content_blueprints", "One to 32 exact new blueprint IDs are required", 400)
    return sorted(values)


def _pack_info(value):
    result = {key: getattr(value, key) for key in ("name", "version", "base_release", "path", "mounted", "maps")}
    if (any(not isinstance(result[key], str) or len(result[key]) > 4096 for key in ("name", "version", "base_release", "path"))
            or type(result["mounted"]) is not bool or not isinstance(result["maps"], (list, tuple))
            or len(result["maps"]) > 256 or any(not isinstance(item, str) or len(item) > 1024 for item in result["maps"])):
        raise ExecutionError("content_pack_readback_invalid", "Native content pack metadata is invalid")
    result["maps"] = list(result["maps"])
    return result


class ContentPackBackend:
    def __init__(self, *, read_runtime, carla, receipt_root: Path, pack_root: Path | None,
                 base_release: str | None, platform: str, owned_streams=lambda world: ()):
        self._runtime, self.carla = read_runtime, carla
        self.root, self.pack_root = Path(receipt_root), Path(pack_root) if pack_root else None
        self.base_release, self.platform = base_release, platform
        self._streams = owned_streams
        self._lock = threading.RLock()
        self._active_commands = set()

    @property
    def enabled(self):
        return self.pack_root is not None and bool(self.base_release)

    def _record_path(self, command_id):
        if not _uuid(command_id):
            raise ExecutionNotApplied("invalid_content_command", "A canonical command UUID is required", 400)
        return self.root / (command_id + ".json")

    def receipt(self, command_id):
        path = self._record_path(command_id)
        with self._lock:
            if not path.exists():
                return None
            try:
                raw = path.read_bytes()
                if len(raw) > 65536:
                    raise ValueError("receipt size")
                record = json.loads(raw)
                if (type(record) is not dict or record.get("commandId") != command_id
                        or record.get("schemaVersion") != "aw-hil.content-pack-operation/1"):
                    raise ValueError("receipt identity")
                _canonical(record)
                if record.get("status") == "pending" and command_id not in self._active_commands:
                    record.update(status="unknown", code="content_pack_restart_reconciliation_required")
                return record
            except (OSError, ValueError, ExecutionError, RecursionError):
                raise ExecutionError("content_pack_receipt_corrupt", "Durable native receipt cannot be verified", 503) from None

    def _save(self, record, *, create=False):
        raw = _canonical(record)
        self.root.mkdir(parents=True, exist_ok=True)
        path = self._record_path(record["commandId"])
        if create:
            if len(list(self.root.glob("*.json"))) >= MAX_PACK_RECEIPTS:
                raise ExecutionNotApplied("content_pack_receipt_capacity", "Durable pack receipt capacity is exhausted", 503)
            with path.open("xb") as stream:
                stream.write(raw); stream.flush(); os.fsync(stream.fileno())
        else:
            temporary = self.root / (record["commandId"] + "." + uuid.uuid4().hex + ".tmp")
            try:
                with temporary.open("xb") as stream:
                    stream.write(raw); stream.flush(); os.fsync(stream.fileno())
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)

    def _native(self):
        runtime = self._runtime()
        client, world = runtime.get("client"), runtime.get("world")
        if client is None or world is None:
            raise ExecutionNotApplied("content_pack_disconnected", "The existing gateway client/world is unavailable", 503)
        for operation in ("get_client_version", "get_server_version", "get_content_packs", "mount_content_pack", "unmount_content_pack"):
            if not callable(getattr(client, operation, None)):
                raise ExecutionNotApplied("content_pack_api_unavailable", "The installed native SDK lacks the CARLA 1.0 pack API", 501)
        return runtime, client, world

    def observe(self):
        _runtime, client, world = self._native()
        before = world.id
        packs = client.get_content_packs()
        if len(packs) > 512:
            raise ExecutionNotApplied("content_pack_readback_limit", "Native pack inventory exceeds its budget", 503)
        blueprints = sorted(bp.id for bp in world.get_blueprint_library())
        if len(blueprints) > 4096 or any(not isinstance(item, str) or len(item) > 160 for item in blueprints):
            raise ExecutionNotApplied("content_pack_readback_limit", "Native blueprint inventory exceeds its budget", 503)
        result = {"schemaVersion": "aw-hil.content-pack-observation/1", "worldId": str(before),
                  "clientVersion": client.get_client_version(), "serverVersion": client.get_server_version(),
                  "baseRelease": self.base_release, "platform": self.platform, "mountConfigured": self.enabled,
                  "contentPacks": [_pack_info(pack) for pack in packs], "blueprintIds": blueprints,
                  "blueprintCatalogSha256": sha256(json.dumps(blueprints, separators=(",", ":")).encode()).hexdigest(),
                  "productionAccepted": False}
        if client.get_world().id != before:
            raise ExecutionNotApplied("source_changed", "World changed during content pack observation")
        return result

    def _idle(self, client, world, guard):
        guard()
        runtime = self._runtime()
        if (runtime.get("world") is not world or runtime.get("client") is not client
                or client.get_world().id != world.id or runtime.get("controlsActive") or runtime.get("ego") is not None
                or world.get_settings().synchronous_mode is not False):
            raise ExecutionNotApplied("content_pack_world_busy", "Pack operations require the same idle asynchronous empty world")
        owned = {actor.id for actor in self._streams(world)}
        anchor = runtime.get("cameraAnchor")
        if anchor is not None:
            owned.add(anchor.id)
        for actor in world.get_actors():
            if actor.type_id.startswith(("vehicle.", "walker.", "sensor.")) and actor.id not in owned:
                raise ExecutionNotApplied("content_pack_foreign_actor", "A foreign vehicle, walker or sensor owns the world")
        if runtime.get("collisionSensor") is not None:
            raise ExecutionNotApplied("content_pack_world_busy", "Existing collision observation must be released")
        guard()

    def _owner(self, command_id, binding):
        origin = self.receipt(command_id)
        if (origin is None or origin.get("action") != "mount-content-pack" or origin.get("status") != "succeeded"
                or origin.get("binding", {}).get("runRecordId") != binding["runRecordId"]
                or origin.get("binding", {}).get("runId") != binding["runId"]):
            raise ExecutionNotApplied("content_pack_owner_mismatch", "Only the original successful mount operation owns this pack")
        if any((self.receipt(path.stem) or {}).get("unmountedMountCommandId") == command_id
               for path in self.root.glob("*.json")):
            raise ExecutionNotApplied("content_pack_already_unmounted", "The original pack ownership was already consumed")
        return origin

    def execute(self, *, binding, action, payload, guard):
        command_id = getattr(guard, "command_id", None)
        self._record_path(command_id)
        if "authoringPlanHash" not in binding or action not in CONTENT_PACK_ACTIONS:
            raise ExecutionNotApplied("content_pack_authoring_lease_required", "An idle authoring lease is required", 400)
        fingerprint = sha256(_canonical({"binding": binding, "action": action, "payload": payload})).hexdigest()
        with self._lock:
            previous = self.receipt(command_id)
            if previous is not None:
                if previous.get("requestSha256") != fingerprint:
                    raise ExecutionNotApplied("idempotency_conflict", "Content command ID already binds another intent")
                # The durable record is evidence, never authority to call native
                # methods again after process/lease ledgers have been retired.
                raise ExecutionNotApplied("content_pack_original_receipt_required", "Read the durable original receipt; native operations are never replayed")
        runtime, client, world = self._native()
        self._idle(client, world, guard)
        version = client.get_server_version()
        if client.get_client_version() != version:
            raise ExecutionNotApplied("content_pack_version_mismatch", "CARLA client and server versions differ", 422)
        record = {"schemaVersion": "aw-hil.content-pack-operation/1", "commandId": command_id,
                  "action": action, "requestSha256": fingerprint, "binding": deepcopy(binding),
                  "status": "pending", "stage": "preflight", "nativeWriteAttempted": False,
                  "sourceWorldId": str(world.id), "clientVersion": version, "serverVersion": version,
                  "productionAccepted": False}
        if action == "mount-content-pack":
            if type(payload) is not dict or set(payload) != {"pack", "expectedBlueprintIds"}:
                raise ExecutionNotApplied("invalid_content_pack_payload", "Exact cooked pack and new blueprint IDs are required", 400)
            ids = _blueprints(payload["expectedBlueprintIds"])
            pack, verified = validate_pack(self.pack_root, payload["pack"], base_release=self.base_release,
                                          platform=self.platform, native_version=version, guard=guard)
            native = self.observe()
            if any(row["name"] == verified["name"] and row["mounted"] for row in native["contentPacks"]):
                raise ExecutionNotApplied("content_pack_name_conflict", "A pack with this name is already mounted")
            if set(ids) & set(native["blueprintIds"]):
                raise ExecutionNotApplied("content_pack_blueprint_override", "Existing blueprints cannot be overridden during qualification")
            record.update(pack=verified, expectedBlueprintIds=ids, blueprintCatalogBeforeSha256=native["blueprintCatalogSha256"])
        else:
            expected = {"mountCommandId"} if action == "unmount-content-pack" else {
                "mountCommandId", "blueprintId", "kind", "sourceSha256", "transform", "procedure"}
            if type(payload) is not dict or set(payload) != expected or not _uuid(payload.get("mountCommandId")):
                raise ExecutionNotApplied("invalid_content_pack_payload", "An exact owned mount reference and qualification inputs are required", 400)
            owner = self._owner(payload["mountCommandId"], binding)
            pack, verified = validate_pack(self.pack_root, {key: owner["pack"][key] for key in (
                "relativePath", "manifestSha256", "targetCarlaVersion", "baseRelease", "name", "version")},
                base_release=self.base_release, platform=self.platform, native_version=version, guard=guard)
            native = self.observe()
            matching = [row for row in native["contentPacks"] if row["name"] == verified["name"] and row["mounted"]]
            if len(matching) != 1 or not self._matches(matching[0], verified, pack):
                raise ExecutionNotApplied("content_pack_owner_changed", "The mounted native pack differs from the original owned operation")
            record.update(pack=verified, mountCommandId=payload["mountCommandId"])
            if action == "verify-content-pack":
                from .content_pack_qualification import validate_qualification
                validate_qualification(payload, owner)
        # A durable record must exist before the first potentially mutating RPC.
        with self._lock:
            self._save(record, create=True)
            self._active_commands.add(command_id)
        try:
            self._idle(client, world, guard)
            record.update(stage="native-dispatch", nativeWriteAttempted=True)
            with self._lock:
                self._save(record)
            guard()
            if action == "mount-content-pack":
                info = _pack_info(client.mount_content_pack(str(pack)))
                record["nativePack"] = info
                observed = self.observe()
                matching = [row for row in observed["contentPacks"] if row["name"] == verified["name"] and row["mounted"]]
                if (not self._matches(info, verified, pack) or len(matching) != 1
                        or not self._matches(matching[0], verified, pack)
                        or not set(ids) <= set(observed["blueprintIds"])):
                    raise ExecutionError("content_pack_mount_unconfirmed", "Mounted pack or its exact new blueprint IDs were not confirmed")
                record.update(blueprintCatalogAfterSha256=observed["blueprintCatalogSha256"],
                              confirmedBlueprintIds=ids, nativePack=matching[0])
            elif action == "unmount-content-pack":
                if client.unmount_content_pack(verified["name"]) is not True:
                    raise ExecutionError("content_pack_unmount_unconfirmed", "Native unmount did not confirm success")
                observed = self.observe()
                if any(row["name"] == verified["name"] and row["mounted"] for row in observed["contentPacks"]):
                    raise ExecutionError("content_pack_unmount_unconfirmed", "Native pack remains mounted")
                record.update(unmountedMountCommandId=payload["mountCommandId"], cleanupConfirmed=True)
            else:
                from .content_pack_qualification import ContentPackQualification
                qualification = ContentPackQualification(world=world, client=client, carla=self.carla,
                    guard=guard, command_id=command_id, checkpoint=lambda data: self._checkpoint(record, data))
                record["qualification"] = qualification.run(payload)
            guard()
            if client.get_world().id != world.id:
                raise ExecutionError("source_changed", "World changed during the native pack operation")
            record.update(status="succeeded", stage="confirmed")
            with self._lock:
                self._save(record)
            return {"state": getattr(guard, "expected_state", "LEASED"), "contentPack": deepcopy(record)}
        except BaseException as exc:
            # A pre-dispatch failure is distinguishable from a lost reply. Once
            # the native boundary was crossed, never infer a failed mutation.
            uncertain = record["nativeWriteAttempted"]
            record.update(status="unknown" if uncertain else "rejected",
                          code=getattr(exc, "code", "content_pack_outcome_unknown" if uncertain else "content_pack_precheck_failed"))
            try:
                with self._lock:
                    self._save(record)
            except (OSError, ExecutionError):
                pass  # The prior durable pending intent remains an isolation lock.
            error_type = ExecutionError if uncertain else ExecutionNotApplied
            error = error_type(record["code"], "Read the original durable content-pack receipt; do not resend")
            error.content_pack_evidence = deepcopy(record)
            raise error from exc
        finally:
            with self._lock:
                self._active_commands.discard(command_id)

    def _checkpoint(self, record, data):
        record["qualification"] = deepcopy(data)
        with self._lock:
            self._save(record)

    @staticmethod
    def _matches(info, descriptor, pack):
        return (info["name"] == descriptor["name"] and info["version"] == descriptor["version"]
                and info["base_release"] == descriptor["baseRelease"] and info["mounted"] is True
                and os.path.normcase(os.path.normpath(info["path"])) == os.path.normcase(os.path.normpath(str(pack))))


def installed_base_release(carla_root):
    root = Path(carla_root)
    for path in (root / "CarlaUnreal" / "BaseRelease", root / "BaseRelease"):
        if path.is_file() and path.stat().st_size <= 1024:
            value = path.read_text(encoding="utf-8").strip()
            if value and len(value) <= 128:
                return value
    return None
