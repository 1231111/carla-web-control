"""Operating-system primitives for the local Windows workstation launcher."""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import http.client
import io
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
from urllib.error import HTTPError
from urllib.parse import urlsplit


def get_json(url, timeout=2., headers=None):
    """Read a local HTTP document without forwarding credentials through proxies or redirects."""
    endpoint = urlsplit(url)
    if (endpoint.scheme != "http" or endpoint.hostname not in {"127.0.0.1", "localhost", "::1"}
            or endpoint.username is not None or endpoint.password is not None):
        raise ValueError("Expected a loopback HTTP endpoint")
    connection = http.client.HTTPConnection(endpoint.hostname, endpoint.port, timeout=timeout)
    try:
        location = endpoint.path or "/"
        if endpoint.query:
            location += "?" + endpoint.query
        connection.request("GET", location, headers=headers or {})
        response = connection.getresponse()
        if response.status != 200:
            body = response.read(8193)
            # Discard oversized error bodies so readiness checks never parse truncated JSON.
            raise HTTPError(url, response.status, response.reason, response.headers,
                            io.BytesIO(body if len(body) <= 8192 else b""))
        body = response.read(4 * 1024 * 1024 + 1)
        if len(body) > 4 * 1024 * 1024:
            raise ValueError("HTTP health reply exceeds 4 MiB")
        result = json.loads(body)
        if not isinstance(result, dict):
            raise ValueError("Expected a JSON object")
        return result
    except http.client.HTTPException as exc:
        raise OSError("Invalid local HTTP response") from exc
    finally:
        connection.close()


def port_owners(port: int) -> set[int]:
    """Listener PIDs across IPv4 and IPv6. Never treat an inspection failure as a free port."""
    command = Path(os.environ["SystemRoot"]) / "System32" / "netstat.exe"
    result = subprocess.run([command, "-ano"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            check=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
    owners = set()
    for line in result.stdout.splitlines():
        cols = line.split()
        if (len(cols) == 5 and cols[0] == b"TCP" and cols[2] in {b"0.0.0.0:0", b"[::]:0"}
                and cols[1].rsplit(b":", 1)[-1] == str(port).encode("ascii")):
            owners.add(int(cols[4]))
    return owners


def spawn_service(name, argv, cwd, env, log_dir):
    logs = Path(log_dir)
    logs.mkdir(parents=True, exist_ok=True)
    if not name or Path(name).name != name:
        raise ValueError("Service name must be one filename")
    with (logs / (name + ".log")).open("ab") as output:
        return subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=output,
                                stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)


@contextmanager
def startup_lock(runtime_dir):
    """Windows releases this byte-range lock on exit, including a launcher crash."""
    import msvcrt
    directory = Path(runtime_dir)
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "start-all.lock").open("a+b") as lock_file:
        lock_file.seek(0)
        try:
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError("Another workstation startup is in progress; see its console.") from exc
        try:
            yield
        finally:
            lock_file.seek(0)
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)


def _valid_key(value):
    if not 32 <= len(value) <= 4096 or any(not 33 <= ord(c) <= 126 for c in value):
        raise ValueError("Invalid local execution key (expected 32-4096 printable ASCII characters)")
    return value


def _read_key_bytes(path):
    import msvcrt
    # MoveFile briefly retains DELETE access after publishing its new name.
    # Readers must share DELETE as well as READ/WRITE, even on their first open.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    open_file = kernel.CreateFileW
    open_file.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                          wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    open_file.restype = wintypes.HANDLE
    handle = open_file(str(path), 0x80000000, 0x7, None, 3, 0x80, None)
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        kernel.CloseHandle(wintypes.HANDLE(handle))
        raise
    with os.fdopen(fd, "rb") as src:
        return src.read(4099)


def execution_key(runtime_dir):
    """Publish a whole key once; simultaneous launchers reuse the winner's file."""
    directory = Path(runtime_dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "execution-key.txt"
    configured = os.environ.get("AW_HIL_CARLA_EXECUTION_KEY")
    if configured is not None:
        _valid_key(configured)

    def read():
        raw = _read_key_bytes(path)
        if len(raw) > 4098:
            raise ValueError("Invalid execution key file length")
        try:
            key = _valid_key(raw.decode("ascii").rstrip("\r\n"))
        except UnicodeError:
            raise ValueError("Invalid execution key file encoding") from None
        if configured is not None and not secrets.compare_digest(configured, key):
            raise ValueError("Configured execution key and the existing local key file differ")
        return key

    try:
        return read()
    except FileNotFoundError:
        key = configured or secrets.token_hex(32)
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as tmp:
        pending = Path(tmp.name)
        try:
            tmp.write(key.encode("ascii"))
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            tmp.close()
            pending.unlink(missing_ok=True)
            raise
    try:
        try:
            # On Windows rename never overwrites an existing destination.
            os.rename(pending, path)
        except FileExistsError:
            pass
        return read()
    finally:
        pending.unlink(missing_ok=True)


@dataclass(frozen=True)
class ProcessIdentity:
    pid: int
    created: int


@contextmanager
def _process_handle(pid, rights):
    import _winapi
    handle = _winapi.OpenProcess(rights, False, pid)
    try:
        yield handle
    finally:
        _winapi.CloseHandle(handle)


def _creation_time(handle):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    times = [wintypes.FILETIME() for _ in range(4)]
    if not kernel.GetProcessTimes(wintypes.HANDLE(handle), *(ctypes.byref(t) for t in times)):
        raise ctypes.WinError(ctypes.get_last_error())
    return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime


def _windows_argv(command):
    """Windows quoting rules, including paths with spaces."""
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    parse = shell.CommandLineToArgvW
    parse.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    parse.restype = ctypes.POINTER(wintypes.LPWSTR)
    count = ctypes.c_int()
    result = parse(command, ctypes.byref(count))
    if not result:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return result[:count.value]
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(result, ctypes.c_void_p))


def _is_gateway(row, backend_dir):
    dirs = backend_dir if isinstance(backend_dir, (list, tuple)) else (backend_dir,)
    command = row.get("CommandLine")
    if not command:
        return False
    args = _windows_argv(command)[1:]
    if args[:1] == ["-u"]:
        args = args[1:]
    # 云控考试入口由 exam_services._local_checkout_environment 以模块方式启动
    # （-m aw_cloud_control.cluster_api），不是 main.py；这里按工程内的真实模块文件确认归属。
    if args[:2] == ["-m", "aw_cloud_control.cluster_api"]:
        return any((Path(d) / "aw_cloud_control" / "cluster_api.py").is_file() for d in dirs)
    if len(args) != 1:
        return False
    script = Path(args[0])
    return args[0].lower() == "main.py" or (script.is_absolute()
                                            and script in {Path(d).resolve() / "main.py" for d in dirs})


def gateway_process(pid, backend_dir, python_exe):
    """Recognize the checked-out gateway, including a Windows venv redirector parent.

    Callers additionally verify the HTTP data-file identity and idle world before stop.
    """
    dirs = backend_dir if isinstance(backend_dir, (list, tuple)) else (backend_dir,)
    interpreter = Path(python_exe).resolve()
    if type(pid) is not int or pid <= 0 or not any((Path(d) / "main.py").is_file() for d in dirs):
        return None
    # CIM only retrieves this PID and its parent. Do not inspect process environments.
    script = """
        $ErrorActionPreference='Stop'
        [Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
        $proc=Get-CimInstance Win32_Process -Filter 'ProcessId=PID_VALUE'
        if (!$proc) { exit 1 }
        $parent=Get-CimInstance Win32_Process -Filter ("ProcessId=" + $proc.ParentProcessId)
        @($proc,$parent) | Where-Object { $_ } |
            Select-Object ExecutablePath,CommandLine,@{n='born';e={$_.CreationDate.ToFileTimeUtc()}} |
            ConvertTo-Json -Compress
    """.replace("PID_VALUE", str(pid))
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        with _process_handle(pid, 0x1000) as handle:  # PROCESS_QUERY_LIMITED_INFORMATION
            born = _creation_time(handle)
            queried = subprocess.run([powershell, "-NoProfile", "-NonInteractive", "-Command", script],
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=12,
                                     check=True, creationflags=subprocess.CREATE_NO_WINDOW)
            rows = json.loads(queried.stdout.decode("utf8"))
            rows = rows if isinstance(rows, list) else [rows]
            child = rows[0]
            if not _is_gateway(child, backend_dir):
                return None
            exe = Path(child.get("ExecutablePath") or "")
            if exe != interpreter:
                config = interpreter.parent.parent / "pyvenv.cfg"
                keys = dict(line.split(" = ", 1) for line in config.read_text(encoding="utf8").splitlines()
                            if " = " in line)
                # A venv created by the project venv records its redirector as
                # 'executable'. Windows runs the base Python from 'home'.
                base_interpreters = {Path(keys[name]) / interpreter.name if name == "home" else Path(keys[name])
                                     for name in ("executable", "home") if keys.get(name)}
                if (len(rows) != 2 or exe not in base_interpreters
                        or Path(rows[1].get("ExecutablePath") or "") != interpreter
                        or rows[1]["born"] > child["born"] or not _is_gateway(rows[1], backend_dir)):
                    return None
            return ProcessIdentity(pid, born)
    except (OSError, ValueError, subprocess.SubprocessError, IndexError, KeyError):
        return None


def stop_gateway(identity, still_safe):
    """Recheck service and source under the same kernel process handle used to stop."""
    import _winapi
    if not isinstance(identity, ProcessIdentity):
        raise RuntimeError("Gateway process ownership could not be verified")
    # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_TERMINATE.
    with _process_handle(identity.pid, 0x101001) as handle:
        if (_creation_time(handle) != identity.created or not still_safe()
                or _winapi.WaitForSingleObject(handle, 0) != _winapi.WAIT_TIMEOUT):
            raise RuntimeError("Gateway process identity or live session changed; restart cancelled")
        _winapi.TerminateProcess(handle, 0)
        if _winapi.WaitForSingleObject(handle, 10000) != _winapi.WAIT_OBJECT_0:
            raise RuntimeError("Gateway stop was not confirmed")
