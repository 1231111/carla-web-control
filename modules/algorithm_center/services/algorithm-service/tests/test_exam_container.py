"""Actual installed-container protocol fixture; no pull, CARLA, HIL or model.

Opt in with AW_HIL_EXAM_CONTAINER_IMAGE=<installed repository@sha256:digest>.
An explicit image must work: missing Docker/image fails rather than skips.
"""
from __future__ import annotations

from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import importlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import time

import pytest

PROJECT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("_exam_container_algorithm_service", PROJECT / "main.py")
service = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(service)
from cluster_runtime.input_catalog import fixed_check_frame

registry_module = importlib.import_module("_aw_hil_algorithm_service.application.exam_registry")
adapters = importlib.import_module("_aw_hil_algorithm_service.infrastructure.exam_adapters")
SELECTED = [dict(inputId=key, frequencyHz=20., required=True) for key in ("ego_state", "target_speed")]

# BusyBox awk intentionally accepts only the registry's ASCII fixed-fixture
# header tokens; it is not a general JSON parser or production controller.
# Every response is one bounded NDJSON line. No fabricated engine inputs occur.
AWK = r'''function raw(k, s,p) {
 p="\"" k "\":"; if(!match($0,p)) exit 65; s=substr($0,RSTART+RLENGTH);
 if(substr(s,1,1)=="\"") {if(!match(s,/^"[^"\\]*"/)) exit 65}
 else {if(!match(s,/^-?[0-9]+([.][0-9]+)?([eE][+-]?[0-9]+)?/)) exit 65}
 return substr(s,1,RLENGTH)
}
{
 if(length($0)>262144 || substr($0,1,1)!="{" || substr($0,length($0),1)!="}") exit 65;
 c=raw("contractVersion"); r=raw("runId"); v=raw("vehicleId"); f=raw("frameId"); t=raw("simTimeSec"); d=raw("deadlineMs");
 if(c!="\"control/1\"") exit 65;
 if(r=="\"container-timeout\"") system("sleep 5");
 if(r=="\"container-wrong-frame\"") f=f+1;
 printf "{\"contractVersion\":%s,\"runId\":%s,\"vehicleId\":%s,\"frameId\":%s,\"simTimeSec\":%s,\"deadlineMs\":%s,\"type\":\"control\",\"status\":\"ok\",\"reason\":\"transparent-container-protocol-fixture\",\"control\":{\"throttle\":0,\"brake\":1,\"steer\":0}}\n",c,r,v,f,t,d;
 fflush()
}'''
SCRIPT = "exec awk '" + AWK + "'"


def docker(*args, check=True):
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=check, timeout=15,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)


def absent(name):
    result = docker("container", "inspect", name, check=False)
    assert result.returncode != 0, "owned candidate container survived release"
    return {"name": name, "exitCode": result.returncode, "stderr": result.stderr.strip()}


def cleanup_fixture_volumes(inspection):
    result=[]
    for mount in inspection.get("Mounts", []):
        checked=docker("volume", "inspect", mount["Name"], check=False)
        row={"name":mount["Name"],"destination":mount["Destination"],"adapterRemovedVolume":checked.returncode!=0,
            "postAdapterInspectExitCode":checked.returncode,"harnessCleanupRequired":checked.returncode==0}
        if checked.returncode==0:
            # Only this fixture's exact inspected anonymous volume. Never prune
            # or remove unrelated Docker data. Preserve the adapter limitation.
            removed=docker("volume", "rm", mount["Name"])
            row["harnessRemoval"]={"exitCode":removed.returncode,"stdout":removed.stdout.strip()}
        final=docker("volume", "inspect", mount["Name"], check=False)
        assert final.returncode!=0,"fixture-owned anonymous volume cleanup failed"
        row["finalInspectExitCode"]=final.returncode
        result.append(row)
    return result


@pytest.fixture
def actual_registry(tmp_path, request):
    image = os.environ.get("AW_HIL_EXAM_CONTAINER_IMAGE")
    if not image:
        pytest.skip("explicit preinstalled immutable container fixture image not selected")
    assert re.fullmatch(r"[A-Za-z0-9._/:@-]+@sha256:[0-9a-f]{64}", image), "immutable installed image required"
    image_inspect = json.loads(docker("image", "inspect", image).stdout)[0]
    assert image in image_inspect["RepoDigests"]
    workers = []
    def factory(config):
        adapter = adapters.make_adapter(config)
        workers.append(adapter)
        return adapter
    registry = registry_module.ExamRegistry(tmp_path / "registry", slots=2, adapter_factory=factory)
    evidence = {"fixtureOnly": True, "productionAccepted": False, "image": image,
        "installedImageId": image_inspect["Id"], "repoDigests": image_inspect["RepoDigests"],
        "dockerServerVersion": docker("info", "--format", "{{.ServerVersion}}").stdout.strip(),
        "imagePulled": False, "candidate": "transparent BusyBox awk NDJSON brake fixture",
        "test": request.node.name, "carlaAccess": False, "physicalHil": False}
    try:
        yield registry, image, workers, evidence
    finally:
        registry.close()
        evidence["finalOwnedContainerAbsence"] = [absent(worker.name) for worker in workers]
        inspections=evidence.get("containers", [])
        evidence["ownedVolumeCleanup"] = [row for inspection in inspections for row in cleanup_fixture_volumes(inspection)]
        output = os.environ.get("AW_HIL_EXAM_CONTAINER_EVIDENCE")
        if output:
            directory = Path(output); directory.mkdir(parents=True, exist_ok=True)
            (directory / (request.node.name + ".json")).write_text(
                json.dumps(evidence, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf8")
        assert not any(row["harnessCleanupRequired"]for row in evidence["ownedVolumeCleanup"]), "adapter leaked an owned anonymous image volume"


def ready(registry, image, workers, evidence):
    config = dict(name="transparent-installed-container-fixture", type="control", contractVersion="control/1",
        implementationVersion="busybox-awk-protocol-fixture-1", selectedInputs=deepcopy(SELECTED),
        timeoutMs=10000., resource=dict(cpuCores=1., memoryMb=128, gpuCount=0), outputMode="control",
        transport=dict(kind="container", image=image, args=["/bin/sh", "-c", SCRIPT]))
    registered = registry.register(config)
    checked = registry.check(registered["id"])
    evidence.update(registered=registered, check=checked)
    assert checked["state"] == "ready", checked
    assert checked["check"]["fixtureOnly"] and checked["check"]["restartRecoveryChecked"]
    assert checked["check"]["resourceReleaseConfirmed"]
    assert [row["frameId"] for row in checked["check"]["checks"]] == [1, 2, 3]
    assert len(workers) == 2 and workers[0] is not workers[1]
    evidence["healthContainerAbsence"] = [absent(worker.name) for worker in workers]
    return registered["id"]


def lease(registry, identity, run, evidence):
    leased = registry.lease(dict(algorithmId=identity, runId=run))
    adapter = registry.leases[leased["leaseId"]]["workers"][0]["adapter"]
    inspection = json.loads(docker("container", "inspect", adapter.name).stdout)[0]
    evidence.update(lease=leased, containerInspect=inspection)
    evidence.setdefault("containers",[]).append(inspection)
    host = inspection["HostConfig"]
    assert inspection["State"]["Running"] and host["NetworkMode"] == "none"
    assert host["ReadonlyRootfs"] and host["Memory"] == 128 * 1024 * 1024
    assert host["NanoCpus"] == 1000000000 and host["PidsLimit"] == 64
    assert host["CapDrop"] == ["ALL"] and "no-new-privileges" in host["SecurityOpt"]
    assert not host["Privileged"] and not host["Binds"]
    # Official Redis declares /data as VOLUME. Docker's anonymous image volume
    # is writable despite a read-only rootfs; do not claim all mounts read-only.
    declared=set(inspection["Config"].get("Volumes") or {})
    assert all(mount["Type"]=="volume" and mount["Destination"] in declared for mount in inspection["Mounts"])
    evidence["writableImageDeclaredAnonymousVolumes"]=[mount["Destination"] for mount in inspection["Mounts"] if mount["RW"]]
    evidence["rootfsReadOnlyDoesNotMakeImageVolumesReadOnly"]=True
    assert inspection["Image"] == evidence["installedImageId"]
    return leased, adapter


def frame(run, deadline=5000.):
    value = fixed_check_frame("control", SELECTED)
    value.update(runId=run, deadlineMs=deadline)
    return value


def test_installed_container_check_restart_lease_frame_isolation_and_release(actual_registry):
    registry, image, workers, evidence = actual_registry
    identity = ready(registry, image, workers, evidence)
    leased, adapter = lease(registry, identity, "container-formal-fixture", evidence)
    request = frame("container-formal-fixture")
    result = registry.execute(leased["leaseId"], request)
    evidence.update(formalProtocolFrame=request, response=result)
    assert result["status"] == "ok", result
    assert result["output"]["frameId"] == request["frameId"]
    assert result["output"]["control"] == dict(throttle=0, brake=1, steer=0)
    assert result["receipts"][0]["implementationVersion"] == "busybox-awk-protocol-fixture-1"
    released = registry.release(leased["leaseId"])
    evidence.update(release=released, releaseContainerAbsence=absent(adapter.name))
    assert released["released"] and registry.release(leased["leaseId"])["replayed"]
    evidence["requiredProtocolChecksPassed"]=True


def test_installed_container_same_registration_parallel_leases_keep_run_frame_and_resource_ownership(actual_registry):
    registry, image, workers, evidence = actual_registry
    identity = ready(registry, image, workers, evidence)
    first, a = lease(registry, identity, "parallel-run-a", evidence)
    second, b = lease(registry, identity, "parallel-run-b", evidence)
    assert a.name!=b.name and a.process.pid!=b.process.pid
    requests=[]
    for run,index in (("parallel-run-a",101),("parallel-run-b",202)):
        value=frame(run);value.update(frameId=index,simTimeSec=index*.05)
        for observation in value["inputs"].values():observation.update(frameId=index,simTimeSec=value["simTimeSec"])
        requests.append(value)
    with ThreadPoolExecutor(max_workers=2)as pool:
        futures=[pool.submit(registry.execute,leased["leaseId"],request)for leased,request in zip((first,second),requests)]
        results=[future.result()for future in futures]
    evidence.update(parallelLeases=[first,second],parallelFrames=requests,parallelResponses=results)
    for result,request in zip(results,requests):
        assert result["status"]=="ok",result
        assert result["output"]["runId"]==request["runId"] and result["output"]["frameId"]==request["frameId"]
    registry.release(first["leaseId"])
    evidence["firstReleasedContainerAbsent"]=absent(a.name)
    surviving=json.loads(docker("container","inspect",b.name).stdout)[0]
    assert surviving["State"]["Running"]
    continued=deepcopy(requests[1]);continued.update(frameId=203,simTimeSec=203*.05)
    for observation in continued["inputs"].values():observation.update(frameId=203,simTimeSec=continued["simTimeSec"])
    evidence["secondLeaseAfterFirstReleased"]=registry.execute(second["leaseId"],continued)
    assert evidence["secondLeaseAfterFirstReleased"]["status"]=="ok"
    registry.release(second["leaseId"])
    evidence["secondReleasedContainerAbsent"]=absent(b.name)
    evidence["requiredProtocolChecksPassed"]=True


@pytest.mark.parametrize("run,expected", [("container-wrong-frame", "frame_mismatch"), ("container-timeout", "timeout")])
def test_installed_container_invalid_or_timed_out_frame_releases_owned_container(actual_registry, run, expected):
    registry, image, workers, evidence = actual_registry
    identity = ready(registry, image, workers, evidence)
    leased, adapter = lease(registry, identity, run, evidence)
    request = frame(run, 250. if expected == "timeout" else 5000.)
    started = time.monotonic()
    result = registry.execute(leased["leaseId"], request)
    evidence.update(formalProtocolFrame=request, response=result, wallElapsedSec=time.monotonic() - started,
        rejectionContainerAbsence=absent(adapter.name))
    assert result["status"] == "rejected" and result["reason"] == expected, result
    assert result["output"] is None and result["released"]
    assert result["safety"]["control"]["brake"] == 1 and result["safety"]["status"] == "safe-stop"
    assert result["safety"]["contractVersion"]=="aw-hil.exam/1" and "type" not in result["safety"]
    assert registry.release(leased["leaseId"])["replayed"]
    evidence["requiredProtocolChecksPassed"]=True
