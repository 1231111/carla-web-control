"""Real isolated process trees, never tool success or CARLA evidence."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import pytest

from app import tool_process
from app.tool_process import MAX_OUTPUT, run_process


def run(args, cwd, timeout=5, **kwargs):
    return asyncio.run(run_process(args, str(cwd), timeout, **kwargs))


def alive(pid):
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE, no terminate permission
        if not handle:
            return False
        try:
            return kernel.WaitForSingleObject(handle, 0) == 0x00000102  # WAIT_TIMEOUT
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        # A Linux zombie is already dead; this helper never kills a PID.
        stat = Path(f"/proc/{pid}/stat")
        return not stat.exists() or stat.read_text().split(") ", 1)[1][0] != "Z"
    except ProcessLookupError:
        return False


def tree_script(root, *, exit_parent=False, redirect_child=False):
    # Publication is the readiness handshake: a visible final filename must
    # already contain a complete PID before the supervisor can cancel the tree.
    publish = ("def publish_pid(name):\n"
               " temporary=pathlib.Path(name+'.pending')\n"
               " temporary.write_text(str(os.getpid()))\n"
               " temporary.replace(name)\n")
    grand = root / "grand.py"
    grand.write_text("import os,time,pathlib\n" + publish + "publish_pid('grand.pid')\ntime.sleep(60)\n")
    child = root / "child.py"
    child.write_text("import os,subprocess,sys,time,pathlib\n" + publish + "publish_pid('child.pid')\n"
                     "subprocess.Popen([sys.executable,'grand.py'])\ntime.sleep(60)\n")
    parent = root / "parent.py"
    spawn = "subprocess.Popen([sys.executable,'child.py']" + (",stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL" if redirect_child else "") + ")\n"
    parent.write_text("import os,subprocess,sys,time,pathlib\n" + publish + "publish_pid('parent.pid')\n"
                      + spawn + "deadline=time.monotonic()+10\n"
                      "while not pathlib.Path('grand.pid').exists() and time.monotonic()<deadline: time.sleep(.01)\n"
                      "print('tree-ready',flush=True)\n" + ("" if exit_parent else "time.sleep(60)\n"))
    return [sys.executable, str(parent)]


def assert_tree_gone(root):
    paths = [root / f"{name}.pid" for name in ("parent", "child", "grand")]
    assert all(path.is_file() for path in paths), "all three real processes must actually have started"
    assert all(path.read_text().isdigit() for path in paths), "published PIDs must be complete before cancellation"
    assert not [int(path.read_text()) for path in paths if alive(int(path.read_text()))]


def test_normal_output_keeps_both_complete_bounded_streams_and_nonzero_exit(tmp_path):
    script = "import sys; sys.stdout.write('a'*10000); sys.stderr.write('b'*12000); sys.exit(7)"
    result = run([sys.executable, "-c", script], tmp_path)
    assert result["status"] == "ran"
    assert result["exitCode"] == 7
    assert result["stdout"] == "a" * 10000 and result["stderr"] == "b" * 12000
    assert result["cleanupConfirmed"] is True and result["pid"] > 0 and result["durationMs"] > 0
    assert not alive(result["pid"])


def test_arguments_are_passed_without_shell_interpretation(tmp_path):
    literal = "hello & echo injected ; $(whoami) | > literal"
    result = run([sys.executable, "-c", "import sys,json; print(json.dumps(sys.argv[1:]))", literal], tmp_path)
    assert result["status"] == "ran" and result["cleanupConfirmed"] is True
    assert json.loads(result["stdout"]) == [literal]
    assert sorted(path.name for path in tmp_path.iterdir()) == []


def test_explicit_unicode_environment_isolated_from_parent_and_untrusted_preload(tmp_path, monkeypatch):
    monkeypatch.setenv("NODE_OPTIONS", "--require=untrusted-parent-preload")
    original = dict(os.environ)
    supplied = {key: value for key, value in os.environ.items() if key in {"SystemRoot", "PATH", "TEMP", "TMP"}}
    supplied["AW_HIL_TOOL_UNICODE"] = "道路验证-测试"
    result = run([sys.executable, "-c", "import os,json;print(json.dumps([os.environ.get('AW_HIL_TOOL_UNICODE'),os.environ.get('NODE_OPTIONS')]))"],
                 tmp_path, env=supplied)
    assert result["status"] == "ran" and result["exitCode"] == 0 and result["cleanupConfirmed"]
    assert json.loads(result["stdout"]) == ["道路验证-测试", None]
    assert dict(os.environ) == original


@pytest.mark.parametrize("env", [{"": "x"}, {"a=b": "x"}, {"a": "x\0"}, {"a": 1}, []])
def test_invalid_environment_never_starts_native_process(tmp_path, env):
    result = run([sys.executable, "-c", "raise AssertionError('must not run')"], tmp_path, env=env)
    assert result["status"] == "error" and result["pid"] is None and result["cleanupConfirmed"]


@pytest.mark.parametrize("stream", [1, 2])
def test_each_output_stream_limit_is_enforced_before_retaining_excess(tmp_path, stream):
    result = run([sys.executable, "-c", f"import os,time; os.write({stream},b'x'*100000); time.sleep(60)"],
                 tmp_path, max_output=4096)
    assert result["status"] == "output-limit" and result["cleanupConfirmed"] is True
    assert len(result["stdout"].encode()) <= 4096 and len(result["stderr"].encode()) <= 4096
    assert len(result["stdout" if stream == 1 else "stderr"]) == 4096
    assert not alive(result["pid"])


def test_exact_stream_limits_are_allowed_and_not_combined(tmp_path):
    result = run([sys.executable, "-c", "import os; os.write(1,b'a'*4096); os.write(2,b'b'*4096)"],
                 tmp_path, max_output=4096)
    assert result["status"] == "ran" and result["cleanupConfirmed"] is True
    assert len(result["stdout"]) == len(result["stderr"]) == 4096


def test_timeout_kills_real_parent_child_grandchild_and_waits(tmp_path):
    result = run(tree_script(tmp_path), tmp_path, timeout=4)
    assert result["status"] == "timeout" and result["cleanupConfirmed"] is True, result
    assert "tree-ready" in result["stdout"]
    assert_tree_gone(tmp_path)


@pytest.mark.parametrize("redirect_child", [False, True])
def test_parent_exit_never_abandons_child_even_if_it_does_not_hold_pipes(tmp_path, redirect_child):
    result = run(tree_script(tmp_path, exit_parent=True, redirect_child=redirect_child), tmp_path, timeout=10)
    assert result["status"] == "error" and result["cleanupConfirmed"] is True, result
    assert result["exitCode"] == 0 and "后代" in result["detail"]
    assert_tree_gone(tmp_path)


@pytest.mark.skipif(os.name != 'nt', reason='Windows Job and process-object exit ordering')
def test_windows_cleanup_waits_original_descendant_handles_before_closing(tmp_path, monkeypatch):
    original_retain = tool_process._WindowsJob._retain_members
    original_wait = tool_process._kernel.WaitForSingleObject
    original_close = tool_process._kernel.CloseHandle
    retained, observed_exit, closed = set(), set(), set()

    def retain(tree):
        original_retain(tree)
        retained.update(int(handle) for handle in tree._process_handles.values())

    def wait(handle, timeout):
        state = original_wait(handle, timeout)
        if int(handle) in retained and state == 0:
            observed_exit.add(int(handle))
        return state

    def close(handle):
        if int(handle) in retained:
            assert int(handle) in observed_exit, 'cleanup must observe the original process object exit before releasing it'
            closed.add(int(handle))
        return original_close(handle)

    monkeypatch.setattr(tool_process._WindowsJob, '_retain_members', retain)
    monkeypatch.setattr(tool_process._kernel, 'WaitForSingleObject', wait)
    monkeypatch.setattr(tool_process._kernel, 'CloseHandle', close)
    result = run(tree_script(tmp_path, exit_parent=True, redirect_child=True), tmp_path, timeout=10)
    assert result['status'] == 'error' and result['cleanupConfirmed'] is True, result
    assert len(retained) >= 2, 'the real child and grandchild must have independent retained handles'
    assert retained == observed_exit == closed
    assert_tree_gone(tmp_path)


def test_external_cancellation_is_structured_and_loop_keeps_serving(tmp_path):
    cancelled = threading.Event()

    async def scenario():
        task = asyncio.create_task(run_process(tree_script(tmp_path), str(tmp_path), 10, cancelled))
        heartbeats = 0
        deadline = time.monotonic() + 5
        while not (tmp_path / "grand.pid").is_file():
            assert time.monotonic() < deadline
            await asyncio.sleep(.01)
            heartbeats += 1
        cancelled.set()
        return await task, heartbeats

    result, heartbeats = asyncio.run(scenario())
    assert heartbeats >= 3
    assert result["status"] == "cancelled" and result["cleanupConfirmed"] is True, result
    assert_tree_gone(tmp_path)


def test_async_task_cancellation_waits_for_tree_and_returns_cleanup_evidence(tmp_path):
    async def scenario():
        task = asyncio.create_task(run_process(tree_script(tmp_path), str(tmp_path), 10))
        deadline = time.monotonic() + 5
        while not (tmp_path / "grand.pid").is_file():
            assert time.monotonic() < deadline
            await asyncio.sleep(.01)
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()  # repeated cancellation still cannot abandon native ownership
        return await task

    result = asyncio.run(scenario())
    assert result["status"] == "cancelled" and result["cleanupConfirmed"] is True, result
    assert_tree_gone(tmp_path)


def test_pre_cancelled_does_not_start_a_process(tmp_path):
    cancelled = threading.Event(); cancelled.set()
    result = run([sys.executable, "-c", "raise RuntimeError('must not start')"], tmp_path, cancel_event=cancelled)
    assert result["status"] == "cancelled" and result["pid"] is None and result["cleanupConfirmed"] is True


@pytest.mark.parametrize("change", ["command", "empty", "argument", "nul", "cwd", "timeout", "nan", "bool", "limit", "event"])
def test_invalid_command_inputs_are_errors_without_native_execution(tmp_path, change):
    args, cwd, timeout, kwargs = [sys.executable, "-c", "raise RuntimeError()"], str(tmp_path), 5, {}
    if change == "command": args = "python -c pass"
    if change == "empty": args = []
    if change == "argument": args = [sys.executable, 3]
    if change == "nul": args = [sys.executable, "\0"]
    if change == "cwd": cwd = "."
    if change == "timeout": timeout = 0
    if change == "nan": timeout = float("nan")
    if change == "bool": timeout = True
    if change == "limit": kwargs["max_output"] = MAX_OUTPUT + 1
    if change == "event": kwargs["cancel_event"] = asyncio.Event()
    result = run(args, cwd, timeout, **kwargs)
    assert result["status"] == "error" and result["pid"] is None and result["cleanupConfirmed"] is True


def test_missing_executable_returns_error_without_owned_resources(tmp_path):
    result = run([str(tmp_path / "not-installed.exe")], tmp_path)
    assert result["status"] == "error" and result["pid"] is None and result["cleanupConfirmed"] is True


def test_windows_process_cannot_execute_before_job_assignment(tmp_path, monkeypatch):
    if os.name != "nt":
        # POSIX uses setsid in the child before exec; verify that path directly.
        result = run([sys.executable, "-c", "import os; print(os.getsid(0),os.getpid())"], tmp_path)
        assert result["stdout"].split()[0] == result["stdout"].split()[1]
        return
    original_assign, original_resume = tool_process._WindowsJob.assign, tool_process._WindowsJob.resume
    marker = tmp_path / "executed.txt"
    stages = []

    def assign(job, process):
        time.sleep(.1)
        assert not marker.exists()
        original_assign(job, process)
        assert job.active()
        stages.append("assigned")

    def resume(job, process):
        assert stages == ["assigned"] and not marker.exists()
        stages.append("resumed")
        original_resume(job, process)

    monkeypatch.setattr(tool_process._WindowsJob, "assign", assign)
    monkeypatch.setattr(tool_process._WindowsJob, "resume", resume)
    result = run([sys.executable, "-c", "from pathlib import Path; Path('executed.txt').write_text('yes')"], tmp_path)
    assert stages == ["assigned", "resumed"] and marker.read_text() == "yes"
    assert result["status"] == "ran" and result["cleanupConfirmed"] is True


def test_failed_job_assignment_never_resumes_suspended_child(tmp_path, monkeypatch):
    if os.name != "nt":
        result = run([sys.executable, "-c", "import os; print(os.getpgrp(),os.getpid())"], tmp_path)
        assert result["stdout"].split()[0] == result["stdout"].split()[1]
        return
    resumed = []
    marker = tmp_path / "executed.txt"
    def rejected(job, process):
        time.sleep(.1)
        assert not marker.exists()
        raise OSError("injected job admission failure")
    monkeypatch.setattr(tool_process._WindowsJob, "assign", rejected)
    monkeypatch.setattr(tool_process._WindowsJob, "resume", lambda *_: resumed.append(True))
    result = run([sys.executable, "-c", "from pathlib import Path; Path('executed.txt').write_text('bad')"], tmp_path)
    assert result["status"] == "error" and result["cleanupConfirmed"] is True
    assert not resumed and not marker.exists() and not alive(result["pid"])


def test_resource_close_failure_never_reports_cleanup_confirmed(tmp_path, monkeypatch):
    owner = tool_process._WindowsJob if os.name == "nt" else tool_process._PosixGroup
    original = owner.close
    def failed_close(tree):
        original(tree)
        raise OSError("injected resource close failure after native close")
    monkeypatch.setattr(owner, "close", failed_close)
    result = run([sys.executable, "-c", "print('finished')"], tmp_path)
    assert result["status"] == "error" and result["cleanupConfirmed"] is False
    assert "tree-close" in result["detail"] and not alive(result["pid"])


def test_reader_start_failure_reaps_suspended_process_and_closes_unowned_pipe(tmp_path, monkeypatch):
    original = threading.Thread.start
    def start(thread):
        if thread.name.startswith("aw-hil-tool-") and thread.name.endswith("-stderr"):
            raise RuntimeError("injected second reader start failure")
        return original(thread)
    monkeypatch.setattr(threading.Thread, "start", start)
    result = run([sys.executable, "-c", "import time; time.sleep(60)"], tmp_path)
    assert result["status"] == "error" and result["cleanupConfirmed"] is True, result
    assert not alive(result["pid"])


def test_resume_failure_never_claims_execution_or_leaves_a_process(tmp_path, monkeypatch):
    owner = tool_process._WindowsJob if os.name == "nt" else tool_process._PosixGroup
    def fail(*_):
        raise OSError("injected resume failure")
    monkeypatch.setattr(owner, "resume", fail)
    result = run([sys.executable, "-c", "import time; time.sleep(60)"], tmp_path)
    assert result["status"] == "error" and result["cleanupConfirmed"] is True, result
    assert not alive(result["pid"])


def test_windows_expired_launch_deadline_never_resumes_child(tmp_path, monkeypatch):
    if os.name != "nt":
        result = run([sys.executable, "-c", "import time; time.sleep(60)"], tmp_path, timeout=.01)
        assert result["status"] == "timeout" and result["cleanupConfirmed"] is True
        return
    original = tool_process._WindowsJob.assign
    marker = tmp_path / "must-not-execute.txt"
    def slow_assign(job, process):
        original(job, process)
        time.sleep(.1)
    monkeypatch.setattr(tool_process._WindowsJob, "assign", slow_assign)
    result = run([sys.executable, "-c", "from pathlib import Path; Path('must-not-execute.txt').write_text('bad')"],
                 tmp_path, timeout=.05)
    assert result["status"] == "timeout" and result["cleanupConfirmed"] is True
    assert not marker.exists() and not alive(result["pid"])


def test_windows_repeated_processes_release_job_and_parent_handles(tmp_path):
    if os.name != "nt":
        result = run([sys.executable, "-c", "print('separate-session')"], tmp_path)
        assert result["status"] == "ran" and result["cleanupConfirmed"] is True
        return
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.GetProcessHandleCount.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel.GetProcessHandleCount.restype = wintypes.BOOL
    def count():
        value = wintypes.DWORD()
        assert kernel.GetProcessHandleCount(kernel.GetCurrentProcess(), ctypes.byref(value))
        return value.value
    initial = count()
    for _ in range(6):
        result = run([sys.executable, "-c", "print('completed')"], tmp_path)
        assert result["status"] == "ran" and result["cleanupConfirmed"] is True, result
    assert count() <= initial + 2
