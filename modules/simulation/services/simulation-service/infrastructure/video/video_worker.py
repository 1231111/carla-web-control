"""Private live encoding process. No CARLA/app imports or engine operations."""
from __future__ import annotations

import json
import os
from pathlib import Path
import struct
import sys
import threading

_root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_root))
import importlib.util as _layout_import
_layout_spec = _layout_import.spec_from_file_location('_aw_simulation_service_worker_layout', _root / "source_layout.py")
_layout = _layout_import.module_from_spec(_layout_spec)
_layout_spec.loader.exec_module(_layout)
sys.path.insert(0, str(_layout.shared_root().parent))
from cluster_runtime.camera_ipc import _read_exact
from infrastructure.video.encoding import FrameEncoder


def monitor_parent(parent_pid):
    if os.name == 'nt':
        import ctypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel.WaitForSingleObject.restype = ctypes.c_uint32
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x00100000, False, parent_pid)
        if not handle:
            os._exit(2)
        try:
            kernel.WaitForSingleObject(handle, 0xffffffff)
            os._exit(0)
        finally:
            kernel.CloseHandle(handle)
    else:
        import time
        while os.getppid() == parent_pid:
            time.sleep(.25)
        os._exit(0)


def emit(header, payload=b''):
    header['payload_bytes'] = len(payload)
    body = json.dumps(header, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')
    sys.stdout.buffer.write(struct.pack('<I', len(body))+body+payload)
    sys.stdout.buffer.flush()


def main():
    parent_pid = int(sys.argv[1])
    threading.Thread(target=monitor_parent, args=(parent_pid,), daemon=True).start()
    encoder = FrameEncoder()
    emit({'type': 'ready', 'pid': os.getpid()})
    try:
        while True:
            size = struct.unpack('<I', _read_exact(sys.stdin.buffer, 4))[0]
            if not 0 < size <= 65536:
                raise ValueError('Invalid live-video header length')
            header = json.loads(_read_exact(sys.stdin.buffer, size))
            width, height, count = header['width'], header['height'], header['payload_bytes']
            if (not all(isinstance(v, int) and not isinstance(v, bool) for v in (width,height,count)) or
                    width <= 0 or height <= 0 or count != width*height*4 or count > 64*1024*1024):
                raise ValueError('Invalid live-video BGRA dimensions')
            raw = _read_exact(sys.stdin.buffer, count)
            output, payload = encoder.encode(header, raw)
            emit({'type': 'result', 'source': header['source'], 'revision': header['revision'],
                  'frame': header['frame'], 'measurement_time': header.get('measurement_time'), **output}, payload)
    except EOFError:
        pass
    except Exception as exc:
        emit({'type': 'fault', 'error': str(exc)})
    finally:
        encoder.close()


if __name__ == '__main__':
    main()
