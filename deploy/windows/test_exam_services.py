"""Lifecycle boundaries for independent launcher-managed exam services."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import shutil
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest

from deploy.windows import exam_services as services


@pytest.fixture
def fixture(tmp_path):
    root=tmp_path/"root";state=tmp_path/"state";root.mkdir()
    real_models=Path(r"D:\AI-STAR v1\carla-web-control\modules\algorithm_center\services\algorithm-service\domain\perception\models")
    local_models=root/"modules/algorithm_center/services/algorithm-service/domain/perception/models";local_models.mkdir(parents=True)
    for name in ("yolox_nano.onnx","yolox_s.onnx"):shutil.copyfile(real_models/name,local_models/name)
    rows=[]
    for role,(package,port)in services.ROLES.items():
        project=root/"modules"/role/"services"/package;project.mkdir(parents=True)
        (project/"main.py").write_text("print('entry')\n")
        requirements="fastapi==0.165.0\nuvicorn==0.34.0\n"
        if role=="algorithm":requirements+="pillow==11.0.0\nnumpy==2.2.6\nonnxruntime==1.23.2\n"
        (project/"requirements.txt").write_text(requirements)
        rows.append({"id":role,"kind":"http-service","packageRole":package,"port":port,
            "project":project.relative_to(root).as_posix(),"entry":"main.py"})
    (root/"modules/processes.json").write_text(json.dumps({"schemaVersion":"aw-hil.processes/1","processes":rows}))
    security=tmp_path/"security";security.mkdir()
    def file(name):
        path=security/name;path.write_text("opaque-file-for-test-"+name);return str(path)
    manifest={"caFile":file("ca"),"servers":{},"clients":{},"tokenFiles":{}}
    for role in services.ROLES:manifest["servers"][role]={"certFile":file(role+".cert"),"keyFile":file(role+".key")}
    for role in ("platform","simulation","algorithm","launcher","algorithmProbe"):
        manifest["clients"][role]={"certFile":file(role+".clientcert"),"keyFile":file(role+".clientkey")}
    for role in ("algorithm","shadow","archiveWriter","archiveRead","archiveSensor","cloudAdmin","cloudV1","cloudV2","cloudV3","cloudV4","hil"):
        manifest["tokenFiles"][role]=file(role+".token")
    return root,state,manifest


def prepared(fixture):
    root,state,manifest=fixture
    def dependency(python,state,role,project):
        return {"python":str(services._venv(state,role)),"requirementsSha256":services._requirements(project)[1],
            "versions":services._requirements(project)[0]}
    with patch.object(services.security,"prepare",return_value=manifest),patch.object(services,"_prepare_python",side_effect=dependency):
        return services.prepare(root,Path("python.exe"),state)


def test_registry_resolves_actual_four_module_projects_and_rejects_path_escape(fixture):
    root,_,_=fixture
    rows=services._projects(root)
    assert {row["port"]for row in rows.values()}=={18101,18102,18106,18107}
    path=root/"modules/processes.json";value=json.loads(path.read_bytes());value["processes"][0]["entry"]="../../../../outside.py"
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError):services._projects(root)


def test_consumer_roles_separate_writer_reader_sensor_shadow_and_revision(fixture):
    root,state,manifest=fixture;prepared(fixture)
    with patch.object(services.security,"check",return_value=manifest):
        platform=services.consumer_environment("platform",state)
        gateway=services.consumer_environment("gateway",state)
        algorithm=services.consumer_environment("algorithm",state)
    assert platform["AW_HIL_LOCAL_EXAM_REVISION"]==gateway["AW_HIL_LOCAL_EXAM_REVISION"]
    assert platform["AW_HIL_EXAM_ARCHIVE_READ_TOKEN_FILE"]!=gateway["AW_HIL_EXAM_ARCHIVE_TOKEN_FILE"]
    assert "AW_HIL_EXAM_SHADOW_TOKEN_FILE"not in platform and gateway["AW_HIL_EXAM_SHADOW_TOKEN_FILE"]==manifest["tokenFiles"]["shadow"]
    assert algorithm["AW_HIL_EXAM_SENSOR_TOKEN_FILE"]==manifest["tokenFiles"]["archiveSensor"]
    assert not any("_KEY"==key[-4:]for key in platform)


def test_readonly_missing_receipt_reports_all_four_without_provisioning(tmp_path):
    state=tmp_path/"absent"
    with patch.object(services.security,"prepare",side_effect=AssertionError("must not create")),patch.object(services.subprocess,"run",side_effect=AssertionError("must not install")):
        result=services.check(state)
    assert not result["ready"] and len(result["services"])==4 and not state.exists()


def test_existing_exact_dependencies_do_not_pip_and_stamp_only_once(fixture):
    root,state,_=fixture;project=services._projects(root)["algorithm"]["project"]
    python=services._venv(state,"algorithm");python.parent.mkdir(parents=True);python.write_bytes(b"python")
    checked={"pythonVersion":"3.12.0","versions":services._requirements(project)[0]}
    with patch.object(services,"_probe",return_value=checked),patch.object(services.subprocess,"run",side_effect=AssertionError("no blind pip")):
        first=services._prepare_python(Path("base.exe"),state,"algorithm",project)
        assert first["python"]==str(python) and first["pythonVersion"]=="3.12.0"
        marker=services._state(state)/"dependencies/algorithm.json";stamp=marker.stat().st_mtime_ns
        assert services._prepare_python(Path("base.exe"),state,"algorithm",project)==first
        assert marker.stat().st_mtime_ns==stamp


def test_pinned_requirement_change_requires_repaired_import_versions(fixture):
    root,state,_=fixture;project=next(iter(services._projects(root).values()))["project"]
    python=services._venv(state,"algorithm");python.parent.mkdir(parents=True);python.write_bytes(b"python")
    with patch.object(services,"_probe",side_effect=[None,{"pythonVersion":"3.12","versions":services._requirements(project)[0]}]),patch.object(services.subprocess,"run",return_value=NS(returncode=0))as run:
        services._prepare_python(Path("base.exe"),state,"algorithm",project)
    assert len(run.call_args_list)==1 and "pip"in run.call_args.args[0] and "-r"in run.call_args.args[0]


def test_actual_interpreter_probe_returns_version_separately_from_executable_path():
    result=services._probe(sys.executable,{})
    assert result["pythonVersion"]==sys.version.split()[0] and "python"not in result


def test_source_or_security_change_changes_revision_but_business_data_does_not(fixture):
    root,state,manifest=fixture;before=prepared(fixture)
    project=Path(before["services"]["algorithm"]["project"])
    (project/"data").mkdir();(project/"data/history.json").write_text("existing-business")
    assert prepared(fixture)["services"]["algorithm"]["revision"]==before["services"]["algorithm"]["revision"]
    (project/"main.py").write_text("print('changed entry')")
    assert prepared(fixture)["services"]["algorithm"]["revision"]!=before["services"]["algorithm"]["revision"]


def test_unknown_listener_is_not_reused_or_stopped_even_when_health_would_be_ready(fixture):
    root,state,manifest=fixture;value=prepared(fixture)
    with patch.object(services,"prepare",return_value=value),patch.object(services.security,"check",return_value=manifest),patch.object(services.runtime,"port_owners",return_value={123}),patch.object(services.runtime,"spawn_service",side_effect=AssertionError("must not spawn")):
        with pytest.raises(RuntimeError,match="unrecorded"):services.start(root,Path("python.exe"),state,state/"logs")


def test_ready_process_reuse_requires_recorded_revision_owner_and_instance(fixture):
    root,state,manifest=fixture;value=prepared(fixture)
    for role,row in value["services"].items():services._write(services._state(state)/"processes"/(role+".json"),{"revision":row["revision"],"instanceId":"own"})
    with patch.object(services,"prepare",return_value=value),patch.object(services.security,"check",return_value=manifest),patch.object(services.runtime,"port_owners",return_value={123}),patch.object(services,"_owned",return_value=True),patch.object(services,"_ready",return_value={"instanceId":"own"}),patch.object(services.runtime,"spawn_service",side_effect=AssertionError("already running")):
        result=services.start(root,Path("python.exe"),state,state/"logs")
    assert result["ready"] and all(row["reused"]for row in result["services"])
    path=services._state(state)/"processes/algorithm.json";services._write(path,{"revision":"stale","instanceId":"own"})
    with patch.object(services,"prepare",return_value=value),patch.object(services.security,"check",return_value=manifest),patch.object(services.runtime,"port_owners",return_value={123}):
        with pytest.raises(RuntimeError,match="configuration"):services.start(root,Path("python.exe"),state,state/"logs")


def test_service_environment_is_loopback_module_local_and_cloud_has_no_injector(fixture):
    root,_,manifest=fixture
    for role,row in services._projects(root).items():
        env=services._service_env(row,manifest)
        assert env["AW_HIL_BIND_HOST"]=="127.0.0.1" and "AW_CLOUD_TEST_KEY"not in env
        for key,value in env.items():
            if key.endswith("_DIR"):assert Path(value).is_relative_to(Path(row["project"])/"data")


def test_cold_start_spawns_real_entries_with_scoped_environment_and_records_listener_identity(fixture):
    root,state,manifest=fixture;value=prepared(fixture);known={}
    def spawn(name,argv,cwd,env,logs):
        role=name.removeprefix("exam-");row=value["services"][role];known[row["port"]]={100+row["port"]}
        expected=[row["python"],"-m","aw_cloud_control.cluster_api"] if role=="cloud" else [row["python"],"-u",row["entry"]]
        assert argv==expected and cwd==Path(row["project"])
        assert env["AW_HIL_BIND_HOST"]=="127.0.0.1" and "AW_CLOUD_TEST_KEY"not in env
        assert "UNRELATED_SENTINEL"in env and "AW_HIL_UNRELATED_SECRET"not in env
        return NS(poll=lambda:None)
    with patch.object(services,"prepare",return_value=value),patch.object(services.security,"check",return_value=manifest),patch.object(services.runtime,"port_owners",side_effect=lambda port:known.get(port,set())),patch.object(services.runtime,"spawn_service",side_effect=spawn)as spawned,patch.object(services.runtime,"gateway_process",side_effect=lambda pid,*args:NS(pid=pid,created=333)),patch.object(services,"_ready",return_value={"instanceId":"own"}),patch.dict(services.os.environ,{"AW_HIL_UNRELATED_SECRET":"do-not-copy","AW_CLOUD_TEST_KEY":"bad-isolated-credential","UNRELATED_SENTINEL":"ok"}):
        result=services.start(root,Path("python.exe"),state,state/"logs")
    assert len(spawned.call_args_list)==4 and all(not row["reused"]for row in result["services"])
    for role,row in value["services"].items():
        record=services._json(services._state(state)/"processes"/(role+".json"))
        assert record["revision"]==row["revision"] and record["owners"][0]["created"]==333


def test_readonly_live_check_detects_source_drift_and_preserves_all_receipt_bytes(fixture):
    root,state,manifest=fixture;value=prepared(fixture)
    for role,row in value["services"].items():services._write(services._state(state)/"processes"/(role+".json"),{"revision":row["revision"],"instanceId":"own"})
    paths=list(state.rglob("*.json"));before={str(path):path.read_bytes()for path in paths}
    with patch.object(services.security,"check",return_value=manifest),patch.object(services,"_probe",return_value={"versions":{}}),patch.object(services,"_owned",return_value=True),patch.object(services,"_ready",return_value={"instanceId":"own"}):
        assert services.check(state)["ready"]
        project=Path(value["services"]["algorithm"]["project"]);(project/"main.py").write_text("print('new source')")
        result=services.check(state)
    assert not result["ready"] and not next(row for row in result["services"]if row["role"]=="algorithm")["ready"]
    assert {str(path):path.read_bytes()for path in paths}==before


def test_algorithm_environment_binds_shared_local_artifact_provenance_and_cloud_uses_real_cli_entry(fixture):
    root,_,_=fixture;camera=root/"modules/algorithm_center/services/algorithm-service/domain/perception/models"
    algorithm=services._local_checkout_environment("algorithm",root)
    cloud=services._local_checkout_environment("cloud",root)
    assert algorithm["environment"]=={"AISTAR_CAMERA_MODEL":"yolox_s","AISTAR_CAMERA_INTRA_THREADS":"4"}
    assert cloud["argv"]==["-m","aw_cloud_control.cluster_api"] and cloud["environment"]=={"AW_CLOUD_PORT":"18102"}
    (camera/"yolox_s.onnx").write_bytes(b"tampered")
    with pytest.raises(RuntimeError,match="artifact"):services._local_checkout_environment("algorithm",root)


@pytest.mark.parametrize("role",["archive","cloud"])
def test_route_specific_404_is_required_so_generic_old_listener_cannot_pass(fixture,role):
    root,_,manifest=fixture;row=services._projects(root)[role]
    info={"service":row["service"],"ready":True,"productionAccepted":False,"contractVersions":[services.VERSION],"instanceId":"eb95067c-a3dd-4a04-bbb9-27cfdbe80c96"}
    with patch.object(services,"_request",side_effect=[(200,info),(404,{"detail":"Not Found"})]):
        with pytest.raises(RuntimeError,match="route unavailable"):services._ready(row,manifest)


def test_prepare_role_prepares_only_one_dependency_and_rejects_partial_consumers(fixture):
    root,state,manifest=fixture
    def dependency(python,directory,role,project):
        return {"python":str(services._venv(directory,role)),
            "requirementsSha256":services._requirements(project)[1],"versions":services._requirements(project)[0]}
    with patch.object(services.security,"prepare",return_value=manifest) as security_prepare,patch.object(services.security,"check",return_value=manifest),\
            patch.object(services,"_prepare_python",side_effect=dependency) as prepare_python,\
            patch.object(services.runtime,"spawn_service",side_effect=AssertionError("single-step preparation must not spawn services")):
        first=services.prepare_role(root,Path("python.exe"),state,"algorithm")
        assert first["role"]=="algorithm" and [call.args[2] for call in prepare_python.call_args_list]==["algorithm"]
        value=services._json(services._state(state)/"prepared.json")
        assert set(value["services"])=={"algorithm"}
        with pytest.raises(RuntimeError,match="incomplete"):
            services.consumer_environment("platform",state)
        for role in ("archive","cloud","hil"):
            services.prepare_role(root,Path("python.exe"),state,role)
        value=services._prepared(state)
        assert value["services"]["algorithm"]==first
        assert [call.args[2] for call in prepare_python.call_args_list]==list(services.ROLES)
        assert len(services.consumer_environment("platform",state)["AW_HIL_LOCAL_EXAM_REVISION"])==64
        assert all(call.args==(state,) and call.kwargs=={"readonly":True} for call in security_prepare.call_args_list)


def test_prepare_role_missing_security_does_not_generate_credentials_or_prepare_dependencies(fixture):
    root,state,_=fixture
    with patch.object(services.security,"check",side_effect=services.security.SecurityError("security missing")) as check,\
            patch.object(services.security,"_generate",side_effect=AssertionError("BAT must not provision credentials")) as generate,\
            patch.object(services,"_prepare_python",side_effect=AssertionError("security must be checked first")) as dependency:
        with pytest.raises(services.security.SecurityError,match="security missing"):
            services.prepare_role(root,Path("python.exe"),state,"algorithm")
    check.assert_called_once_with(state)
    generate.assert_not_called()
    dependency.assert_not_called()
    assert not state.exists()


def test_prepare_role_rejects_unknown_role_or_other_root_without_changing_receipts(fixture):
    root,state,manifest=fixture;prepared(fixture)
    path=services._state(state)/"prepared.json";before=path.read_bytes()
    with patch.object(services.security,"prepare",side_effect=AssertionError("do not provision on invalid request")):
        with pytest.raises(ValueError,match="Unknown"):
            services.prepare_role(root,Path("python.exe"),state,"../algorithm")
        with pytest.raises(RuntimeError,match="another repository"):
            services.prepare_role(root/"other",Path("python.exe"),state,"algorithm")
    assert path.read_bytes()==before


@pytest.mark.parametrize("role",list(services.ROLES))
def test_launch_descriptor_exports_paths_hashes_and_constants_without_reading_cloud_tokens(fixture,role):
    root,state,manifest=fixture;value=prepared(fixture)
    manifest_path=Path(manifest["caFile"]).parent/"manifest.json";manifest_path.write_text('{"test":"public-manifest"}')
    original_read_text=Path.read_text
    def read_text(path,*args,**kwargs):
        assert path.suffix!=".token","launch descriptor must not read token values"
        return original_read_text(path,*args,**kwargs)
    with patch.object(services.security,"check",return_value=manifest),patch.object(Path,"read_text",read_text),\
            patch.object(services.runtime,"spawn_service",side_effect=AssertionError("descriptor must not spawn")):
        descriptor=services.launch_descriptor(role,state)
    assert descriptor["role"]==role and not descriptor["productionAccepted"]
    assert descriptor["python"]==value["services"][role]["python"]
    assert descriptor["securityManifestSha256"]==services.hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    assert len(descriptor["environment"]["AW_HIL_LOCAL_EXAM_REVISION"])==64
    payload=json.dumps(descriptor)
    for token in manifest["tokenFiles"].values():
        assert Path(token).read_text() not in payload
    if role=="cloud":
        assert descriptor["argv"]==["-m","aw_cloud_control.cluster_api"]
        assert set(descriptor["secretEnvironmentFiles"])=={"AW_CLOUD_ADMIN_KEY",*("AW_CLOUD_V"+str(n)+"_KEY" for n in range(1,5))}
        assert not any(key.endswith("_KEY") for key in descriptor["environment"])
    else:
        assert descriptor["argv"]==["-u",value["services"][role]["entry"]]
        assert descriptor["secretEnvironmentFiles"]=={}


@pytest.mark.parametrize("role",list(services.ROLES))
def test_record_started_confirms_one_external_service_without_spawning_or_waiting(fixture,role):
    root,state,manifest=fixture;value=prepared(fixture)
    instance="eb95067c-a3dd-4a04-bbb9-27cfdbe80c96"
    with patch.object(services.security,"check",return_value=manifest),patch.object(services,"_probe",return_value={"versions":{}}),\
            patch.object(services.runtime,"port_owners",return_value={123}),\
            patch.object(services.runtime,"gateway_process",return_value=NS(pid=123,created=456)),\
            patch.object(services,"_ready",return_value={"instanceId":instance}) as ready,\
            patch.object(services.runtime,"spawn_service",side_effect=AssertionError("BAT owns service start")),\
            patch.object(services.time,"sleep",side_effect=AssertionError("BAT owns retries")):
        result=services.record_started(role,state)
    assert result=={"role":role,"ready":True,"port":services.ROLES[role][1],"instanceId":instance,
        "revision":value["services"][role]["revision"],"productionAccepted":False}
    assert ready.call_count==1 and ready.call_args.args[0]["role"]==role
    path=services._state(state)/"processes"/(role+".json")
    assert services._json(path)=={"revision":value["services"][role]["revision"],"instanceId":instance,
        "owners":[{"pid":123,"created":456}]}
    assert len(list(path.parent.glob("*.json")))==1


@pytest.mark.parametrize("failure",["no-listener","unknown-owner","health","rebound","pid-reused","dependencies","source"])
def test_record_started_failure_preserves_existing_process_receipt(fixture,failure):
    root,state,manifest=fixture;value=prepared(fixture);role="archive"
    path=services._state(state)/"processes/archive.json";services._write(path,{"previous":"preserve exact bytes"});before=path.read_bytes()
    if failure=="source":Path(value["services"][role]["entry"]).write_text("print('changed')")
    ports=[set()] if failure=="no-listener" else [{123},{999}] if failure=="rebound" else [{123},{123}]
    identity=None if failure=="unknown-owner" else NS(pid=123,created=456)
    identities=[identity,NS(pid=123,created=999)] if failure=="pid-reused" else [identity,identity]
    with patch.object(services.security,"check",return_value=manifest),\
            patch.object(services,"_probe",return_value=None if failure=="dependencies" else {"versions":{}}),\
            patch.object(services.runtime,"port_owners",side_effect=ports),\
            patch.object(services.runtime,"gateway_process",side_effect=identities),\
            patch.object(services,"_ready",side_effect=RuntimeError("injected health mismatch") if failure=="health" else None,
                         return_value={"instanceId":"eb95067c-a3dd-4a04-bbb9-27cfdbe80c96"}),\
            patch.object(services.runtime,"spawn_service",side_effect=AssertionError("must not spawn")),\
            patch.object(services.time,"sleep",side_effect=AssertionError("must not retry")):
        with pytest.raises(RuntimeError):services.record_started(role,state)
    assert path.read_bytes()==before and not list(path.parent.glob("*.pending"))


def test_write_launch_descriptor_atomically_exports_only_public_values(fixture):
    root,state,manifest=fixture;prepared(fixture)
    (Path(manifest["caFile"]).parent/"manifest.json").write_text('{"test":"public-manifest"}')
    with patch.object(services.security,"check",return_value=manifest),\
            patch.object(services.runtime,"spawn_service",side_effect=AssertionError("no service start")):
        path=services.write_launch_descriptor("cloud",state)
        first=path.read_bytes()
        assert services.write_launch_descriptor("cloud",state)==path and path.read_bytes()==first
    assert path==services._state(state)/"batch-launch/cloud.json"
    assert not list(path.parent.glob("*.pending"))
    value=json.loads(first)
    assert value["secretEnvironmentFiles"]["AW_CLOUD_ADMIN_KEY"]==manifest["tokenFiles"]["cloudAdmin"]
    assert all(Path(token).read_text() not in first.decode("utf8") for token in manifest["tokenFiles"].values())


@pytest.fixture
def restart_fixture(tmp_path):
    state=tmp_path/"restart-state";state.mkdir()
    (state/"execution-key.txt").write_text("k"*64,encoding="ascii")
    execution={"enabled":True,"inFlight":False,"lease":None,
        "mutationGate":{"owned":False,"legacyInFlight":0,"executionInFlight":0,"safetyLatched":False}}
    status={"autopilot_enabled":False,"ai_loop":{"enabled":False},"safety":{"emergency_stop":False},
        "operation_queue":{"pending_count":0,"waiting":[],"current":None},"operation":None,"platform":{"tasks":[]}}
    manual={"active":False}
    return state,execution,status,manual


def test_restart_probe_is_single_readonly_idle_check_without_provisioning_or_spawning(restart_fixture):
    state,execution,status,manual=restart_fixture
    with patch.object(services,"_gateway_request",side_effect=[execution,status,manual]) as request,\
            patch.object(services.runtime,"execution_key",side_effect=AssertionError("must not provision")),\
            patch.object(services.runtime,"spawn_service",side_effect=AssertionError("must not spawn")),\
            patch.object(services.time,"sleep",side_effect=AssertionError("must not retry")):
        result=services.restart_probe(state)
    assert result["status"]=="idle" and not result["cleanupClaimed"] and not result["productionAccepted"]
    assert [call.args[1] for call in request.call_args_list]==["/api/engine/execution/status","/api/status","/api/manual-driving/traffic-review"]


@pytest.mark.parametrize("active",["owner","manual","autopilot","ai","safety","queue","operation","task"])
def test_restart_probe_never_labels_active_control_idle(restart_fixture,active):
    state,execution,status,manual=restart_fixture
    if active=="owner":execution["mutationGate"].update(owned=True,ownerId="test-run")
    elif active=="manual":manual["active"]=True
    elif active=="autopilot":status["autopilot_enabled"]=True
    elif active=="ai":status["ai_loop"]["enabled"]=True
    elif active=="safety":status["safety"]["emergency_stop"]=True
    elif active=="queue":status["operation_queue"]["pending_count"]=1
    elif active=="operation":status["operation"]={"status":"running"}
    else:status["platform"]["tasks"]=[{"status":"running"}]
    with patch.object(services,"_gateway_request",side_effect=[execution,status,manual]):result=services.restart_probe(state)
    assert result["status"]=="active" and not result["cleanupClaimed"]
    assert result["runId"]==("test-run" if active=="owner" else None)


def test_restart_missing_key_and_malformed_gateway_fail_without_secret_output_or_key_creation(restart_fixture):
    state,execution,status,manual=restart_fixture
    (state/"execution-key.txt").unlink()
    with patch.object(services,"_gateway_request",side_effect=AssertionError("no call without a key")),\
            patch.object(services.runtime,"execution_key",side_effect=AssertionError("do not provision")):
        for action,args in ((services.restart_probe,()),(services.restart_stop,("test-run",)),
                (services.restart_release,("test-run",)),(services.restart_reserve,())):
            result=action(state,*args)
            assert result["status"]=="forced-unconfirmed"
    assert not (state/"execution-key.txt").exists()
    (state/"execution-key.txt").write_text("k"*64)
    with patch.object(services,"_gateway_request",return_value={"mutationGate":[]}):result=services.restart_probe(state)
    assert result["status"]=="forced-unconfirmed"
    assert "k"*64 not in json.dumps(result)


def test_execution_key_is_existing_file_only_bounded_and_matches_explicit_environment(tmp_path):
    state = tmp_path / "runtime"
    state.mkdir()
    key = "k" * 64
    path = state / "execution-key.txt"
    path.write_bytes((key + "\r\n").encode("ascii"))
    with patch.dict(os.environ, {}, clear=False):
        os.environ.pop("AW_HIL_CARLA_EXECUTION_KEY", None)
        assert services._execution_key(state) == key
    with patch.dict(os.environ, {"AW_HIL_CARLA_EXECUTION_KEY": key}, clear=False):
        assert services._execution_key(state) == key
    with patch.dict(os.environ, {"AW_HIL_CARLA_EXECUTION_KEY": "x" * 64}, clear=False):
        with pytest.raises(ValueError, match="differ"):
            services._execution_key(state)
    path.write_bytes(b"k" * 4099)
    with pytest.raises(ValueError, match="length"):
        services._execution_key(state)
    path.unlink()
    with pytest.raises(FileNotFoundError):
        services._execution_key(state)
    assert not path.exists()


@pytest.mark.parametrize("raw", [b" " + b"k" * 64, b"k" * 64 + b" ", b"k" * 31,
                                  b"k" * 4097, b"k" * 64 + b"\xff", b"k" * 64 + b"\nextra"])
def test_existing_key_rejects_malformed_bytes_without_changing_file(tmp_path, raw):
    path = tmp_path / "execution-key.txt"
    path.write_bytes(raw)
    with patch.dict(os.environ, {}, clear=False):
        os.environ.pop("AW_HIL_CARLA_EXECUTION_KEY", None)
        with pytest.raises(ValueError):
            services._execution_key(tmp_path)
    assert path.read_bytes() == raw


def test_restart_stop_sends_exact_run_once_and_does_not_claim_cleanup(restart_fixture):
    state,_,_,_=restart_fixture
    with patch.object(services,"_gateway_request",return_value={"runId":"run/with-path","status":"stopping"}) as request:
        result=services.restart_stop(state,"run/with-path")
    assert result["status"]=="stop-requested" and not result["cleanupClaimed"]
    assert request.call_count==1 and request.call_args.args[:2]==("POST","/api/engine/exam/runs/run%2Fwith-path/stop")
    with patch.object(services,"_gateway_request",return_value={"runId":"other","status":"stopped"}):
        assert services.restart_stop(state,"test-run")["status"]=="forced-unconfirmed"


def test_restart_release_requires_native_and_independently_durable_same_run_receipt(restart_fixture):
    state,execution,status,manual=restart_fixture
    receipt={"runId":"test-run","released":True,"requiresReconciliation":False,"sealSha256":"a"*64}
    retained={"runId":"test-run","status":"stopped","cleanup":{"confirmed":True},
        "worldRestoration":{"confirmed":True},"executionReceipt":receipt}
    with patch.object(services,"_gateway_request",side_effect=[retained,execution,status,manual]) as request,\
            patch.object(services,"_archive_durable_release",return_value=True) as durable:
        result=services.restart_release(state,"test-run")
    assert result["status"]=="exam-released" and result["released"] and result["cleanupClaimed"]
    assert not result["requiresReconciliation"] and not result["productionAccepted"]
    assert request.call_count==4
    durable.assert_called_once_with(state,"test-run",receipt)
    with patch.object(services,"_gateway_request",side_effect=[retained,execution,status,manual]),\
            patch.object(services,"_archive_durable_release",return_value=False):
        result=services.restart_release(state,"test-run")
    assert result["status"]=="forced-unconfirmed" and not result["released"] and not result["cleanupClaimed"]


@pytest.mark.parametrize("fault",["running","cleanup","restoration","seal","receipt-run","reconciliation","not-quiet"])
def test_restart_release_pending_or_bad_evidence_never_claims_cleanup(restart_fixture,fault):
    state,execution,status,manual=restart_fixture
    receipt={"runId":"test-run","released":True,"requiresReconciliation":False,"sealSha256":"a"*64}
    retained={"runId":"test-run","status":"stopped","cleanup":{"confirmed":True},
        "worldRestoration":{"confirmed":True},"executionReceipt":receipt}
    if fault=="running":retained={"runId":"test-run","status":"running"}
    elif fault=="cleanup":retained["cleanup"]["confirmed"]=False
    elif fault=="restoration":retained["worldRestoration"]["confirmed"]=False
    elif fault=="seal":receipt["sealSha256"]="invalid"
    elif fault=="receipt-run":receipt["runId"]="other"
    elif fault=="reconciliation":receipt["requiresReconciliation"]=True
    else:manual["active"]=True
    with patch.object(services,"_gateway_request",side_effect=[retained,execution,status,manual]),\
            patch.object(services,"_archive_durable_release",side_effect=AssertionError("invalid receipt not promoted")),\
            patch.object(services.time,"sleep",side_effect=AssertionError("BAT owns polling")):
        result=services.restart_release(state,"test-run")
    assert not result["released"] and not result["cleanupClaimed"]
    assert result["status"]==("pending" if fault in {"running","cleanup","restoration"} else "forced-unconfirmed")


def test_restart_reserve_is_one_uuid_bound_request_and_rejects_wrong_owner(restart_fixture):
    state,_,_,_=restart_fixture
    def reserve(method,path,key,payload):return {"ownerId":"version-switch/"+payload["requestId"]}
    with patch.object(services,"_gateway_request",side_effect=reserve) as request:
        result=services.restart_reserve(state)
    assert result["status"]=="reserved" and result["ownerId"].startswith("version-switch/")
    assert request.call_count==1 and request.call_args.args[:2]==("POST","/api/engine/execution/reserve-version-switch")
    with patch.object(services,"_gateway_request",return_value={"ownerId":"wrong"}):
        assert services.restart_reserve(state)["status"]=="forced-unconfirmed"
