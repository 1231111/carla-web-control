"""One writer. Durable, authenticated JSONL events are the only state of record."""
from __future__ import annotations

from contextlib import contextmanager
import hmac
import json
import os
from pathlib import Path

from .protocol import CLOUD, POLICY, BSM, Settings, encode


@contextmanager
def exclusive(path: Path):
    with path.open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


class Journal:
    def __init__(self, settings: Settings):
        self.directory = settings.data_dir
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = self.directory / "cloud-v1.jsonl"
        self.key = hmac.digest(settings.admin_key.encode(), b"aw-hil.cloud.audit/1", "sha256")
        self.context = {"mode": settings.mode, "cloudVersion": CLOUD,
                        "policyVersion": POLICY, "bsmVersion": BSM}
        self.head = "0" * 64
        self.count = self.length = 0
        self.failed = False

    def _sign(self, item):
        return hmac.digest(self.key, encode(item), "sha256").hex()

    @contextmanager
    def open(self, accept):
        with exclusive(self.directory / "cloud.writer.lock"):
            new = not self.path.exists()
            with self.path.open("a+b", buffering=0) as self.stream:
                if new:
                    self.append({"event": "init", **self.context})
                else:
                    self.stream.seek(0)
                    for line in self.stream:
                        item = json.loads(line)
                        signature = item.pop("auditHash")
                        if (not line.endswith(b"\n") or item["prev"] != self.head
                                or item["index"] != self.count + 1
                                or not hmac.compare_digest(signature, self._sign(item))):
                            raise ValueError("cloud audit integrity failure")
                        self.count += 1
                        self.length += len(line)
                        self.head = signature
                        if self.count == 1:
                            if item["data"] != {"event": "init", **self.context}:
                                raise ValueError("cloud audit context mismatch")
                        else:
                            accept(item["data"], signature)
                    if not self.count:
                        raise ValueError("empty existing audit journal")
                yield

    def append(self, event):
        entry = {"prev": self.head, "index": self.count + 1, "data": event}
        signature = self._sign(entry)
        line = encode(entry | {"auditHash": signature}) + b"\n"
        try:
            if self.failed or self.path.stat().st_size != self.length or self.stream.write(line) != len(line):
                raise OSError("journal detached or incomplete")
            os.fsync(self.stream.fileno())
        except OSError:
            self.failed = True
            raise
        self.head = signature
        self.count += 1
        self.length += len(line)
        return signature
