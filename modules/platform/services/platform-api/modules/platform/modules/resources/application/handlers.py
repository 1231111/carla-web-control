"""Module use cases with an explicitly supplied platform context."""
from __future__ import annotations

def bind__gpu_info(_runtime):
    def _gpu_info() -> dict:
        """Real GPU info via nvidia-smi, or an honest 'unavailable'."""
        try:
            proc = _runtime.subprocess.run(['nvidia-smi', '--query-gpu=name,memory.total,memory.used,utilization.gpu', '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=5)
        except (FileNotFoundError, _runtime.subprocess.TimeoutExpired):
            return {'available': False, 'reason': '本机无 GPU（nvidia-smi 不可用）'}
        if proc.returncode != 0 or not proc.stdout.strip():
            return {'available': False, 'reason': '本机无 GPU（nvidia-smi 无输出）'}
        try:
            name, total, used, util = [p.strip() for p in proc.stdout.strip().split('\n')[0].split(',')]
            return {'available': True, 'name': name, 'memoryTotalMB': float(total), 'memoryUsedMB': float(used), 'utilizationPct': float(util)}
        except (ValueError, IndexError):
            return {'available': False, 'reason': '本机无 GPU（nvidia-smi 输出无法解析）'}
    return _gpu_info


def bind__node_info(_runtime):
    def _node_info() -> dict:
        mem_total = mem_avail = None
        try:
            with open('/proc/meminfo', encoding='utf-8') as fh:
                for line in fh:
                    if line.startswith('MemTotal:'):
                        mem_total = int(line.split()[1]) // 1024
                    elif line.startswith('MemAvailable:'):
                        mem_avail = int(line.split()[1]) // 1024
        except OSError:
            pass
        return {'cpuCount': _runtime.os.cpu_count(), 'memTotalMB': mem_total, 'memAvailableMB': mem_avail}
    return _node_info


