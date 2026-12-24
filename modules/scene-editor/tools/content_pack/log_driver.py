"""Trusted subprocess leaf: persistent bounded logs, inherited owner process tree."""
import argparse
import json
from pathlib import Path
import subprocess
import time


def owned_windows_processes():
    """Describe only processes in our inherited Job Object at leaf exit."""
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    query = kernel.QueryInformationJobObject
    query.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD,
                      ctypes.POINTER(wintypes.DWORD)]
    query.restype = wintypes.BOOL
    data = ctypes.create_string_buffer(65536)
    if not query(None, 3, data, len(data), None):
        raise ctypes.WinError(ctypes.get_last_error())
    count = ctypes.cast(ctypes.byref(data, 4), ctypes.POINTER(wintypes.DWORD)).contents.value
    ids = ctypes.cast(ctypes.byref(data, 8), ctypes.POINTER(ctypes.c_size_t))
    open_process = kernel.OpenProcess
    open_process.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    open_process.restype = wintypes.HANDLE
    image_name = kernel.QueryFullProcessImageNameW
    image_name.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                          ctypes.POINTER(wintypes.DWORD)]
    image_name.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    rows = []
    for index in range(min(count, (len(data)-8)//ctypes.sizeof(ctypes.c_size_t))):
        pid = int(ids[index])
        handle = open_process(0x1000, False, pid)
        row = {'pid': pid}
        if handle:
            try:
                buffer = ctypes.create_unicode_buffer(32768)
                length = wintypes.DWORD(len(buffer))
                if image_name(handle, 0, buffer, ctypes.byref(length)):
                    row['executable'] = Path(buffer.value).name
            finally:
                kernel.CloseHandle(handle)
        rows.append(row)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phase', type=Path, required=True)
    args = parser.parse_args()
    phase = json.loads(args.phase.read_text(encoding='utf-8'))
    root = args.phase.resolve().parent
    command = phase['argv']
    if (type(command) is not list or not command or any(type(arg) is not str or '\x00' in arg for arg in command)
            or not Path(command[0]).is_absolute()):
        raise ValueError('invalid-command')
    out, err = root/'stdout.log', root/'stderr.log'
    with out.open('xb') as stdout, err.open('xb') as stderr:
        child = subprocess.Popen(command, cwd=phase['cwd'], env=phase['env'], shell=False,
            stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr, close_fds=True)
        while child.poll() is None:
            if sum(p.stat().st_size for p in (out, err)) > 64 * 1024**2:
                # The outer existing owner sees this descendant still alive and
                # terminates its complete tree before confirming cleanup.
                raise RuntimeError('build-log-limit-exceeded')
            time.sleep(.05)
        import os
        result = {'childPid':child.pid, 'childExitCode':child.returncode}
        if os.name == 'nt':
            try:
                result['ownedProcessesAtExit'] = owned_windows_processes()
            except OSError as exc:
                result['inspectionError'] = str(exc)
        (root/'leaf-exit.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
        return child.returncode


if __name__ == '__main__':
    raise SystemExit(main())
