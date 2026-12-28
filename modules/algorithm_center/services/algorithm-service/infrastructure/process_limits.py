"""OS-enforced worker ownership and declared process memory/CPU limits."""
from __future__ import annotations
import ctypes
import os
import signal

class WindowsJob:
    def __init__(self, process, resource):
        from ctypes import wintypes as w
        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", w.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t),
                        ("ActiveProcessLimit", w.DWORD), ("Affinity", ctypes.c_size_t), ("PriorityClass", w.DWORD), ("SchedulingClass", w.DWORD)]
        class Counters(ctypes.Structure):
            _fields_ = [(name, ctypes.c_uint64) for name in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount", "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]
        class Extended(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", Counters), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]
        class Cpu(ctypes.Structure): _fields_ = [("ControlFlags", w.DWORD), ("CpuRate", w.DWORD)]
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]; kernel.CreateJobObjectW.restype = w.HANDLE
        kernel.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
        kernel.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
        kernel.CloseHandle.argtypes = [w.HANDLE]
        self.kernel, self.handle = kernel, kernel.CreateJobObjectW(None, None)
        if not self.handle: raise OSError(ctypes.get_last_error(), "CreateJobObjectW")
        limits = Extended(); limits.BasicLimitInformation.LimitFlags = 0x2000 | 0x0200 | 0x0008
        limits.BasicLimitInformation.ActiveProcessLimit = 32
        limits.JobMemoryLimit = resource["memoryMb"] * 1024 * 1024
        cpu = Cpu(0x1 | 0x4, max(1, min(10000, int(resource["cpuCores"] / max(1, os.cpu_count() or 1) * 10000))))
        if not (kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits))
                and kernel.SetInformationJobObject(self.handle, 15, ctypes.byref(cpu), ctypes.sizeof(cpu))
                and kernel.AssignProcessToJobObject(self.handle, w.HANDLE(int(process._handle)))):
            error = ctypes.get_last_error(); self.close(); raise OSError(error, "worker job limits unavailable")

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle); self.handle = None

def posix_limits(resource):
    """Pre-exec memory/file/process limits; CPU scheduling capped by selected affinity."""
    def apply():
        import resource as native
        memory = resource["memoryMb"] * 1024 * 1024
        native.setrlimit(native.RLIMIT_AS, (memory, memory))
        native.setrlimit(native.RLIMIT_NOFILE, (128, 128))
        if hasattr(os, "sched_setaffinity"):
            current = sorted(os.sched_getaffinity(0))
            os.sched_setaffinity(0, current[:max(1, min(len(current), int(resource["cpuCores"] + .999)))])
    return apply

def terminate_group(process):
    if os.name == "nt": process.kill()
    else:
        try: os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError: pass
