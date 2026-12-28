"""Immutable same-Run archive rejects substitution and tampering."""
from copy import deepcopy
import hashlib
import json
import pytest

from cold_archive.exam_archive import ExamArchive, canonical, publish, MAX_ARCHIVE_PAGE_BYTES
from cluster_runtime.input_catalog import fixed_check_frame
from cluster_runtime.exam_contracts import output_header


def plan():
    selected=[{"inputId":"ego_state","frequencyHz":20.,"required":True},{"inputId":"target_speed","frequencyHz":20.,"required":True}]
    return {"contractVersion":"aw-hil.exam-run/1","runId":"run","objects":[{"id":"algorithm","type":"control","version":"1","configurationHash":"f"*64,"selectedInputs":selected}],"scenario":{"actors":[{"id":"ego","role":"ego"}]}}


def frame(frozen):
    request=fixed_check_frame("control",frozen["objects"][0]["selectedInputs"])
    request.update(runId="run",vehicleId="ego")
    output=output_header(request,"control")
    output.update(control={"throttle":0.,"brake":1.,"steer":0.})
    truth={"contractVersion":"aw-hil.ground-truth/1","runId":"run","vehicleId":"ego","frameId":1,"simTimeSec":0.,"ego":{},"objects":[],"trafficLights":[],"collisions":[],"coverage":{}}
    return {"contractVersion":"aw-hil.exam-evidence-frame/1","runId":"run","frameId":1,"simTimeSec":0.,"worldId":"10","vehicles":[{"vehicleId":"ego","groundTruth":truth,"control":output["control"],"exchanges":[{"algorithmId":"algorithm","implementationVersion":"1","configurationHash":"f"*64,"input":request,"output":output,"latencyMs":1.,"status":"ok","reason":""}]}]}


def test_archive_hashes_empty_point_packet_and_fails_tampering(tmp_path):
    archive=ExamArchive(tmp_path); frozen=plan(); archive.freeze("run",frozen)
    reference=archive.blob("run","ego",1,"lidar_points",b"",{"encoding":"xyzi-f32le"})
    assert reference["bytes"]==0 and reference["sha256"]==hashlib.sha256(b"").hexdigest()
    row=frame(frozen); archive.append_frame("run",row)
    archive.incident("run",{"runId":"run","reason":"operator-stop"})
    archive.seal("run",{"runId":"run","status":"stopped"})
    assert archive.archive("run")["timeline"]==[row]
    path=tmp_path/"run/frames/0000000000000001.json"
    row["vehicles"][0]["control"]["brake"]=0
    path.write_text(json.dumps(row),encoding="utf8")
    with pytest.raises(ValueError,match="hash mismatch"): archive.archive("run")


def test_wrong_frame_recursive_truth_leak_and_version_substitution_fail(tmp_path):
    archive=ExamArchive(tmp_path); frozen=plan(); archive.freeze("run",frozen)
    for mutate in (lambda r:r["vehicles"][0]["exchanges"][0]["output"].update(frameId=2),
                   lambda r:r["vehicles"][0]["exchanges"][0].update(configurationHash="e"*64),
                   lambda r:r["vehicles"][0]["exchanges"][0]["input"]["inputs"]["ego_state"].update(source={"gt_objects":[]})):
        row=frame(frozen); mutate(row)
        with pytest.raises(ValueError): archive.append_frame("run",row)
    archive.append_frame("run",frame(frozen))
    changed=deepcopy(frozen); changed["objects"][0]["version"]="2"
    with pytest.raises(FileExistsError): archive.freeze("run",changed)


def test_partial_failure_ledger_without_hardware_evidence_keeps_original_admission(tmp_path):
    archive=ExamArchive(tmp_path);archive.freeze('run',plan())
    pending={'runId':'run','frameId':1,'simTimeSec':0.,'reason':'cloud exchange failed',
        'cloudExchange':{'input':{'runId':'run'},'output':None},
        'vehicles':[{'vehicleId':'ego','exchanges':[{'status':'pending'}]}]}
    archive.incident('run',pending)
    assert archive.incidents('run')==[pending]


def test_manifest_pages_reproduce_exact_seal_and_reject_cursor_frame_or_blob_tamper(tmp_path):
    archive=ExamArchive(tmp_path);archive.freeze('run',plan())
    for index in range(1,4):
        row=frame(plan());row['frameId']=index;row['simTimeSec']=(index-1)*.05
        # Disk fixtures exercise immutable readback, not native execution.
        publish(tmp_path/'run'/'frames'/f'{index:016d}.json',canonical(row))
    archive.seal('run',{'runId':'run','status':'completed'})
    before={p.name:p.read_bytes() for p in (tmp_path/'run').glob('*.json')}
    manifest=archive.archive_manifest('run');seal=manifest['sealSha256']
    first=archive.archive_page('run',seal,0,2);last=archive.archive_page('run',seal,first['nextOffset'],2)
    assert first['offset']==0 and first['nextOffset']==2 and first['done'] is False
    assert last['done'] is True and last['nextOffset']==3
    assert first['timeline']+last['timeline']==archive.archive('run')['timeline']
    assert before=={p.name:p.read_bytes() for p in (tmp_path/'run').glob('*.json')}
    for args in (('0'*64,0,2),(seal,4,2),(seal,0,33)):
        with pytest.raises(ValueError):archive.archive_page('run',*args)
    path=tmp_path/'run'/'frames'/'0000000000000002.json'
    original=path.read_bytes();path.write_bytes(original.replace(b'"worldId":"10"',b'"worldId":"11"'))
    with pytest.raises(ValueError,match='hash/identity'):archive.archive_page('run',seal,0,2)
    path.write_bytes(original)
    (tmp_path/'run'/'frames'/'0000000000000004.json').write_bytes(original)
    with pytest.raises(ValueError,match='files differ'):archive.archive_manifest('run')


def test_more_than_64mib_timeline_is_read_as_bounded_verified_pages(tmp_path):
    archive=ExamArchive(tmp_path);archive.freeze('run',plan())
    total=0
    for index in range(18):
        row=frame(plan());row.update(frameId=index+1,simTimeSec=index*.05)
        row['vehicles'][0]['groundTruth']['fixturePayload']='x'*(3_800_000)
        raw=canonical(row);total+=len(raw)
        publish(tmp_path/'run'/'frames'/f'{index+1:016d}.json',raw)
    assert total>64*1024*1024
    archive.seal('run',{'runId':'run','status':'completed'})
    manifest=archive.archive_manifest('run');offset=0;observed=[]
    while offset<manifest['frameCount']:
        page=archive.archive_page('run',manifest['sealSha256'],offset,32)
        assert len(canonical(page))<=MAX_ARCHIVE_PAGE_BYTES
        observed.extend(row['frameId'] for row in page['timeline']);offset=page['nextOffset']
    assert observed==list(range(1,19))


def test_page_rechecks_blob_original_bytes_before_returning_frame(tmp_path):
    archive=ExamArchive(tmp_path);archive.freeze('run',plan())
    reference=archive.blob('run','ego',1,'lidar_points',b'point-bytes',{'encoding':'xyzi-f32le'})
    row=frame(plan());row['vehicles'][0]['groundTruth']['fixtureReference']=reference
    publish(tmp_path/'run'/'frames'/'0000000000000001.json',canonical(row))
    archive.seal('run',{'runId':'run','status':'completed'})
    manifest=archive.archive_manifest('run')
    assert archive.archive_page('run',manifest['sealSha256'])['timeline']==[row]
    path=tmp_path/'run'/'blobs'/(reference['sha256']+'.bin')
    assert path.is_file()
    path.write_bytes(b'corrupted')
    with pytest.raises(ValueError,match='corrupted'):
        archive.archive_page('run',manifest['sealSha256'])
