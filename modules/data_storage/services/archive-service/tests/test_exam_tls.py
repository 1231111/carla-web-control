"""Real independent HTTPS algorithm and archive processes, private ephemeral data."""
from contextlib import ExitStack
import importlib.util
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[5]
sys.path.insert(0,str(ROOT/"deploy/cluster"))
from test_tls_helpers import TestTLS,service_entry
from cluster_runtime.input_catalog import fixed_check_frame
from cluster_runtime.transport import ServiceUnavailable
import pytest


def test_checked_process_lease_exchange_archive_roundtrip():
    with TemporaryDirectory() as temporary, ExitStack() as stack:
        root=Path(temporary);tls=TestTLS(root)
        writer=tls.token_file("archive-writer");reader=tls.token_file("archive-reader");sensor=tls.token_file("archive-sensor")
        archive_url=stack.enter_context(tls.service(service_entry("archive"),"archive",{
            "AW_HIL_ARCHIVE_DIR":root/"archive","AW_HIL_ARCHIVE_TOKEN_FILE":writer,"AW_HIL_ARCHIVE_READ_TOKEN_FILE":reader,"AW_HIL_ARCHIVE_SENSOR_TOKEN_FILE":sensor},writer))
        algorithm_token=tls.token_file("algorithm")
        algorithm_url=stack.enter_context(tls.service(service_entry("algorithm-runtime"),"algorithm-runtime",{
            "AW_HIL_ALGORITHM_TOKEN_FILE":algorithm_token,"AW_HIL_EXAM_ALGORITHM_DIR":root/"registry"},algorithm_token))
        algorithm=tls.endpoint(algorithm_url,algorithm_token);archive=tls.endpoint(archive_url,writer);read=tls.endpoint(archive_url,reader)
        stack.callback(algorithm.close);stack.callback(archive.close);stack.callback(read.close)
        selected=[{"inputId":k,"frequencyHz":20.,"required":True} for k in ("ego_state","target_speed")]
        candidate=algorithm.json("POST","/internal/v1/exam/algorithms",{
            "name":"reference-control","type":"control","contractVersion":"control/1","implementationVersion":"reference-1",
            "transport":{"kind":"process","command":[sys.executable,"-B","-u",str(ROOT/"modules/algorithm_center/services/algorithm-service/tools/reference_exam.py")]},
            "selectedInputs":selected,"timeoutMs":2000.,"resource":{"cpuCores":1.,"memoryMb":256,"gpuCount":0},"outputMode":"control"})
        checked=algorithm.json("POST",f"/internal/v1/exam/algorithms/{candidate['id']}/check",{},timeout=10)
        assert checked["state"]=="ready",checked
        lease=algorithm.json("POST","/internal/v1/exam/slots/lease",{"runId":"run","algorithmId":candidate["id"]},timeout=10)
        request=fixed_check_frame("control",selected);request.update(runId="run",vehicleId="ego",deadlineMs=2000.)
        exchange=algorithm.json("POST",f"/internal/v1/exam/slots/{lease['leaseId']}/frame",request,timeout=5)
        assert exchange["status"]=="ok",exchange
        frozen={"contractVersion":"aw-hil.exam-run/1","runId":"run","objects":[{"id":candidate["id"],"type":"control","version":"reference-1","configurationHash":candidate["configurationHash"],"selectedInputs":selected}],"scenario":{"actors":[{"id":"ego","role":"ego"}]}}
        archive.json("POST","/internal/v1/exam/runs/run/freeze",frozen)
        truth={"contractVersion":"aw-hil.ground-truth/1","runId":"run","vehicleId":"ego","frameId":1,"simTimeSec":0.,"ego":{},"objects":[],"trafficLights":[],"collisions":[],"coverage":{}}
        evidence={"contractVersion":"aw-hil.exam-evidence-frame/1","runId":"run","frameId":1,"simTimeSec":0.,"worldId":"1","vehicles":[{"vehicleId":"ego","groundTruth":truth,"control":exchange["output"]["control"],"exchanges":[{"algorithmId":candidate["id"],"implementationVersion":"reference-1","configurationHash":candidate["configurationHash"],"input":request,"output":exchange["output"],"latencyMs":1.,"status":"ok","reason":""}]}]}
        archive.json("POST","/internal/v1/exam/runs/run/frames",evidence)
        archive.json("POST","/internal/v1/exam/runs/run/seal",{"runId":"run","status":"completed"})
        result=read.json("GET","/internal/v1/exam/runs/run/archive")
        assert result["timeline"]==[evidence] and result["productionAccepted"] is False
        manifest=read.json("GET","/internal/v1/exam/runs/run/archive/manifest")
        page_path=f"/internal/v1/exam/runs/run/archive/frames?sealSha256={manifest['sealSha256']}&offset=0&limit=1"
        page=read.json("GET",page_path,max_bytes=8*1024*1024)
        assert manifest['frameCount']==1 and page['timeline']==[evidence] and page['done'] is True
        assert page['sealSha256']==manifest['sealSha256'] and page['nextOffset']==1
        with pytest.raises(ServiceUnavailable):archive.json('GET','/internal/v1/exam/runs/run/archive/manifest')
        restricted=tls.endpoint(archive_url,sensor);stack.callback(restricted.close)
        with pytest.raises(ServiceUnavailable): restricted.json("GET","/internal/v1/exam/runs/run/archive")
        with pytest.raises(ServiceUnavailable): restricted.json("GET","/internal/v1/exam/runs/run/archive/manifest")
        with pytest.raises(ServiceUnavailable): restricted.json("GET",page_path)
        assert algorithm.json("POST",f"/internal/v1/exam/slots/{lease['leaseId']}/release",{})["released"] is True
