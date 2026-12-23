"""Bounded asynchronous ownership of one offline process tree.

Callers own admission and executable trust. This module never invokes a shell,
never grants a second scheduling slot, and never calls CARLA. Cancellation is a
structured result so an unconfirmed cleanup cannot disappear with a cancelled
awaiting task. A Windows child remains suspended until its non-breakaway Job
Object owns it; POSIX children inherit a new process group/session.
"""
from __future__ import annotations

import asyncio
import math
import os
from pathlib import Path
import signal
import subprocess
import threading
import time

MAX_OUTPUT = 512 * 1024
CLEANUP_TIMEOUT_S = 5.0
POLL_SECONDS = 0.01


class _CleanupUnconfirmed(OSError):
    pass


class _PosixGroup:
    creation_options = {"start_new_session": True}

    def __init__(self):
        self.pid = None

    def assign(self, process):
        self.pid = process.pid

    def resume(self, process):
        pass

    def active(self):
        if self.pid is None:
            return False
        try:
            os.killpg(self.pid, 0)
            return True
        except ProcessLookupError:
            return False

    def terminate(self):
        if self.pid is not None:
            try:
                os.killpg(self.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def close(self):
        pass


if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    class _BasicLimitInformation(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class _IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ulonglong) for name in
                    ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                     "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class _ExtendedLimitInformation(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", _BasicLimitInformation), ("IoInfo", _IoCounters),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    class _BasicAccountingInformation(ctypes.Structure):
        _fields_ = [("TotalUserTime", ctypes.c_longlong), ("TotalKernelTime", ctypes.c_longlong),
                    ("ThisPeriodTotalUserTime", ctypes.c_longlong), ("ThisPeriodTotalKernelTime", ctypes.c_longlong),
                    ("TotalPageFaultCount", wintypes.DWORD), ("TotalProcesses", wintypes.DWORD),
                    ("ActiveProcesses", wintypes.DWORD), ("TotalTerminatedProcesses", wintypes.DWORD)]

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    _kernel.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _kernel.SetInformationJobObject.restype = wintypes.BOOL
    _kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _kernel.AssignProcessToJobObject.restype = wintypes.BOOL
    _kernel.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                                 wintypes.DWORD, ctypes.c_void_p]
    _kernel.QueryInformationJobObject.restype = wintypes.BOOL
    _kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _kernel.TerminateJobObject.restype = wintypes.BOOL
    _kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel.CloseHandle.restype = wintypes.BOOL
    _kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel.OpenProcess.restype = wintypes.HANDLE
    _kernel.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
    _kernel.IsProcessInJob.restype = wintypes.BOOL
    _kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _kernel.WaitForSingleObject.restype = wintypes.DWORD
    _ntdll = ctypes.WinDLL("ntdll")
    _ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]
    _ntdll.NtResumeProcess.restype = wintypes.LONG

    class _WindowsJob:
        # Popen closes its initial thread handle. Resume the suspended process
        # only after AssignProcessToJobObject succeeds; no child code runs first.
        creation_options = {"creationflags": 0x00000004 | subprocess.CREATE_NO_WINDOW}  # CREATE_SUSPENDED

        def __init__(self):
            self._process_handles = {}
            self.handle = _kernel.CreateJobObjectW(None, None)
            if not self.handle:
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                limits = _ExtendedLimitInformation()
                limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                if not _kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
                    raise ctypes.WinError(ctypes.get_last_error())
            except BaseException:
                try:
                    self.close()
                except OSError as exc:
                    raise _CleanupUnconfirmed("Windows Job初始化失败且句柄释放未确认") from exc
                raise

        def assign(self, process):
            if not _kernel.AssignProcessToJobObject(self.handle, wintypes.HANDLE(int(process._handle))):
                raise ctypes.WinError(ctypes.get_last_error())

        def resume(self, process):
            status = _ntdll.NtResumeProcess(wintypes.HANDLE(int(process._handle)))
            if status < 0:
                raise OSError(f"Suspended tool could not resume (NTSTATUS 0x{status & 0xffffffff:08x})")

        def active(self):
            info = _BasicAccountingInformation()
            if not _kernel.QueryInformationJobObject(self.handle, 1, ctypes.byref(info), ctypes.sizeof(info), None):
                raise ctypes.WinError(ctypes.get_last_error())
            # Job accounting may reach zero before terminated descendants'
            # process objects signal exit, especially when they own no pipes.
            # Retained handles identify the original processes, not reused PIDs.
            pending = False
            for handle in self._process_handles.values():
                state = _kernel.WaitForSingleObject(handle, 0)
                if state == 0x00000102:  # WAIT_TIMEOUT: actual process not exited.
                    pending = True
                elif state != 0:  # WAIT_OBJECT_0 is the only confirmed exit.
                    raise ctypes.WinError(ctypes.get_last_error())
            return info.ActiveProcesses != 0 or pending

        def _retain_members(self):
            # Snapshot before TerminateJobObject: terminated processes can leave
            # the Job PID list before their exit handles become signalled.
            capacity = 32
            while True:
                size = 8 + ctypes.sizeof(ctypes.c_size_t) * capacity
                raw = ctypes.create_string_buffer(size)
                ok = _kernel.QueryInformationJobObject(self.handle, 3, raw, size, None)
                assigned = wintypes.DWORD.from_buffer(raw, 0).value
                count = wintypes.DWORD.from_buffer(raw, 4).value
                if ok:
                    if count > capacity:
                        raise _CleanupUnconfirmed('Windows Job process list exceeded its buffer')
                    break
                error = ctypes.get_last_error()
                if error != 234 or capacity >= 4096:  # ERROR_MORE_DATA
                    raise ctypes.WinError(error)
                capacity = min(4096, max(capacity * 2, assigned))
            pids = (ctypes.c_size_t * count).from_buffer(raw, 8)
            for pid in pids:
                if pid in self._process_handles:
                    continue
                # QUERY_LIMITED_INFORMATION is used solely to verify membership;
                # no PID-based termination or cross-process access is performed.
                handle = _kernel.OpenProcess(0x00100000 | 0x1000, False, pid)
                if not handle:
                    error = ctypes.get_last_error()
                    if error == 87:  # ERROR_INVALID_PARAMETER: process already gone.
                        continue
                    raise ctypes.WinError(error)
                belongs = wintypes.BOOL()
                if not _kernel.IsProcessInJob(handle, self.handle, ctypes.byref(belongs)):
                    error = ctypes.get_last_error()
                    _kernel.CloseHandle(handle)
                    raise ctypes.WinError(error)
                if belongs.value:
                    self._process_handles[pid] = handle
                elif not _kernel.CloseHandle(handle):
                    raise ctypes.WinError(ctypes.get_last_error())

        def terminate(self):
            self._retain_members()
            if not _kernel.TerminateJobObject(self.handle, 1):
                raise ctypes.WinError(ctypes.get_last_error())

        def close(self):
            errors = []
            if self.handle:
                handle, self.handle = self.handle, None
                if not _kernel.CloseHandle(handle):
                    errors.append(ctypes.get_last_error())
            for pid, handle in list(self._process_handles.items()):
                if _kernel.CloseHandle(handle):
                    del self._process_handles[pid]
                else:
                    errors.append(ctypes.get_last_error())
            if errors:
                raise ctypes.WinError(errors[0])


def _validate(args, cwd, timeout, cancel_event, max_output, env=None):
    if (type(args) is not list or not args or any(type(arg) is not str or "\0" in arg for arg in args)
            or not args[0].strip()):
        raise ValueError("工具命令须为非空字符串参数列表，不接受shell命令")
    root = Path(cwd)
    if not root.is_absolute() or not root.is_dir():
        raise ValueError("工具工作目录须为存在的绝对目录")
    if type(timeout) not in (float, int) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("工具时限须为有限正数")
    if type(max_output) is not int or not 0 < max_output <= MAX_OUTPUT:
        raise ValueError("每路输出上限须为1至512KiB的整数")
    if cancel_event is not None and not isinstance(cancel_event, threading.Event):
        raise ValueError("工具取消信号须为threading.Event")
    if env is not None and (type(env) is not dict or len(env) > 128 or any(
            type(key) is not str or not key or "=" in key or "\0" in key
            or type(value) is not str or "\0" in value for key, value in env.items())):
        raise ValueError("工具环境须为有界字符串目录，不能含空键、等号或NUL")
    return root


def _run_sync(args, cwd, timeout, cancel_event, max_output, caller_cancelled, env=None):
    started = time.monotonic()
    result = {"status": "error", "exitCode": None, "stdout": "", "stderr": "",
              "cleanupConfirmed": True, "pid": None, "durationMs": 0.0}
    process, tree, assigned = None, None, False
    readers, reader_streams, buffers, read_errors = [], [], [bytearray(), bytearray()], []
    exceeded = threading.Event()
    cleanup_errors = []

    def cancelled():
        return caller_cancelled.is_set() or cancel_event is not None and cancel_event.is_set()

    def drain(stream, buffer):
        try:
            while True:
                chunk = stream.read1(8192)
                if not chunk:
                    return
                remaining = max_output - len(buffer)
                buffer.extend(chunk[:remaining])
                if len(chunk) > remaining:
                    exceeded.set()
        except (OSError, ValueError) as exc:
            read_errors.append("read:" + type(exc).__name__)
        finally:
            try:
                stream.close()
            except (OSError, ValueError) as exc:
                read_errors.append("pipe-close:" + type(exc).__name__)

    try:
        root = _validate(args, cwd, timeout, cancel_event, max_output, env)
        if cancelled():
            result["status"] = "cancelled"
            return result
        tree = _WindowsJob() if os.name == "nt" else _PosixGroup()
        process = subprocess.Popen(args, cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, close_fds=True, shell=False, env=env, **tree.creation_options)
        result["pid"] = process.pid
        # On Windows, a failure here leaves only one suspended child. The
        # cleanup path kills that child directly; it must never be resumed.
        tree.assign(process)
        assigned = True
        for index, stream in enumerate((process.stdout, process.stderr)):
            reader = threading.Thread(target=drain, args=(stream, buffers[index]), daemon=True,
                                      name=f"aw-hil-tool-{process.pid}-{'stdout' if index == 0 else 'stderr'}")
            reader.start()
            readers.append(reader)
            reader_streams.append(stream)
        if cancelled():
            result["status"] = "cancelled"
        elif time.monotonic() >= started + timeout:
            result["status"] = "timeout"
        else:
            tree.resume(process)
            deadline = started + timeout
            while True:
                if cancelled():
                    result["status"] = "cancelled"
                    break
                if exceeded.is_set():
                    result["status"] = "output-limit"
                    break
                if read_errors:
                    result.update(status="error", detail="工具输出读取失败")
                    break
                if process.poll() is not None:
                    result["status"] = "ran"
                    # Windows process handles can become signalled just before
                    # Job accounting publishes its zero-active transition. Poll
                    # the actual tree state briefly; do not label that race as
                    # an orphan or wait on inherited pipes without a deadline.
                    settle = min(deadline, time.monotonic() + .15)
                    while tree.active() and not cancelled() and time.monotonic() < settle:
                        caller_cancelled.wait(min(POLL_SECONDS, max(0, settle - time.monotonic())))
                    if cancelled():
                        result["status"] = "cancelled"
                    elif tree.active():
                        result.update(status="error", detail="工具父进程已退出但仍有后代，已请求收束进程树")
                    break
                if time.monotonic() >= deadline:
                    result["status"] = "timeout"
                    break
                caller_cancelled.wait(min(POLL_SECONDS, max(0, deadline - time.monotonic())))
    except (OSError, ValueError, TypeError, OverflowError, RuntimeError) as exc:
        result.update(status="error", detail=f"工具进程未完成：{type(exc).__name__}: {str(exc)[:512]}")
        if isinstance(exc, _CleanupUnconfirmed):
            result["cleanupConfirmed"] = False
    finally:
        if process is not None:
            result["cleanupConfirmed"] = False
            cleanup_deadline = time.monotonic() + CLEANUP_TIMEOUT_S
            try:
                if assigned:
                    if tree.active():
                        tree.terminate()
                elif process.poll() is None:
                    process.kill()  # Never resumed on Windows if assignment failed.
            except (OSError, ValueError) as exc:
                cleanup_errors.append("terminate:" + type(exc).__name__)
            try:
                process.wait(timeout=max(0, cleanup_deadline - time.monotonic()))
            except (OSError, subprocess.TimeoutExpired) as exc:
                cleanup_errors.append("wait:" + type(exc).__name__)
            if assigned:
                try:
                    while tree.active() and time.monotonic() < cleanup_deadline:
                        time.sleep(min(POLL_SECONDS, max(0, cleanup_deadline - time.monotonic())))
                    if tree.active():
                        cleanup_errors.append("process-tree-still-active")
                except (OSError, ValueError) as exc:
                    cleanup_errors.append("tree-query:" + type(exc).__name__)
            for reader in readers:
                reader.join(max(0, cleanup_deadline - time.monotonic()))
            if any(reader.is_alive() for reader in readers):
                cleanup_errors.append("output-pipe-still-owned")
            # Assignment can fail before reader startup. A suspended, reaped
            # child cannot have created descendants or left inherited pipes.
            for stream in (process.stdout, process.stderr):
                if stream is not None and stream not in reader_streams:
                    try:
                        stream.close()
                    except (OSError, ValueError) as exc:
                        cleanup_errors.append("pipe-close:" + type(exc).__name__)
            result["exitCode"] = process.returncode
            if process.returncode is None:
                cleanup_errors.append("parent-not-reaped")
        if tree is not None:
            try:
                tree.close()  # KILL_ON_JOB_CLOSE is also the final Windows safety net.
            except (OSError, ValueError) as exc:
                cleanup_errors.append("tree-close:" + type(exc).__name__)
        if process is not None and os.name == "nt" and process.returncode is not None:
            try:
                process._handle.Close()
            except (OSError, ValueError) as exc:
                cleanup_errors.append("process-handle-close:" + type(exc).__name__)
        if process is not None:
            cleanup_errors.extend(error for error in read_errors if error.startswith("pipe-close:"))
            result["cleanupConfirmed"] = not cleanup_errors
        elif cleanup_errors:
            result["cleanupConfirmed"] = False
        if cleanup_errors:
            result["detail"] = "工具资源清理未确认：" + ",".join(cleanup_errors)
            if result["status"] == "ran":
                result["status"] = "error"
        if exceeded.is_set() and result["status"] == "ran":
            result["status"] = "output-limit"
        if read_errors and result["status"] == "ran":
            result.update(status="error", detail="工具输出未完整读回")
        result["stdout"] = bytes(buffers[0]).decode("utf-8", "replace")
        result["stderr"] = bytes(buffers[1]).decode("utf-8", "replace")
        result["durationMs"] = round((time.monotonic() - started) * 1000, 3)
    return result


async def run_process(args, cwd, timeout, cancel_event=None, max_output=MAX_OUTPUT, env=None):
    """Return bounded execution and cleanup evidence without blocking the loop.

    ``cancel_event`` must be a threading.Event. Cancelling the awaiting asyncio
    task signals the owned process, waits for its bounded cleanup, then returns
    the same structured result instead of losing cleanup evidence to cancellation.
    No new native write is ever started as a retry.
    """
    # Copy deployment-owned environment before entering the worker; mutation
    # by the caller cannot race CreateProcess or alter the parent environment.
    environment = dict(env) if isinstance(env, dict) else env
    caller_cancelled = threading.Event()
    worker = asyncio.create_task(asyncio.to_thread(_run_sync, args, cwd, timeout, cancel_event, max_output,
                                                 caller_cancelled, environment))
    while True:
        try:
            return await asyncio.shield(worker)
        except asyncio.CancelledError:
            caller_cancelled.set()
            if worker.done():
                return worker.result()
