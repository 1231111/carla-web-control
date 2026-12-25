"""Stage-4 read-only data-plane aggregation (docs/data-semantics.md).

platform-api stays the management writer; ingestion/replay/archive own raw
packets. This module only *reads* their capabilities and sealed manifests
over the cluster contract, so a data-plane outage degrades the data-center
overview instead of breaking management. Replication is a worker with no
HTTP surface, so it is reported as such rather than probed.

Configuration is opt-in per service, using read-only credentials:
  AW_HIL_DATA_INGEST_URL / _CA_FILE / _CERT_FILE / _KEY_FILE / _TOKEN_FILE
  AW_HIL_DATA_REPLAY_*   (same suffixes)
  AW_HIL_DATA_ARCHIVE_*  (same suffixes)
Unconfigured services report ``configured: False``; nothing here writes.
"""
from __future__ import annotations

import os
import uuid

# service name on the wire -> env prefix for its read-only endpoint
SERVICES = {
    "ingest": "AW_HIL_DATA_INGEST",
    "replay": "AW_HIL_DATA_REPLAY",
    "archive": "AW_HIL_DATA_ARCHIVE",
}
# Sealed-manifest lookup order: replay read tier first, then cold archive,
# then the ingest hot tier. First hit wins; 404 means "not in this tier".
MANIFEST_ORDER = ("replay", "archive", "ingest")


def _endpoint(prefix):
    from cluster_runtime.transport import Endpoint

    return Endpoint.from_env(prefix)


class DataPlane:
    """Read-only aggregation over the C1/L1 data services."""

    def __init__(self, environ=None, endpoint_factory=None):
        self._environ = os.environ if environ is None else environ
        self._factory = endpoint_factory or _endpoint
        self._endpoints = {}

    def writer_mode(self):
        """Stage-5 single-writer switch: local (default) or data-plane.

        Switching is per-deployment and whole-batch per Run (see
        docs/data-semantics.md); there is no mixed mode. An unknown value
        fails closed instead of silently picking a writer.
        """
        mode = self._environ.get("AW_HIL_DATA_WRITER", "local")
        if mode not in ("local", "data-plane"):
            raise ValueError("AW_HIL_DATA_WRITER must be local or data-plane")
        return mode

    def require_local_writer(self, action):
        if self.writer_mode() != "local":
            raise PermissionError(
                f"{action} is owned by the data plane "
                "(AW_HIL_DATA_WRITER=data-plane); local write refused")

    def configured(self, service):
        return bool(self._environ.get(SERVICES[service] + "_URL"))

    def _get_endpoint(self, service):
        if service not in self._endpoints:
            self._endpoints[service] = self._factory(SERVICES[service])
        return self._endpoints[service]

    def status(self):
        """Per-service readiness; failures degrade, never raise."""
        out = {}
        for service in SERVICES:
            if not self.configured(service):
                out[service] = {"configured": False, "ready": False,
                                "state": "not-configured"}
                continue
            try:
                info = self._get_endpoint(service).verify(service, timeout=1.5)
                out[service] = {"configured": True, "ready": True, "state": "ready",
                                "contractVersion": info.get("contractVersion"),
                                "productionAccepted": info.get("productionAccepted")}
            except Exception as exc:  # network partition must not break overview
                out[service] = {"configured": True, "ready": False,
                                "state": "unavailable", "error": type(exc).__name__}
        out["replicate"] = {"configured": False, "ready": False,
                            "state": "worker-no-http-surface"}
        try:
            out["writer"] = self.writer_mode()
        except ValueError:
            out["writer"] = "invalid"
        return out

    def run_manifest(self, run_id):
        """Sealed raw manifest for one Run, or None if no tier holds it.

        Raises ValueError for a non-canonical run id. A tier that is
        unavailable is skipped (recorded), not treated as "absent".
        """
        if str(uuid.UUID(run_id)) != run_id:
            raise ValueError("run_id must be a canonical UUID")
        errors = {}
        for service in MANIFEST_ORDER:
            if not self.configured(service):
                continue
            try:
                endpoint = self._get_endpoint(service)
                endpoint.ensure_role(service)
                manifest = endpoint.json(
                    "GET", f"/internal/v1/runs/{run_id}/raw-manifest",
                    timeout=5, max_bytes=16 * 1024 * 1024)
                return {"source": service, "manifest": manifest, "errors": errors}
            except FileNotFoundError:
                continue
            except Exception as exc:
                errors[service] = type(exc).__name__
        if errors and len(errors) == sum(1 for s in MANIFEST_ORDER if self.configured(s)):
            return {"source": None, "manifest": None, "errors": errors}
        return None


data_plane = DataPlane()
