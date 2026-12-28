"""Seal-pinned bounded pages; software fixtures never constitute a formal Run."""
from copy import deepcopy
import hashlib
import json
from types import SimpleNamespace as NS
from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from modules.platform.modules.tasks.api.exam import build_exam_router
from modules.platform.modules.tasks.domain import exam_archive_reader as reader
from modules.platform.modules.tasks.domain.exam_tasks import ExamTasks, verify_archive


def fixture():
    frames=[{'runId':'run','frameId':index,'simTimeSec':index*.05,'vehicles':[]} for index in range(1,4)]
    frozen={'runId':'run','fixture':'隔离配置'}
    sha=lambda value:hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()
    seal={'contractVersion':'aw-hil.exam-archive/1','runId':'run','frozenSha256':sha(frozen),
        'frames':[{'frameId':r['frameId'],'sha256':sha(r)} for r in frames],
        'incidents':[],'events':[],'result':{'runId':'run','status':'completed'},'productionAccepted':False}
    manifest={'contractVersion':'aw-hil.exam-archive-manifest/1','runId':'run','sealSha256':sha(seal),
        'frameCount':3,'archive':{**seal,'frozen':frozen},'productionAccepted':False}
    def page(offset,limit):
        selected=frames[offset:offset+min(limit,2)];next_offset=offset+len(selected)
        return {'contractVersion':'aw-hil.exam-archive-page/1','runId':'run','sealSha256':manifest['sealSha256'],
            'frameCount':3,'offset':offset,'nextOffset':next_offset,'done':next_offset==3,
            'timeline':deepcopy(selected),'productionAccepted':False}
    def response(method,path,**options):
        assert method=='GET'
        if path.endswith('/manifest'):return deepcopy(manifest)
        from urllib.parse import parse_qs,urlsplit
        args=parse_qs(urlsplit(path).query)
        assert args['sealSha256']==[manifest['sealSha256']]
        return page(int(args['offset'][0]),int(args['limit'][0]))
    return Mock(json=Mock(side_effect=response)),manifest,page,frames


def test_pages_reassemble_original_archive_with_seal_and_complete_coverage():
    port,manifest,_,frames=fixture()
    value=verify_archive(reader.read_archive(port,'run'))
    assert value=={**manifest['archive'],'timeline':frames}
    assert port.json.call_count==3
    assert all(call.kwargs['max_bytes']<=16*1024*1024 for call in port.json.call_args_list)
    assert all(not call.args[1].endswith('/archive') for call in port.json.call_args_list)


@pytest.mark.parametrize('change',[
    lambda p:p.update(runId='other'),lambda p:p.update(sealSha256='0'*64),
    lambda p:p.update(offset=1),lambda p:p.update(nextOffset=3),
    lambda p:p.update(done=True),lambda p:p.update(timeline=[]),
    lambda p:p['timeline'][0].update(frameId=9),lambda p:p['timeline'][0].update(runId='other'),
    lambda p:p['timeline'][0].update(simTimeSec=99),lambda p:p.update(frameCount=4)])
def test_tampered_reordered_missing_or_substituted_page_rejected(change):
    port,manifest,page,_=fixture();bad=page(0,2);change(bad);port.json.return_value=bad;port.json.side_effect=None
    with pytest.raises(ValueError):reader.read_page(port,manifest,0,2)


def test_finite_aggregate_budget_not_an_unlimited_response(monkeypatch):
    port,_,_,_=fixture();monkeypatch.setattr(reader,'MAX_TIMELINE_BYTES',1)
    with pytest.raises(ValueError,match='512MiB'):reader.read_archive(port,'run')


def test_public_paged_archive_keeps_ownership_before_reading_and_bounds_query(tmp_path):
    port,manifest,_,_=fixture();store=ExamTasks(tmp_path/'exam')
    store._publish('runs','run',{'id':'run','ownerId':'owner'})
    actor={'id':'other','role':'operator'}
    runtime=NS(principal_from_request=lambda *_:actor,users={},management_store=NS(base_dir=tmp_path),
        ok=lambda value:{'code':0,'data':value})
    app=FastAPI();app.include_router(build_exam_router(runtime,store=store,archive_endpoint=port));client=TestClient(app)
    for path in ('manifest',f"frames?sealSha256={manifest['sealSha256']}"):
        assert client.get('/api/v1/exam/runs/run/archive/'+path).status_code==403
    port.json.assert_not_called();actor['id']='owner'
    assert client.get('/api/v1/exam/runs/run/archive/manifest').status_code==200
    assert client.get(f"/api/v1/exam/runs/run/archive/frames?sealSha256={manifest['sealSha256']}&limit=33").status_code==422
    result=client.get('/api/v1/exam/runs/run/archive')
    assert result.status_code==200 and len(result.json()['data']['timeline'])==3
