"""Single-owner checkpoint. Loading it permits reconciliation, never driving.

Store bounded lifecycle/lease intents, not a second frame recorder. A crash
during a frame still requires the gateway's authoritative receipt and guard.
"""
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def _path(store):
    return Path(store.directory) / ".execution" / "active.json"


def checkpoint(store, record):
    path = _path(store)
    state = record["gatewayExecution"]
    if not state.get("lease") and not state.get("pending"):
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(hashlib.sha256(data).hexdigest().encode() + b"\n" + data)
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            tmp.close()
            Path(tmp.name).unlink(missing_ok=True)


def load(store):
    path = _path(store)
    if not path.exists():
        return None
    expected, _, data = path.read_bytes().partition(b"\n")
    if expected != hashlib.sha256(data).hexdigest().encode():
        raise ValueError("执行恢复记录校验失败，须人工核对原网关持有者")
    record = json.loads(data)
    state = record["gatewayExecution"]
    state["recoveryOnly"] = True
    record.update(gatewayOutcomeUnknown=True, executionReady=False,
                  stateReason="管理服务重启，须只读对账后由原持有者安全退出")
    return record
