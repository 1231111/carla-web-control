"""One-way replication. The source supplies only read operations."""
from cluster_runtime.archive_reader import run_path
from cluster_runtime.raw import encode_packet
from cluster_runtime.raw_contracts import encode_json
from cluster_runtime.transport import ServiceUnavailable
from .domain import confirmed_manifest, verified_packet
from .infrastructure import record_receipt


def replicate(run_id, hot, writer, cold, receipts):
    path = run_path(run_id)
    hot.endpoint.require_distinct(writer)
    hot.endpoint.require_distinct(cold.endpoint)
    writer.require_read_peer(cold.endpoint)
    hot.ready()
    writer.verify("archive")
    cold.ready()
    doc = hot.manifest(run_id)
    proof = hot.endpoint.json("GET", path + "/receipt")
    body, digest = confirmed_manifest(run_id, doc, proof)
    count = 0
    for sensor in doc["sensors"]:
        kind = sensor["kind"]
        for row in sensor["samples"]:
            payload = verified_packet(hot, run_id, kind, row)
            response = writer.json("PUT", f"{path}/objects/{kind}/{row['frame']}",
                                   encode_packet(row, payload), timeout=10,
                                   headers={"Content-Type": "application/octet-stream"})
            if response.get("sha256") != row["sha256"]:
                raise ServiceUnavailable("Unconfirmed archive object")
            count += 1
            del payload
    seal = writer.json("POST", path + "/manifests", body, timeout=30)
    if (seal.get("manifestSha256") != digest or seal.get("runId") != run_id
            or seal.get("productionAccepted") is not False):
        raise ServiceUnavailable("Unconfirmed archive seal")
    if encode_json(cold.manifest(run_id)) != body:
        raise ValueError("Cold read returned a different manifest")
    for sensor in doc["sensors"]:
        for row in sensor["samples"]:
            verified_packet(cold, run_id, sensor["kind"], row)
    receipt = {"runId": run_id, "manifestSha256": digest, "verifiedPackets": count,
               "status": doc["status"], "productionAccepted": False}
    record_receipt(receipts, run_id, receipt)
    return receipt
