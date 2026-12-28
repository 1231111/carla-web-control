"""Durable admission fixtures; no native engine, services or history access."""
from copy import deepcopy
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import multiprocessing
from pathlib import Path
import sys
import uuid

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0,str(Path(__file__).resolve().parent))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from test_exam_archive import plan, frame
from cold_archive.exam_archive import (ExamArchive, canonical, digest, publish,
    MAX_DOCUMENT_BYTES, EXECUTION_CLAIM_VERSION)
from cold_archive.api import create_app
from cluster_runtime.testing import version_headers
from cluster_runtime.transport import ServiceUnavailable


EXECUTION = "00000000-0000-4000-8000-000000000001"
OTHER_EXECUTION = "00000000-0000-4000-8000-000000000002"
WRITE = "fixture-archive-writer-token"
READ = "fixture-archive-reader-token"
SENSOR = "fixture-archive-sensor-token"


def request(run="run", world="10", execution=EXECUTION):
    frozen=plan();frozen["runId"]=run
    return {"contractVersion":EXECUTION_CLAIM_VERSION,"executionId":execution,"worldId":world,
        "frozenSha256":digest(frozen),"frozen":frozen}


def finish_request(execution=EXECUTION, confirmed=True, reason="native-cleanup-and-seal-confirmed"):
    return {"executionId":execution,"cleanupConfirmed":confirmed,"reason":reason}


def restoration(confirmed=True):
    values={"synchronous_mode":False,"fixed_delta_seconds":None,"no_rendering_mode":True,
        "substepping":True,"max_substep_delta_time":.01,"max_substeps":10}
    return {"worldId":"10","settings":{key:{"requested":value,"observed":value,"matched":True}
        for key,value in values.items()},"remainingParticipantIds":[],"confirmed":confirmed}


def complete(archive, *, cleanup=True, execution=EXECUTION):
    frozen=request()["frozen"]
    archive.append_frame("run",frame(frozen))
    result={"runId":"run","executionId":execution,"status":"completed","frames":1,"reason":None,
        "cleanup":{"confirmed":cleanup,"errors":[] if cleanup else ["unconfirmed"]},
        "worldRestoration":restoration(cleanup)}
    return archive.seal("run",result)


def snapshot(root):
    return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")if p.is_file()}


def test_atomic_claim_is_one_shot_and_repeated_same_id_never_regrants(tmp_path):
    archive=ExamArchive(tmp_path);req=request();first=archive.claim_execution("run",req)
    assert first["accepted"] is True and first["execution"]["status"]=="recovery-required"
    assert first["execution"]["requiresReconciliation"] is True
    stored=snapshot(tmp_path)
    for candidate in (req,{**req,"executionId":OTHER_EXECUTION}):
        retry=ExamArchive(tmp_path).claim_execution("run",candidate)
        assert retry["accepted"] is False and retry["reason"]=="run-already-admitted"
        assert retry["execution"]["executionId"]==EXECUTION
    assert snapshot(tmp_path)==stored
    assert json.loads((tmp_path/"run/frozen.json").read_bytes())==req["frozen"]


def test_unreleased_world_reservation_survives_new_archive_instance(tmp_path):
    archive=ExamArchive(tmp_path);archive.claim_execution("run",request())
    blocked=ExamArchive(tmp_path).claim_execution("other",request("other",execution=OTHER_EXECUTION))
    assert blocked["accepted"] is False and blocked["execution"] is None
    assert blocked["reason"]=="world-execution-reserved"
    assert blocked["blockingExecution"]["runId"]=="run"
    assert not(tmp_path/"other").exists()
    view=ExamArchive(tmp_path).world_execution_status("10")
    assert view["blocked"]is True and view["execution"]["status"]=="recovery-required"
    assert ExamArchive(tmp_path).world_execution_status("11")["blocked"]is False


@pytest.mark.parametrize("with_frame",[False,True])
def test_legacy_unsealed_frozen_is_unknown_even_when_no_frame_was_written(tmp_path,with_frame):
    archive=ExamArchive(tmp_path);archive.freeze("run",plan())
    if with_frame:archive.append_frame("run",frame(plan()))
    before=snapshot(tmp_path);status=archive.execution_status("run")
    assert status["status"]=="recovery-required" and status["requiresReconciliation"]is True
    assert status["executionId"]is None and status["frames"]==int(with_frame)
    assert snapshot(tmp_path)==before
    claim=archive.claim_execution("run",request())
    assert claim["accepted"]is False and claim["reason"]=="legacy-execution-outcome-unknown"
    assert not(tmp_path/".execution/claims/run.json").exists()


@pytest.mark.parametrize("known_world",[None,"frame","frozen"])
def test_legacy_unknown_world_conservatively_blocks_new_admission(tmp_path,known_world):
    archive=ExamArchive(tmp_path);frozen=plan()
    if known_world=="frozen":frozen["scenario"]["authoringPlan"]={"nativeSource":{"worldId":"10"}}
    archive.freeze("run",frozen)
    if known_world=="frame":archive.append_frame("run",frame(frozen))
    before=snapshot(tmp_path)
    blocked=archive.world_execution_status("10")
    assert blocked["blocked"]is True and blocked["execution"]["executionId"]is None
    assert blocked["execution"]["status"]=="recovery-required"
    assert archive.world_execution_status("11")["blocked"]is (known_world is None)
    assert snapshot(tmp_path)==before
    denied=archive.claim_execution("other",request("other"))
    assert denied["accepted"]is False and denied["blockingExecution"]["runId"]=="run"
    assert not(tmp_path/"other/frozen.json").exists()


def test_claim_world_cannot_disagree_with_frozen_native_source(tmp_path):
    archive=ExamArchive(tmp_path);req=request()
    req["frozen"]["scenario"]["authoringPlan"]={"nativeSource":{"worldId":"11"}}
    req["frozenSha256"]=digest(req["frozen"])
    with pytest.raises(ValueError,match="world"):archive.claim_execution("run",req)
    assert not(tmp_path/"run").exists()


def test_missing_execution_read_is_404_without_writing_metadata(tmp_path):
    archive=ExamArchive(tmp_path)
    with pytest.raises(FileNotFoundError):archive.execution_status("missing")
    assert list(tmp_path.iterdir())==[]
    assert archive.world_execution_status("10")["execution"]is None
    assert list(tmp_path.iterdir())==[]


def test_legacy_sealed_status_and_old_evidence_remain_readable_and_immutable(tmp_path):
    archive=ExamArchive(tmp_path);archive.freeze("run",plan());archive.append_frame("run",frame(plan()))
    seal=archive.seal("run",{"runId":"run","status":"stopped","reason":"operator-stop"})
    before=snapshot(tmp_path);status=archive.execution_status("run")
    assert status["status"]=="stopped" and status["result"]==seal["result"]
    assert status["sealSha256"]==digest(seal) and status["requiresReconciliation"]is False
    assert status["executionId"]is None and status["released"]is False and status["worldId"]=="10"
    assert status["frames"]==1 and status["lastFrameId"]==1
    assert archive.claim_execution("run",request())["reason"]=="run-already-sealed"
    assert snapshot(tmp_path)==before


def test_finish_requires_exact_admission_and_confirmed_sealed_cleanup(tmp_path):
    archive=ExamArchive(tmp_path);archive.claim_execution("run",request())
    missing_seal=archive.finish_execution("run",finish_request())
    assert missing_seal["released"]is False and missing_seal["reason"]=="terminal-seal-unconfirmed"
    assert archive.world_execution_status("10")["blocked"]is True
    with pytest.raises(ValueError,match="admitted"):archive.finish_execution("run",finish_request(OTHER_EXECUTION))
    complete(archive)
    refused=archive.finish_execution("run",finish_request(confirmed=False))
    assert refused["released"]is False and refused["reason"]=="cleanup-unconfirmed"
    assert archive.world_execution_status("10")["blocked"]is True
    seal_status=archive.execution_status("run")
    assert seal_status["status"]=="completed" and seal_status["requiresReconciliation"]is True
    released=archive.finish_execution("run",finish_request())
    assert released["released"]is True and released["execution"]["requiresReconciliation"]is False
    assert archive.world_execution_status("10")["blocked"]is False
    stored=snapshot(tmp_path)
    assert archive.finish_execution("run",finish_request())==released
    with pytest.raises(FileExistsError):archive.finish_execution("run",finish_request(reason="different"))
    with pytest.raises(FileExistsError):archive.finish_execution("run",finish_request(confirmed=False))
    with pytest.raises(ValueError):archive.finish_execution("run",finish_request(OTHER_EXECUTION))
    assert snapshot(tmp_path)==stored
    assert archive.claim_execution("run",request())["accepted"]is False
    assert archive.claim_execution("other",request("other",execution=OTHER_EXECUTION))["accepted"]is True


def test_request_cleanup_true_cannot_override_sealed_cleanup_failure(tmp_path):
    archive=ExamArchive(tmp_path);archive.claim_execution("run",request());complete(archive,cleanup=False)
    result=archive.finish_execution("run",finish_request())
    assert result["released"]is False and result["reason"]=="sealed-cleanup-unconfirmed"
    assert archive.world_execution_status("10")["blocked"]is True


@pytest.mark.parametrize("mutate",[lambda r:r.pop("worldRestoration"),
    lambda r:r["worldRestoration"].update(confirmed=False),
    lambda r:r["worldRestoration"].update(remainingParticipantIds=[7]),
    lambda r:r["worldRestoration"].update(worldId="11"),
    lambda r:r["worldRestoration"].update(settings={}),
    lambda r:r["worldRestoration"]["settings"]["synchronous_mode"].update(observed=True),
    lambda r:r["worldRestoration"]["settings"]["max_substeps"].update(matched=False),
    lambda r:r["worldRestoration"]["settings"]["max_substep_delta_time"].update(observed=.02),
    lambda r:r["worldRestoration"]["settings"]["substepping"].update(observed=1),
    lambda r:r["worldRestoration"]["settings"].pop("fixed_delta_seconds")])
def test_confirmed_cleanup_does_not_replace_world_restoration_readback(tmp_path,mutate):
    archive=ExamArchive(tmp_path);archive.claim_execution("run",request())
    result={"runId":"run","executionId":EXECUTION,"status":"failed","frames":0,
        "cleanup":{"confirmed":True,"errors":[]},"worldRestoration":restoration()}
    mutate(result);archive.seal("run",result)
    receipt=archive.finish_execution("run",finish_request())
    assert receipt["released"]is False and receipt["reason"]=="sealed-world-restoration-unconfirmed"
    assert archive.world_execution_status("10")["blocked"]is True


def test_new_claim_binds_world_and_terminal_execution_identity(tmp_path):
    archive=ExamArchive(tmp_path);archive.claim_execution("run",request())
    wrong=frame(plan());wrong["worldId"]="11"
    with pytest.raises(ValueError,match="world"):archive.append_frame("run",wrong)
    with pytest.raises(ValueError,match="admitted"):archive.seal("run",{"runId":"run","status":"failed","executionId":OTHER_EXECUTION})
    assert not(tmp_path/"run/sealed.json").exists()
    assert not(tmp_path/"run/frames").exists()


@pytest.mark.parametrize("mutate",[lambda r:r.update(executionId="not-a-uuid"),lambda r:r.update(executionId=True),
    lambda r:r.update(worldId=10),lambda r:r.update(worldId="01"),lambda r:r.update(worldId="١٠"),
    lambda r:r.update(worldId=str(2**64)),lambda r:r.update(frozenSha256="f"*64),
    lambda r:r.update(extra=True),lambda r:r.pop("frozen")])
def test_claim_request_strict_identity_and_hash_cannot_create_permit(tmp_path,mutate):
    archive=ExamArchive(tmp_path);req=request();mutate(req)
    with pytest.raises(ValueError):archive.claim_execution("run",req)
    assert list(tmp_path.iterdir())==[]


@pytest.mark.parametrize("name,raw",[("claims/foreign.json",b"{"),("releases/orphan.json",b"{}")])
def test_malformed_or_orphan_metadata_any_world_fails_closed(tmp_path,name,raw):
    archive=ExamArchive(tmp_path);path=tmp_path/".execution"/name;path.parent.mkdir(parents=True);path.write_bytes(raw)
    with pytest.raises((ValueError,KeyError)):archive.claim_execution("run",request())
    with pytest.raises((ValueError,KeyError)):archive.world_execution_status("10")
    assert not(tmp_path/"run/frozen.json").exists()


def test_claim_ack_loss_is_not_a_second_execution_permit(tmp_path,monkeypatch):
    archive=ExamArchive(tmp_path);original=archive.execution_status
    def lost_ack(run):
        if (tmp_path/".execution/claims/run.json").exists():raise ConnectionError("fixture claim response lost")
        return original(run)
    monkeypatch.setattr(archive,"execution_status",lost_ack)
    with pytest.raises(ConnectionError):archive.claim_execution("run",request())
    recovered=ExamArchive(tmp_path).claim_execution("run",request())
    assert recovered["accepted"]is False and recovered["execution"]["requiresReconciliation"]is True


def test_crash_between_frozen_and_admission_publish_fails_closed(tmp_path,monkeypatch):
    archive=ExamArchive(tmp_path)
    monkeypatch.setattr(archive,"_publish_execution",lambda *args:(_ for _ in ()).throw(OSError("fixture crash after freeze")))
    with pytest.raises(OSError):archive.claim_execution("run",request())
    recovered=ExamArchive(tmp_path)
    assert recovered.execution_status("run")["reason"]=="legacy-frozen-execution-outcome-unknown"
    assert recovered.claim_execution("run",request())["accepted"]is False


def test_seal_ack_loss_readback_and_release_ack_loss_are_exact(tmp_path,monkeypatch):
    archive=ExamArchive(tmp_path);archive.claim_execution("run",request());seal=complete(archive)
    durable=ExamArchive(tmp_path).execution_status("run")
    assert durable["sealSha256"]==digest(seal) and durable["result"]==seal["result"]
    original=archive._publish_execution
    def lost_ack(path,value):
        original(path,value)
        if path.parent.name=="releases":raise ConnectionError("fixture release response lost")
    monkeypatch.setattr(archive,"_publish_execution",lost_ack)
    with pytest.raises(ConnectionError):archive.finish_execution("run",finish_request())
    recovered=ExamArchive(tmp_path)
    assert recovered.execution_status("run")["released"]is True
    assert recovered.world_execution_status("10")["blocked"]is False
    assert recovered.finish_execution("run",finish_request())["released"]is True


def test_release_cannot_be_forged_against_another_claim_or_seal(tmp_path):
    archive=ExamArchive(tmp_path);archive.claim_execution("run",request());complete(archive);archive.finish_execution("run",finish_request())
    release_path=tmp_path/".execution/releases/run.json";value=json.loads(release_path.read_bytes());value["claimSha256"]="0"*64
    release_path.write_bytes(canonical(value))
    with pytest.raises(ValueError,match="release"):ExamArchive(tmp_path).world_execution_status("10")
    with pytest.raises(ValueError):ExamArchive(tmp_path).claim_execution("other",request("other"))


def test_status_rejects_committed_frame_tamper_and_never_trusts_result_count(tmp_path):
    archive=ExamArchive(tmp_path);archive.claim_execution("run",request());complete(archive)
    path=tmp_path/"run/frames/0000000000000001.json";value=json.loads(path.read_bytes());value["simTimeSec"]=123.
    path.write_bytes(canonical(value))
    with pytest.raises(ValueError,match="hash"):archive.execution_status("run")
    with pytest.raises(ValueError):archive.finish_execution("run",finish_request())
    assert not(tmp_path/".execution/releases/run.json").exists()


def _competing_claim(root, run, execution, barrier, queue):
    try:
        archive=ExamArchive(root);barrier.wait(20)
        result=archive.claim_execution(run,request(run,execution=execution))
        queue.put({"run":run,"accepted":result["accepted"],"reason":result["reason"]})
    except BaseException as exc:queue.put({"run":run,"error":str(exc)})


@pytest.mark.parametrize("same_run",[False,True])
def test_os_locked_multi_process_competition_returns_one_permit(tmp_path,same_run):
    context=multiprocessing.get_context("spawn");barrier=context.Barrier(3);queue=context.Queue()
    processes=[context.Process(target=_competing_claim,args=(str(tmp_path),"run" if same_run or i==0 else "other",
        EXECUTION if i==0 else OTHER_EXECUTION,barrier,queue))for i in range(2)]
    for process in processes:process.start()
    try:
        barrier.wait(20);results=[queue.get(timeout=25)for _ in processes]
        assert not any("error"in r for r in results),results
        assert sum(r["accepted"]is True for r in results)==1,results
    finally:
        for process in processes:
            process.join(10)
            if process.is_alive():process.terminate();process.join(5)
        queue.close()
    assert all(p.exitcode==0 for p in processes)


def test_http_reader_writer_sensor_capabilities_and_missing_read(tmp_path):
    client=TestClient(create_app(tmp_path,WRITE,READ,sensor_token=SENSOR),base_url="https://fixture")
    def headers(token):return {**dict((k.decode(),v.decode())for k,v in version_headers()),"authorization":"Bearer "+token}
    path="/internal/v1/exam/runs/run/execution"
    for token in (READ,SENSOR):assert client.post(path+"/claim",json=request(),headers=headers(token)).status_code==401
    assert client.post(path+"/claim",json=request(),headers=headers(WRITE)).status_code==200
    for suffix in (path,"/internal/v1/exam/execution-worlds/10"):
        assert client.get(suffix,headers=headers(READ)).status_code==200
        assert client.get(suffix,headers=headers(WRITE)).status_code==200
        assert client.get(suffix,headers=headers(SENSOR)).status_code==401
    for suffix in ("/internal/v1/exam/runs/run/archive","/internal/v1/exam/runs/run/archive/manifest",
                   "/internal/v1/exam/runs/run/archive/frames","/internal/v1/exam/runs/run/blobs/"+"0"*64):
        assert client.get(suffix,headers=headers(WRITE)).status_code==401
    assert client.post(path+"/finish",json=finish_request(),headers=headers(READ)).status_code==401
    assert client.post(path+"/finish",json=finish_request(),headers=headers(SENSOR)).status_code==401
    assert client.get("/internal/v1/exam/runs/missing/execution",headers=headers(READ)).status_code==404


def test_claim_envelope_preserves_original_frozen_four_mib_budget(tmp_path):
    req=request();raw=canonical(req["frozen"]);req["frozen"]["padding"]="x"*(MAX_DOCUMENT_BYTES-len(raw)-len(',"padding":""'))
    assert len(canonical(req["frozen"]))==MAX_DOCUMENT_BYTES
    req["frozenSha256"]=digest(req["frozen"])
    client=TestClient(create_app(tmp_path,WRITE,READ),base_url="https://fixture")
    headers={**dict((k.decode(),v.decode())for k,v in version_headers()),"authorization":"Bearer "+WRITE}
    response=client.post("/internal/v1/exam/runs/run/execution/claim",content=canonical(req),headers=headers)
    assert response.status_code==200,response.text[:500]
    assert response.json()["accepted"]is True


def test_real_loopback_mtls_execution_roundtrip_and_capability_boundaries(tmp_path):
    # Own an ephemeral archive-only process with private one-day test identities;
    # no production listener, world, user account or credential is touched.
    sys.path.insert(0,str(Path(__file__).resolve().parents[5]/"deploy/cluster"))
    from test_tls_helpers import TestTLS,service_entry
    with ExitStack() as stack:
        tls=TestTLS(tmp_path)
        writer=tls.token_file("execution-writer");reader=tls.token_file("execution-reader")
        sensor=tls.token_file("execution-sensor")
        url=stack.enter_context(tls.service(service_entry("archive"),"archive",{
            "AW_HIL_ARCHIVE_DIR":tmp_path/"private-archive","AW_HIL_ARCHIVE_TOKEN_FILE":writer,
            "AW_HIL_ARCHIVE_READ_TOKEN_FILE":reader,"AW_HIL_ARCHIVE_SENSOR_TOKEN_FILE":sensor},writer))
        ports=[tls.endpoint(url,token)for token in (writer,reader,sensor)]
        for port in ports:stack.callback(port.close)
        write,read,restricted=ports;path="/internal/v1/exam/runs/run/execution"
        with pytest.raises(FileNotFoundError):write.json("GET",path)
        for port in (read,restricted):
            with pytest.raises(ServiceUnavailable):port.json("POST",path+"/claim",request())
        claim=write.json("POST",path+"/claim",request())
        assert claim["accepted"]is True
        assert write.json("GET",path)==read.json("GET",path)
        assert write.json("GET","/internal/v1/exam/execution-worlds/10")["blocked"]is True
        with pytest.raises(ServiceUnavailable):restricted.json("GET",path)
        with pytest.raises(ServiceUnavailable):restricted.json("GET","/internal/v1/exam/execution-worlds/10")
        with pytest.raises(ServiceUnavailable):write.json("GET","/internal/v1/exam/runs/run/archive/manifest")
        write.json("POST","/internal/v1/exam/runs/run/frames",frame(plan()))
        result={"runId":"run","executionId":EXECUTION,"status":"completed","frames":1,"reason":None,
            "cleanup":{"confirmed":True,"errors":[]},"worldRestoration":restoration()}
        sealed=write.json("POST","/internal/v1/exam/runs/run/seal",result)
        status=write.json("GET",path)
        assert status["result"]==result and status["sealSha256"]==digest(sealed)
        assert status["requiresReconciliation"]is True
        assert write.json("POST",path+"/finish",finish_request())["released"]is True
        assert write.json("GET","/internal/v1/exam/execution-worlds/10")["blocked"]is False
        assert write.json("POST",path+"/claim",request())["accepted"]is False
