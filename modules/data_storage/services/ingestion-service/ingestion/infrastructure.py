"""C1 sidecars and verified reads over the shared v1 file store."""
import hashlib
import re

from cluster_runtime.packet_files import LocalRawArchiveStorage, RawArchiveReader, _write
from cluster_runtime.raw_contracts import canonical_uuid, encode_json


class _VerifiedReader(RawArchiveReader):
    def manifest(self, run_id):
        document = super().manifest(run_id)
        try:
            with (self.directory / run_id / "manifest.sha256").open("rb") as stream:
                expected = stream.read(65)
        except FileNotFoundError as exc:
            raise OSError("Missing digest for a published manifest") from exc
        if hashlib.sha256(encode_json(document)).hexdigest().encode("ascii") != expected:
            raise OSError("Hot archive manifest digest mismatch")
        return document


class IngestionFiles(LocalRawArchiveStorage):
    def __init__(self, directory):
        super().__init__(directory)
        self.reader = _VerifiedReader(self.directory)

    def stage_verified(self, directory, document, digest):
        self.stage_manifest(directory, document)
        _write(directory / "manifest.sha256", digest.encode("ascii"))

    def confirm_receipt(self, run_id, digest):
        _write(self.directory / canonical_uuid(run_id) / "receipt.sha256", digest.encode("ascii"))

    def receipt(self, run_id):
        path = self.directory / canonical_uuid(run_id) / "receipt.sha256"
        with path.open("rb") as stream:
            digest = stream.read(65)
        if not re.fullmatch(b"[0-9a-f]{64}", digest):
            raise OSError("Damaged gateway receipt")
        return {"runId": run_id, "manifestSha256": digest.decode("ascii")}
