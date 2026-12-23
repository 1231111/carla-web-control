"""Blender GUI readiness, distinct from merely creating an OS process."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import threading
import time

from .modeling import ModelingError, _atomic_json, _now
from .tool_process import _PosixGroup

if os.name == 'nt':
    from .tool_process import _WindowsJob

_SUPERVISORS = set()


async def launch_gui(executable, blend, addon, env, session):
    # HTTP cancellation cannot abandon a native owner. The independent bounded
    # supervisor reaches READY (with an exit owner) or confirms failed cleanup.
    task = asyncio.create_task(_launch_gui(executable, blend, addon, env, session))
    _SUPERVISORS.add(task)
    def finished(done):
        _SUPERVISORS.discard(done)
        if not done.cancelled(): done.exception()
    task.add_done_callback(finished)
    return await asyncio.shield(task)


async def _launch_gui(executable, blend, addon, env, session):
    session = Path(session)
    nonce = secrets.token_urlsafe(32)
    ready = session / 'ready.json'
    env = {**env, 'AWHIL_MODELING_READY_FILE': str(ready), 'AWHIL_MODELING_READY_NONCE': nonce}
    log_path = session / 'startup.log'
    group = _WindowsJob() if os.name == 'nt' else _PosixGroup()
    options = group.creation_options
    process = subprocess.Popen([str(executable), '--disable-autoexec', str(blend), '--python', str(addon)],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **options)
    try:
        group.assign(process)
        if os.name == 'nt': group.resume(process)
    except Exception:
        process.kill()
        process.wait(timeout=5)
        group.close()
        raise
    crashed = threading.Event()
    def drain():
        total, previous = 0, b''
        with log_path.open('wb') as log:
            while True:
                chunk = process.stdout.read1(4096)
                if not chunk:
                    break
                combined = previous + chunk
                if b'EXCEPTION_ACCESS_VIOLATION' in combined or b'nvoglv64.dll' in combined:
                    crashed.set()
                previous = combined[-128:]
                if total < 65536:
                    log.write(chunk[:65536-total]); log.flush()
                total += len(chunk)
        process.stdout.close()
    threading.Thread(target=drain, daemon=True, name='aw-modeling-gui-log').start()
    state = {'pid': process.pid, 'draftId': env.get('AWHIL_MODELING_DRAFT'),
             'operationId': env.get('AWHIL_MODELING_OPERATION'),
             'revision': int(env.get('AWHIL_MODELING_REVISION', '0')),
             'status': 'STARTING', 'createdAt': _now()}
    _atomic_json(session / 'session.json', state)

    async def failed(reason, message):
        cleanup = False
        try:
            if group.active(): group.terminate()
            end = time.monotonic() + 5
            while time.monotonic() < end and group.active():
                await asyncio.sleep(.05)
            cleanup = not group.active()
            if cleanup:
                await asyncio.to_thread(process.wait, 2)
                group.close()
        except Exception:
            pass
        state.update(status='FAILED' if cleanup else 'UNKNOWN', reason=reason, cleanupConfirmed=cleanup)
        _atomic_json(session / 'session.json', state)
        raise ModelingError(503, message, cleanup_confirmed=cleanup, outcome_unknown=not cleanup)

    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if crashed.is_set() or process.poll() is not None:
            await failed('gpu_driver_crash' if crashed.is_set() else 'process_exited',
                         'Blender 图形界面启动失败：NVIDIA/OpenGL 驱动崩溃，后台建模不代表 GUI 可用；诊断已保留'
                         if crashed.is_set() else 'Blender 在插件就绪前退出，未确认窗口打开')
        if ready.is_file() and ready.stat().st_size <= 4096:
            try:
                receipt = json.loads(ready.read_text(encoding='utf-8'))
                if (receipt.get('nonceSha256') == hashlib.sha256(nonce.encode()).hexdigest()
                        and receipt.get('pid') == process.pid and receipt.get('windowCount', 0) > 0):
                    state.update(status='READY', readyAt=_now(), blenderVersion=receipt.get('blenderVersion'))
                    _atomic_json(session / 'session.json', state)
                    def release():
                        process.wait()
                        # The Job retains child ownership until the GUI exits.
                        if group.active(): group.terminate()
                        group.close()
                        _atomic_json(session / 'session.json', {**state, 'status': 'EXITED'})
                    threading.Thread(target=release, daemon=True, name='aw-modeling-gui-owner').start()
                    return state
            except (OSError, ValueError):
                pass
        await asyncio.sleep(.1)  # Poll actual process/plugin state; elapsed time alone never means ready.
    await failed('plugin_readiness_timeout', 'Blender 插件未确认窗口就绪，未报告启动成功；请查看启动诊断')
