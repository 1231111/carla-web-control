"""Bounded, seal-pinned archive reads; never change frozen evidence or frame limits."""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid

MAX_MANIFEST_BYTES = 16 * 1024 * 1024
MAX_PAGE_BYTES = 8 * 1024 * 1024
MAX_FRAME_BYTES = 4 * 1024 * 1024
MAX_TIMELINE_BYTES = 512 * 1024 * 1024
MAX_FRAMES = 100_000
MAX_EXECUTION_BYTES = MAX_FRAME_BYTES + 64 * 1024
_SHA = re.compile(r"[0-9a-f]{64}\Z")


def _bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf8")


def _sha(value):
    return hashlib.sha256(_bytes(value)).hexdigest()


def read_execution(port, run_id):
    """Read durable execution state without inferring engine liveness or retrying."""
    from cluster_runtime.exam_contracts import identifier
    identifier(run_id)
    value = port.json("GET", f"/internal/v1/exam/runs/{run_id}/execution", timeout=30,
                      max_bytes=MAX_EXECUTION_BYTES)
    fields = {"contractVersion", "runId", "executionId", "worldId", "frozenSha256", "status", "reason",
              "frames", "lastFrameId", "requiresReconciliation", "sealSha256", "result", "released", "productionAccepted"}
    terminal = {"completed", "failed", "stopped", "blocked"}
    if (type(value) is not dict or set(value) != fields
            or value["contractVersion"] != "aw-hil.exam-execution-status/1" or value["runId"] != run_id
            or type(value["status"]) is not str or value["status"] not in terminal | {"frozen-not-started", "recovery-required"}
            or value["productionAccepted"] is not False
            or type(value["requiresReconciliation"]) is not bool or type(value["released"]) is not bool
            or type(value["frames"]) is not int or not 0 <= value["frames"] <= MAX_FRAMES
            or value["reason"] is not None and type(value["reason"]) is not str
            or type(value["frozenSha256"]) is not str or not _SHA.fullmatch(value["frozenSha256"])
            or len(_bytes(value)) > MAX_EXECUTION_BYTES):
        raise ValueError("持久执行状态合同、身份或上限无效")
    execution_id, world_id, last = value["executionId"], value["worldId"], value["lastFrameId"]
    if execution_id is not None:
        try:
            valid_execution_id = type(execution_id) is str and str(uuid.UUID(execution_id)) == execution_id
        except (ValueError, AttributeError):
            valid_execution_id = False
        if not valid_execution_id or world_id is None:
            raise ValueError("持久执行身份或世界无效")
    if (world_id is not None and (type(world_id) is not str or not re.fullmatch(r"[0-9]+", world_id))
            or value["frames"] == 0 and last is not None
            or value["frames"] > 0 and (type(last) is not int or not value["frames"] - 1 <= last <= 2**53 - 1)
            or value["released"] and execution_id is None):
        raise ValueError("持久执行世界、帧数量或释放状态无效")
    if value["status"] in terminal:
        result = value["result"]
        if (type(value["sealSha256"]) is not str or not _SHA.fullmatch(value["sealSha256"])
                or type(result) is not dict or result.get("runId") != run_id or result.get("status") != value["status"]
                or "productionAccepted" in result and result["productionAccepted"] is not False
                or value["requiresReconciliation"] is not (execution_id is not None and not value["released"])):
            raise ValueError("持久执行封存结果或待恢复状态不一致")
    elif (value["sealSha256"] is not None or value["result"] is not None or value["released"]
            or value["status"] == "recovery-required" and not value["requiresReconciliation"]
            or value["status"] == "frozen-not-started" and (value["requiresReconciliation"] or execution_id is not None
                or world_id is not None or value["frames"] != 0)):
        raise ValueError("未封存执行状态不能表示已运行或成功")
    return value


def read_manifest(port, run_id):
    from cluster_runtime.exam_contracts import identifier
    identifier(run_id)
    value = port.json("GET", f"/internal/v1/exam/runs/{run_id}/archive/manifest", timeout=30, max_bytes=MAX_MANIFEST_BYTES)
    if (type(value) is not dict or set(value) != {"contractVersion", "runId", "sealSha256", "frameCount", "archive", "productionAccepted"}
            or value["contractVersion"] != "aw-hil.exam-archive-manifest/1" or value["runId"] != run_id
            or value["productionAccepted"] is not False or len(_bytes(value)) > MAX_MANIFEST_BYTES):
        raise ValueError("归档分页清单合同或身份无效")
    archive = value["archive"]
    if (type(archive) is not dict or "timeline" in archive or archive.get("contractVersion") != "aw-hil.exam-archive/1"
            or archive.get("runId") != run_id or archive.get("productionAccepted") is not False
            or type(archive.get("frozen")) is not dict or archive["frozen"].get("runId") != run_id
            or archive.get("frozenSha256") != _sha(archive["frozen"])
            or len(_bytes(archive["frozen"])) > MAX_FRAME_BYTES
            or value["sealSha256"] != _sha({k: v for k, v in archive.items() if k != "frozen"})):
        raise ValueError("归档封存或冻结快照摘要不符")
    rows = archive.get("frames")
    if (type(rows) is not list or len(rows) > MAX_FRAMES or type(value["frameCount"]) is not int
            or value["frameCount"] != len(rows)):
        raise ValueError("归档帧索引数量或上限无效")
    previous = -1
    for row in rows:
        if (type(row) is not dict or set(row) != {"frameId", "sha256"}
                or type(row["frameId"]) is not int or not previous < row["frameId"] <= 2**53-1
                or type(row["sha256"]) is not str or not _SHA.fullmatch(row["sha256"])):
            raise ValueError("归档帧索引身份或顺序无效")
        previous = row["frameId"]
    return value


def read_page(port, manifest, offset=0, limit=32):
    if type(offset) is not int or not 0 <= offset <= manifest["frameCount"] or type(limit) is not int or not 1 <= limit <= 32:
        raise ValueError("归档分页游标或大小无效")
    run_id, seal = manifest["runId"], manifest["sealSha256"]
    page = port.json("GET", f"/internal/v1/exam/runs/{run_id}/archive/frames?sealSha256={seal}&offset={offset}&limit={limit}",
                     timeout=30, max_bytes=MAX_PAGE_BYTES)
    if (type(page) is not dict or set(page) != {"contractVersion", "runId", "sealSha256", "offset", "nextOffset", "frameCount", "done", "timeline", "productionAccepted"}
            or page["contractVersion"] != "aw-hil.exam-archive-page/1" or page["runId"] != run_id
            or page["sealSha256"] != seal or page["productionAccepted"] is not False
            or type(page["offset"]) is not int or page["offset"] != offset
            or type(page["frameCount"]) is not int or page["frameCount"] != manifest["frameCount"]
            or type(page["nextOffset"]) is not int or type(page["done"]) is not bool
            or type(page["timeline"]) is not list or len(page["timeline"]) > limit
            or page["nextOffset"] != offset + len(page["timeline"]) or page["nextOffset"] > manifest["frameCount"]
            or page["done"] != (page["nextOffset"] == manifest["frameCount"])
            or not page["timeline"] and not page["done"] or len(_bytes(page)) > MAX_PAGE_BYTES):
        raise ValueError("归档分页合同、游标、封存或连续覆盖无效")
    for frame, expected in zip(page["timeline"], manifest["archive"]["frames"][offset:page["nextOffset"]]):
        if (type(frame) is not dict or frame.get("runId") != run_id or frame.get("frameId") != expected["frameId"]
                or len(_bytes(frame)) > MAX_FRAME_BYTES or _sha(frame) != expected["sha256"]):
            raise ValueError("归档分页原帧摘要或身份不符")
    return page


def read_archive(port, run_id):
    """Existing evaluators receive the exact full timeline, subject to finite bounds."""
    started = time.monotonic()
    manifest = read_manifest(port, run_id)
    timeline, offset, total_bytes = [], 0, 0
    while offset < manifest["frameCount"]:
        if time.monotonic() - started > 120:
            raise TimeoutError("归档分页读取超过120秒期限")
        page = read_page(port, manifest, offset)
        total_bytes += sum(len(_bytes(frame)) for frame in page["timeline"])
        if total_bytes > MAX_TIMELINE_BYTES:
            raise ValueError("归档时间线超过512MiB评价读取预算，请使用分页读取")
        timeline.extend(page["timeline"])
        offset = page["nextOffset"]
    return {**manifest["archive"], "timeline": timeline}
