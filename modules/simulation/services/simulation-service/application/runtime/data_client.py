"""Network adapters for v1 evidence. No access to another service's filesystem."""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import os
import re
import time

from cluster_runtime.archive_reader import RemoteArchiveReader, packet_path, run_path
from cluster_runtime.raw import encode_packet, validate_manifest, validate_row
from cluster_runtime.transport import Endpoint, ServiceUnavailable, strict_json
from .raw_archive_contracts import encode_json


def _remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Archive deadline elapsed")
    return min(remaining, 1.5)


@dataclass
class _Grant:
    run_id: str
    grant: str = field(repr=False)
    digest: str | None = None

    def headers(self):
        return {"X-Run-Grant": self.grant}


class RemoteRawArchiveStorage:
    """Only the producer binds and seals. Each callback writer uses its own connection."""

    def __init__(self, ingest, replay):
        ingest.require_distinct(replay)
        self.ingest = ingest
        self.reader = RemoteArchiveReader(replay)

    def bind_run(self, binding, start_frame, disk_reserve_bytes, sensors):
        # Exclusive creation at C1 is the only authority for Run uniqueness.
        deadline = time.monotonic() + .5
        self.ingest.verify("ingest", timeout=_remaining(deadline))
        run_id = binding["runId"]
        reply = self.ingest.json("POST", run_path(run_id) + "/bind-start", {
            "binding": binding, "startFrame": start_frame, "sensors": sensors,
            "diskReserveBytes": disk_reserve_bytes}, timeout=_remaining(deadline))
        grant = reply.get("grant")
        if (reply.get("runId") != run_id or type(grant) is not str
                or not re.fullmatch(r"[a-zA-Z0-9_-]{32,128}", grant)):
            raise ServiceUnavailable("Unconfirmed archive grant")
        return _Grant(run_id, grant)

    def require_space(self, handle, reserved, disk_reserve_bytes):
        # C1 atomically reserves actual concurrent writes before each packet.
        pass

    def write_packet(self, handle, packet):
        path = packet_path(handle.run_id, packet.kind, packet.frame)
        self.ingest.ensure_role("ingest")
        row = validate_row({"bytes": len(packet.data), "frame": packet.frame,
                            "timestamp": packet.timestamp, "metadata": strict_json(packet.metadata),
                            "sha256": hashlib.sha256(packet.data).hexdigest()}, packet.kind, packet.frame)
        reply = self.ingest.json("PUT", path, encode_packet(row, packet.data),
                                 headers={**handle.headers(), "Content-Type": "application/octet-stream"})
        if encode_json(reply) != encode_json(row):
            raise ServiceUnavailable("Unconfirmed packet")
        return row

    def discard_packet(self, handle, kind, frame):
        response = self.ingest.json("DELETE", packet_path(handle.run_id, kind, frame),
                                    headers=handle.headers())
        if response.get("discarded") is not True:
            raise ServiceUnavailable("Unconfirmed packet exclusion")

    def stage_manifest(self, handle, document):
        body = encode_json(validate_manifest(document, handle.run_id))
        digest = hashlib.sha256(body).hexdigest()
        self.ingest.ensure_role("ingest")
        reply = self.ingest.json("POST", run_path(handle.run_id) + "/raw-stage", body,
                                 headers=handle.headers())
        if reply.get("manifestSha256") != digest:
            raise ServiceUnavailable("Unconfirmed manifest digest")
        handle.digest = digest

    def publish_before(self, handle, deadline):
        if not handle.digest or not deadline:
            raise ValueError("A staged manifest and a deadline are required")
        remaining = _remaining(deadline)
        reply = self.ingest.json("POST", run_path(handle.run_id) + "/raw-seal", {
            "manifestSha256": handle.digest, "deadlineAt": time.time() + remaining,
            "stageBudgetSeconds": remaining},
            timeout=remaining, headers=handle.headers())
        _remaining(deadline)
        if (reply.get("manifestSha256") != handle.digest or reply.get("runId") != handle.run_id
                or reply.get("productionAccepted") is not False):
            raise ServiceUnavailable("Unconfirmed manifest publication")

    def confirm_receipt(self, handle):
        reply = self.ingest.json("POST", run_path(handle.run_id) + "/receipt",
                                 {"manifestSha256": handle.digest}, headers=handle.headers())
        if reply.get("manifestSha256") != handle.digest or reply.get("runId") != handle.run_id:
            raise ServiceUnavailable("Unconfirmed replication eligibility")

    def release_worker(self):
        self.ingest.close()

    def abandon(self, handle):
        self.ingest.json("POST", run_path(handle.run_id) + "/abandon", headers=handle.headers(),
                         timeout=.25)


def remote_storage_from_env():
    mode = os.getenv("AW_HIL_RAW_ARCHIVE_MODE", "local")
    if mode == "local":
        if any(f"AW_HIL_{role}_{suffix}" in os.environ for role in ("INGEST", "REPLAY")
               for suffix in ("URL", "CA_FILE", "CERT_FILE", "KEY_FILE", "TOKEN_FILE")):
            raise ValueError("Remote archive settings require AW_HIL_RAW_ARCHIVE_MODE=remote")
        return None
    if mode != "remote" or os.getenv("AISTAR_RAW_SENSOR_ARCHIVE_DIR"):
        raise ValueError("Choose one raw archive owner")
    return RemoteRawArchiveStorage(Endpoint.from_env("AW_HIL_INGEST"), Endpoint.from_env("AW_HIL_REPLAY"))
