from __future__ import annotations

import threading
from hashlib import sha256
from pathlib import Path

import pytest

from app import esmini_runner as runner

XODR = b"<OpenDRIVE />"
XOSC = b'<OpenSCENARIO><Entities><ScenarioObject name="actor_65676f" /></Entities><RoadNetwork><LogicFile filepath="road.xodr" /></RoadNetwork><Storyboard><StopTrigger><ConditionGroup><Condition><ByValueCondition><SimulationTimeCondition value="2" rule="greaterThan" /></ByValueCondition></Condition></ConditionGroup></StopTrigger></Storyboard></OpenSCENARIO>'


def test_authoring_release_lock_and_configuration_do_not_rebind_the_formal_tool(monkeypatch, tmp_path):
    formal = tmp_path / 'formal-esmini.exe'; formal.write_bytes(b'formal release fixture')
    authoring = tmp_path / 'authoring-esmini.exe'; authoring.write_bytes(b'authoring release fixture')
    monkeypatch.setenv('ESMINI_BIN', str(formal))
    monkeypatch.setenv('SCENE_EDITOR_AUTHORING_ESMINI_BIN', str(authoring))
    assert runner._executable(None) == authoring.resolve()
    assert runner.LOCK_PATH.name == 'authoring-3.9.0.lock.json'
    assert runner._lock()['version'] == '3.9.0'
    assert __import__('json').loads(runner.LOCK_PATH.with_name('upstream-lock.json').read_bytes())['version'] == '3.13.0'
    monkeypatch.delenv('SCENE_EDITOR_AUTHORING_ESMINI_BIN')
    assert runner._executable(None) == formal.resolve()


def csv_fixture(end=2.0, entity="actor_65676f"):
    header = "Index [-], TimeStamp [s], #1 Entity_Name [-], #1 Current_Speed [m/s], #1 World_Position_X [m], #1 World_Position_Y [m], #1 World_Position_Z [m], #1 World_Heading_Angle [rad],\n"
    rows = [f"{index}, {index / 100:.6f}, {entity}, 2, {index / 50}, 0, 0, 0,\n" for index in range(round(end * 100) + 1)]
    return ("esmini GIT TAG: v3.9.0\n" + header + "".join(rows)).encode()


def test_probe_fails_closed_without_executable_hash(monkeypatch, tmp_path):
    executable = tmp_path / "esmini.exe"
    executable.write_bytes(b"fixture")
    monkeypatch.delenv("ESMINI_BIN_SHA256", raising=False)
    monkeypatch.setattr(runner, "_lock", lambda: {"executableSha256": None})
    with pytest.raises(runner.EsminiUnavailable, match="摘要尚未锁定"):
        runner.probe(executable)


def test_probe_requires_real_version_and_cli(monkeypatch, tmp_path):
    executable = tmp_path / "esmini.exe"
    executable.write_bytes(b"fixture")
    digest = runner._digest(executable)
    monkeypatch.setenv("ESMINI_BIN_SHA256", digest)
    monkeypatch.setattr(runner, "_lock", lambda: {"version": "3.9.0", "build": "6434", "license": "MPL-2.0", "archiveSha256": "a" * 64})
    calls = []

    def call(path, args, timeout):
        calls.append(args)
        return "esmini GIT TAG: v3.9.0\nesmini BUILD VERSION: 6434" if args == ["--version"] else "--osc FILE --headless --fixed_timestep --csv_logger --logfile_path"

    monkeypatch.setattr(runner, "_call", call)
    value = runner.probe(executable)
    assert value["status"] == "ready" and value["version"] == "3.9.0"
    assert calls == [["--version"], ["--help"]]


def test_probe_bad_hash_or_relative_path_never_launches(monkeypatch, tmp_path):
    executable = tmp_path / "esmini.exe"; executable.write_bytes(b"fixture")
    monkeypatch.setenv("ESMINI_BIN_SHA256", "f" * 64)
    monkeypatch.setattr(runner, "_call", lambda *args: pytest.fail("unverified binary must not run"))
    with pytest.raises(runner.EsminiUnavailable, match="摘要"):
        runner.probe(executable)
    with pytest.raises(runner.EsminiUnavailable, match="绝对"):
        runner.probe("relative/esmini.exe")


def test_run_uses_fixed_files_bounded_command_and_returns_hashes(monkeypatch, tmp_path):
    executable = tmp_path / "esmini.exe"
    executable.write_bytes(b"fixture")
    identity = {"status": "ready", "version": "3.9.0", "build": "6434",
                "sha256": "a" * 64, "executable": str(executable)}
    seen = {}

    class Process:
        returncode = 0

        def poll(self):
            return 0

        def kill(self):
            raise AssertionError("successful fixture must not be killed")

        def wait(self, timeout=None):
            return 0

    def popen(args, **kwargs):
        seen["args"] = args; seen["cwd"] = Path(kwargs["cwd"])
        (seen["cwd"] / "trajectory.csv").write_bytes(csv_fixture())
        (seen["cwd"] / "engine.txt").write_bytes(b"protocol fixture only")
        return Process()

    monkeypatch.setattr(runner, "probe", lambda _, **kwargs: identity)
    monkeypatch.setattr(runner.subprocess, "Popen", popen)
    result = runner.run(executable, XOSC, XODR, 2)
    assert result["status"] == "passed" and result["passed"] is True
    assert result["processSucceeded"] is True
    assert result["xoscSha256"] == sha256(XOSC).hexdigest()
    assert result["xodrSha256"] == sha256(XODR).hexdigest()
    assert seen["args"][1:3] == ["--headless", "--osc"]
    assert Path(seen["args"][3]).name == "scene.xosc"
    assert seen["args"][-6:] == ["--fixed_timestep", "0.01", "--csv_logger", "trajectory.csv", "--logfile_path", "engine.txt"]
    assert seen["cwd"].name.startswith("aw-hil-esmini-")
    assert not seen["cwd"].exists()


@pytest.mark.parametrize("duration", [0, -1, float("nan"), 3601])
def test_run_rejects_invalid_duration_before_tool(monkeypatch, duration):
    monkeypatch.setattr(runner, "probe", lambda _: pytest.fail("probe must not run"))
    with pytest.raises(ValueError, match="时长"):
        runner.run("C:/esmini.exe", b"x", b"y", duration)


def test_run_rejects_oversize_inputs_before_tool(monkeypatch):
    monkeypatch.setattr(runner, "probe", lambda _: pytest.fail("probe must not run"))
    with pytest.raises(ValueError, match="超过"):
        runner.run("C:/esmini.exe", b"x" * (runner.MAX_XOSC_BYTES + 1), b"y", 1)


def test_run_cancellation_kills_process(monkeypatch, tmp_path):
    executable = tmp_path / "esmini.exe"; executable.write_bytes(b"fixture")
    stop = threading.Event(); seen = {}

    class Process:
        returncode = -9
        pid = 999999

        def poll(self): return None
        def kill(self): seen["killed"] = True
        def wait(self, timeout=None): return 0

    monkeypatch.setattr(runner, "probe", lambda _, **kwargs: {"status": "ready", "version": "3.9.0", "build": "6434",
                                                    "sha256": "a" * 64, "executable": str(executable)})
    def launch(*args, **kwargs):
        stop.set()
        return Process()
    monkeypatch.setattr(runner.subprocess, "Popen", launch)
    monkeypatch.setattr(runner, "_stop", lambda process: process.kill())
    with pytest.raises(runner.EsminiCancelled):
        runner.run(executable, XOSC, XODR, 2, cancelled=stop)
    assert seen["killed"] is True


@pytest.mark.parametrize("old,new", [(b'road.xodr', b'C:/private/road.xodr'),
                                    (b'value="2"', b'value="1"'),
                                    (b'OpenSCENARIO>', b'OpenSCENARIO><CustomCommandAction type="cmd"/>')])
def test_runner_rejects_external_files_partial_duration_and_custom_commands(monkeypatch, old, new):
    monkeypatch.setattr(runner, "probe", lambda *args, **kwargs: pytest.fail("unsafe XML must not run"))
    with pytest.raises(ValueError):
        runner.run("C:/esmini.exe", XOSC.replace(old, new, 1), XODR, 2)


def test_pre_cancelled_job_does_not_probe_or_launch(monkeypatch):
    stopped = threading.Event(); stopped.set()
    monkeypatch.setattr(runner, "probe", lambda *args, **kwargs: pytest.fail("cancelled job must not launch"))
    with pytest.raises(runner.EsminiCancelled):
        runner.run(None, XOSC, XODR, 2, cancelled=stopped)


def test_timeout_is_total_and_stops_worker_before_directory_cleanup(monkeypatch, tmp_path):
    executable = tmp_path / "esmini.exe"; executable.write_bytes(b"fixture")
    seen = {}
    class Process:
        returncode = -9
        def poll(self): return None
    def popen(*args, **kwargs):
        seen["directory"] = Path(kwargs["cwd"])
        return Process()
    def stop(process):
        assert (seen["directory"] / "scene.xosc").exists()
        seen["stopped"] = True
    monkeypatch.setattr(runner, "probe", lambda *args, **kwargs: {"executable": str(executable)})
    monkeypatch.setattr(runner.subprocess, "Popen", popen)
    monkeypatch.setattr(runner, "_stop", stop)
    monotonic = iter([0., 1.])
    monkeypatch.setattr(runner.time, "monotonic", lambda: next(monotonic))
    with pytest.raises(runner.EsminiTimeout):
        runner.run(executable, XOSC, XODR, 2, timeout_s=.5)
    assert seen["stopped"] and not seen["directory"].exists()


def test_finished_excess_output_is_rejected_without_reading_it_all(monkeypatch, tmp_path):
    executable = tmp_path / "esmini.exe"; executable.write_bytes(b"fixture")
    class Process:
        returncode = 0
        def poll(self): return 0
    def popen(*args, **kwargs):
        kwargs["stdout"].write(b"x" * (runner.MAX_OUTPUT_BYTES + 1))
        return Process()
    monkeypatch.setattr(runner, "probe", lambda *args, **kwargs: {"executable": str(executable)})
    monkeypatch.setattr(runner.subprocess, "Popen", popen)
    with pytest.raises(runner.EsminiError, match="输出超过"):
        runner.run(executable, XOSC, XODR, 2)


def test_csv_parser_reads_actual_spaced_columns_and_complete_clock(tmp_path):
    path = tmp_path / "trajectory.csv"; path.write_bytes(csv_fixture())
    result = runner._csv_evidence(path, ["actor_65676f"], 2)
    assert result["simEndTime"] == 2 and result["rowCount"] == 201
    assert result["entities"]["actor_65676f"]["last"] == {"time": 2., "speedMps": 2., "x": 4., "y": 0., "z": 0., "headingRad": 0.}
    assert result["csvSha256"] == sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize("mode", ["missing-entity", "partial-clock", "nan", "time-gap"])
def test_csv_rejects_incomplete_entities_clocks_and_nonfinite_values(tmp_path, mode):
    raw = csv_fixture(end=1 if mode == "partial-clock" else 2)
    if mode == "nan": raw = raw.replace(b", 2, 0.0,", b", nan, 0.0,", 1)
    if mode == "time-gap": raw = raw.replace(b"0.010000", b"0.015000")
    path = tmp_path / "trajectory.csv"; path.write_bytes(raw)
    with pytest.raises(runner.EsminiError):
        runner._csv_evidence(path, ["actor_65676f", "absent"] if mode == "missing-entity" else ["actor_65676f"], 2)
