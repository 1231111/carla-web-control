"""Single-owner checkpoint. Loading it permits reconciliation, never driving.

Store bounded lifecycle/lease intents, not a second frame recorder. A crash
during a frame still requires the gateway's authoritative receipt and guard.
"""
import hashlib
import json
import os
from pathlib import Path
import uuid


if os.name == "nt":
    import ctypes
    from ctypes import wintypes as win
    import msvcrt

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _open = _kernel.CreateFileW
    _open.argtypes = (win.LPCWSTR, win.DWORD, win.DWORD, win.LPVOID, win.DWORD, win.DWORD, win.HANDLE)
    _open.restype = win.HANDLE
    _rename = _kernel.SetFileInformationByHandle
    _rename.argtypes = (win.HANDLE, ctypes.c_int, win.LPVOID, win.DWORD)
    _rename.restype = win.BOOL
    _close = _kernel.CloseHandle
    _close.argtypes = (win.HANDLE,)
    _close.restype = win.BOOL

    class _RenameInfo(ctypes.Structure):
        _fields_ = [("flags", win.DWORD), ("root", win.HANDLE), ("length", win.DWORD),
                    ("name", win.WCHAR * 1)]

    def _checkpoint_fd(name, flags):
        # Writers own the new file until publication. Readers must permit
        # name replacement without permitting in-place modification.
        generic_read, generic_write, delete = 0x80000000, 0x40000000, 0x10000
        share_read, share_delete, create_new, open_existing = 1, 4, 1, 3
        writing = bool(flags & os.O_WRONLY)
        if writing:
            handle = _open(name, generic_write | delete, 0, None, create_new, 0, None)
        else:
            handle = _open(name, generic_read, share_read | share_delete, None, open_existing, 0, None)
        if handle == win.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return msvcrt.open_osfhandle(handle, (os.O_WRONLY if writing else os.O_RDONLY) | os.O_BINARY)
        except BaseException:
            _close(handle)
            raise

    def _publish(stream, path):
        # FileRenameInfoEx gives existing readers a stable old snapshot.
        # A single same-volume rename publishes the synced bytes. Never
        # ignore ACLs or read-only attributes and never retry the RPC.
        replace_existing, posix_semantics, rename_info_ex = 1, 2, 22
        name = str(path.absolute()).encode("utf-16-le")
        buf = ctypes.create_string_buffer(ctypes.sizeof(_RenameInfo) + len(name))
        info = _RenameInfo.from_buffer(buf)
        info.flags = replace_existing | posix_semantics
        info.length = len(name)
        ctypes.memmove(ctypes.addressof(buf) + _RenameInfo.name.offset, name, len(name))
        if not _rename(msvcrt.get_osfhandle(stream.fileno()), rename_info_ex, buf, len(buf)):
            raise ctypes.WinError(ctypes.get_last_error())
else:
    _checkpoint_fd = None

    def _publish(stream, path):
        os.replace(stream.name, path)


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
    pending = path.with_name(f".{uuid.uuid4().hex}.tmp")
    tmp = open(pending, "xb", opener=_checkpoint_fd)
    try:
        with tmp:
            tmp.write(hashlib.sha256(data).hexdigest().encode() + b"\n" + data)
            tmp.flush()
            os.fsync(tmp.fileno())
            _publish(tmp, path)
    finally:
        pending.unlink(missing_ok=True)


def load(store):
    path = _path(store)
    try:
        reader = open(path, "rb", opener=_checkpoint_fd)
    except FileNotFoundError:
        return None
    with reader:
        expected, _, data = reader.read().partition(b"\n")
    if expected != hashlib.sha256(data).hexdigest().encode():
        raise ValueError("执行恢复记录校验失败，须人工核对原网关持有者")
    record = json.loads(data)
    state = record["gatewayExecution"]
    state["recoveryOnly"] = True
    record.update(gatewayOutcomeUnknown=True, executionReady=False)
    # A restart changes allowed operations, not the recorded terminal reason.
    record.setdefault("stateReason", "管理服务重启，须只读对账后由原持有者安全退出")
    return record
