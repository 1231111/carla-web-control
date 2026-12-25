"""Fixed esmini release admission and an asynchronously bounded real probe.

The executable location is local configuration. Commands, lock files and probe
arguments are never caller input. Every call rechecks the required file bytes.
"""
from __future__ import annotations

import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import threading

from .tool_process import run_process

LOCK_PATH = Path(__file__).resolve().parents[2] / "tools" / "esmini" / "upstream-lock.json"
LOCKED_VERSION = "3.13.0"
MAX_FILES = 128
MAX_TOTAL_BYTES = 512 * 1024 * 1024
SHA = re.compile(r"^[0-9a-f]{64}$")
RECORDING_ARGS = ["--headless", "--fixed_timestep", "0.05", "--record", "sim.dat",
                  "--csv_logger", "sim.csv", "--disable_log", "--seed", "0"]
SLOT = threading.Semaphore(1)


class ToolUnavailable(ValueError):
    def __init__(self, message, *, cleanup_confirmed=True):
        super().__init__(message)
        self.cleanup_confirmed = cleanup_confirmed


def _relative(value):
    if (type(value) is not str or not value or len(value) > 256 or "\\" in value or ":" in value
            or value.startswith("/") or any(part in ("", ".", "..") for part in value.split("/"))):
        raise ToolUnavailable("工具锁含不安全的相对路径")
    return value.split("/")


def _inspect(configured):
    executable = Path(configured)
    if not executable.is_absolute() or not executable.is_file() or executable.is_symlink():
        raise ToolUnavailable("ESMINI_BIN 必须是已锁安装中的绝对可执行文件路径，禁止自由命令或PATH查找")
    executable = executable.resolve(strict=True)
    if LOCK_PATH.is_symlink() or LOCK_PATH.stat().st_size > 64 * 1024:
        raise ToolUnavailable("esmini上游锁缺失或无效")
    lock_raw = LOCK_PATH.read_bytes()
    lock = json.loads(lock_raw)
    if (type(lock) is not dict or lock.get("tool") != "esmini" or lock.get("version") != LOCKED_VERSION
            or lock.get("platform") != "windows-x86_64"):
        raise ToolUnavailable("esmini版本或平台未锁定，不能执行")
    executable_parts = _relative(lock.get("executable"))
    root = executable
    for _ in executable_parts:
        root = root.parent
    if root.joinpath(*executable_parts).resolve(strict=True) != executable:
        raise ToolUnavailable("esmini可执行路径与上游锁目录结构不符")
    rows = lock.get("requiredFiles")
    if type(rows) is not list or not 0 < len(rows) <= MAX_FILES:
        raise ToolUnavailable("esmini完整依赖文件锁不完整")
    seen, total = set(), 0
    for row in rows:
        if type(row) is not dict or set(row) != {"path", "sha256", "bytes"}:
            raise ToolUnavailable("esmini依赖文件锁字段不完整")
        parts = _relative(row["path"])
        size, expected = row["bytes"], row["sha256"]
        if (row["path"] in seen or type(size) is not int or not 0 < size <= MAX_TOTAL_BYTES
                or type(expected) is not str or not SHA.fullmatch(expected)):
            raise ToolUnavailable("esmini依赖文件版本摘要无效")
        seen.add(row["path"])
        total += size
        if total > MAX_TOTAL_BYTES:
            raise ToolUnavailable("esmini锁定文件总量超过约定上限")
        path = root.joinpath(*parts)
        if not path.is_file() or path.is_symlink() or path.resolve(strict=True) != path or path.stat().st_size != size:
            raise ToolUnavailable("esmini安装缺文件、含链接或长度不符：" + row["path"])
        digest = sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(256 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != expected:
            raise ToolUnavailable("esmini安装文件摘要不符：" + row["path"])
    if lock["executable"] not in seen:
        raise ToolUnavailable("esmini可执行文件未列入摘要锁")
    # The pinned player reads root/config.yml by default and Windows searches
    # the executable directory for DLLs. Neither an extra configuration nor an
    # unlisted application DLL may silently alter the admitted command.
    for directory in (root, executable.parent):
        for extra in directory.iterdir():
            lowered = extra.name.lower()
            relevant = (lowered.endswith(".dll") or
                        lowered.startswith("config") and lowered.endswith((".yml", ".yaml")))
            if relevant and extra.relative_to(root).as_posix() not in seen:
                raise ToolUnavailable("esmini安装含未锁定的动态库或默认配置：" + extra.name)
    probe = lock.get("probe")
    if (type(probe) is not dict or set(probe) != {"args", "expectedText", "expectedRevision", "expectedExitCode"}
            or probe["args"] != ["--version"] or type(probe["expectedText"]) is not str
            or probe["expectedText"] != "esmini GIT TAG: v" + LOCKED_VERSION
            or type(probe["expectedRevision"]) is not str or len(probe["expectedRevision"]) > 256
            or not probe["expectedRevision"].startswith("esmini GIT REV: v" + LOCKED_VERSION + "-")
            or type(probe["expectedExitCode"]) is not int or probe["expectedExitCode"] not in (0, 4294967295)):
        raise ToolUnavailable("esmini版本探针必须是已核固定参数与实际版本输出")
    recording = lock.get("recording")
    if (type(recording) is not dict or recording.get("format") != "esmini-csv-3.13.0"
            or recording.get("stepS") != .05 or recording.get("maxBytes") != 8 * 1024 * 1024
            or recording.get("args") != RECORDING_ARGS):
        raise ToolUnavailable("esmini记录格式、参数或产物限额未锁定")
    license = lock.get("license")
    if type(license) is dict and "file" in license:
        path = Path(__file__).resolve().parents[2].joinpath(*_relative(license["file"]))
        if (not path.is_file() or path.is_symlink() or path.stat().st_size > 64 * 1024
                or sha256(path.read_bytes()).hexdigest() != license.get("sha256")):
            raise ToolUnavailable("esmini许可证原件缺失或摘要不符")
    return executable, root, lock, sha256(lock_raw).hexdigest()


async def nominal_admission():
    """Byte/command admission only, no probe and no process; never means ready."""
    configured = os.environ.get("ESMINI_BIN", "").strip()
    if not configured:
        raise ToolUnavailable("ESMINI_BIN 未配置，离线工具未接入")
    try:
        executable, root, lock, lock_sha = await asyncio.to_thread(_inspect, configured)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        if isinstance(exc, ToolUnavailable):
            raise
        raise ToolUnavailable("esmini上游锁或安装目录不可读、缺失或无效") from exc
    return {"executable": str(executable), "root": str(root), "version": lock["version"],
            "lockSha256": lock_sha, "status": "unprobed", "passed": None}


async def _probe_owned(cancel_event=None):
    configured = os.environ.get("ESMINI_BIN", "").strip()
    if not configured:
        return {"status": "not-configured", "version": None, "passed": None,
                "detail": "ESMINI_BIN 未配置，离线工具未接入"}
    cleanup_confirmed = True
    try:
        executable, root, lock, lock_sha = await asyncio.to_thread(_inspect, configured)
        probe = await run_process([str(executable), "--version"], cwd=root, timeout=5,
                                  max_output=64 * 1024, cancel_event=cancel_event)
        cleanup_confirmed = probe.get("cleanupConfirmed") is True
        lines = probe.get("stdout", "").splitlines()
        if (probe.get("status") != "ran" or probe.get("exitCode") != lock["probe"]["expectedExitCode"]
                or probe.get("cleanupConfirmed") is not True
                or lock["probe"]["expectedText"] not in lines or lock["probe"]["expectedRevision"] not in lines):
            raise ToolUnavailable("esmini真实版本探针失败或输出与锁定版本不一致")
        return {"status": "ready", "version": lock["version"], "passed": None, "cleanupConfirmed": True,
                "executable": str(executable), "root": str(root), "lockSha256": lock_sha,
                "revision": lock["probe"]["expectedRevision"],
                "recording": lock["recording"],
                "probe": {key: probe.get(key) for key in ("status", "exitCode", "stdout", "stderr", "cleanupConfirmed", "durationMs")},
                "detail": "完整锁定文件摘要及真实版本探针已核验；场景执行结果须另行验证"}
    except asyncio.CancelledError:
        return {"status": "unavailable", "version": None, "passed": False, "cleanupConfirmed": False,
                "detail": "版本探针取消后的清理回执未取得，执行槽保持锁定"}
    except (ToolUnavailable, OSError, ValueError, KeyError, TypeError, RuntimeError):
        return {"status": "unavailable", "version": None, "passed": False, "cleanupConfirmed": cleanup_confirmed,
                "detail": "esmini未锁定、安装不完整或真实版本探针失败；禁止执行"}


async def esmini_status():
    if not SLOT.acquire(blocking=False):
        return {"status": "busy", "version": None, "passed": None,
                "detail": "离线工具执行槽繁忙，未启动额外版本探针"}
    release = True
    try:
        evidence = await _probe_owned()
        release = evidence.get("cleanupConfirmed", True) is True
        return evidence
    finally:
        if release:
            SLOT.release()


async def admitted_installation(*, slot_owned=False, cancel_event=None):
    evidence = await _probe_owned(cancel_event) if slot_owned else await esmini_status()
    if evidence["status"] != "ready":
        raise ToolUnavailable(evidence["detail"], cleanup_confirmed=evidence.get("cleanupConfirmed", True) is True)
    return Path(evidence["executable"]), Path(evidence["root"]), evidence
