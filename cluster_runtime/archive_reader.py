"""Read-only network adapter. No grants, packet mutation or filesystem access."""
from .raw import MAX_PACKET, decode_packet, validate_manifest
from .raw_contracts import MAX_MANIFEST_BYTES, RAW_SENSOR_KINDS, canonical_uuid, valid_frame


def run_path(run_id):
    return "/internal/v1/runs/" + canonical_uuid(run_id)


def packet_path(run_id, kind, frame):
    if kind not in RAW_SENSOR_KINDS or not valid_frame(frame):
        raise ValueError("Invalid packet address")
    return f"{run_path(run_id)}/streams/{kind}/packets/{frame}"


class RemoteArchiveReader:
    def __init__(self, endpoint, service="replay"):
        self.endpoint = endpoint
        self.service = service

    def ready(self):
        self.endpoint.verify(self.service, timeout=.5)
        return True

    def manifest(self, run_id):
        path = run_path(run_id) + "/raw-manifest"
        self.endpoint.ensure_role(self.service)
        doc = self.endpoint.json("GET", path, max_bytes=MAX_MANIFEST_BYTES)
        return validate_manifest(doc, run_id)

    def read_sample(self, run_id, kind, frame):
        path = packet_path(run_id, kind, frame)
        self.endpoint.ensure_role(self.service)
        body = self.endpoint.request("GET", path,
                                     max_bytes=MAX_PACKET, accept="application/octet-stream")
        return decode_packet(body, kind, frame)
