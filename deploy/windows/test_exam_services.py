"""Lifecycle boundaries for independent launcher-managed exam services."""
from copy import deepcopy
import json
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
