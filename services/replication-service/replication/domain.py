"""Rules for copying a confirmed seal without changing its coverage."""
import hashlib
from cluster_runtime.raw_contracts import encode_json
from cluster_runtime.transport import ServiceUnavailable


def confirmed_manifest(run_id, doc, proof):
    if doc.get("runId") != run_id or doc.get("status") not in ("complete", "partial"):
        raise ValueError("Expected a complete or partial seal for the requested Run")
    body = encode_json(doc)
    digest = hashlib.sha256(body).hexdigest()
    if proof.get("runId") != run_id or proof.get("manifestSha256") != digest:
        raise ServiceUnavailable("Missing gateway confirmation for this seal")
    return body, digest


def verified_packet(reader, run_id, kind, expected):
    actual, payload = reader.read_sample(run_id, kind, expected["frame"])
    if encode_json(actual) != encode_json(expected):
        raise ValueError("Packet receipt does not match the sealed manifest")
    return payload
