"""Single-shot registration never confirms mismatched or unbounded readback."""
from copy import deepcopy
import asyncio
import hashlib
import json
import time
import zipfile
import httpx
import pytest
from app.blender_pipeline import RegistrationRejected, RegistrationUnknown, register_candidate
from test_asset_routes import RAW, asset, public, reply
from test_blender_pipeline import package_fixture

BASE = '/api/v1/resources/actor-assets'
DIGEST = hashlib.sha256(RAW).hexdigest()

def setup(tmp_path, alter=None):
    path = tmp_path / 'candidate.glb'; path.write_bytes(RAW)
    value = asset(); calls = []
    def handler(request):
        calls.append((request.method, request.url.path, request.content))
        assert request.headers['x-aw-user'] == 'operator'
        if alter:
            result = alter(request)
            if result is not None: return result
        if request.method == 'POST' and request.url.path.endswith('/files'):
            assert request.content == RAW
            return reply({'sha256':DIGEST,'bytes':len(RAW),'storageVerified':True})
        if request.method == 'POST':
            return reply(public())
        if '/versions/' in request.url.path:
            return httpx.Response(200, content=RAW, headers={'content-type':'model/gltf-binary','etag':f'"{DIGEST}"'})
        assert request.url.params['version'] == '1'
        return reply(public())
    def run():
        return register_candidate(str(path),value,platform_url='http://platform.invalid',user='operator',
                                  timeout=3,transport=httpx.MockTransport(handler))
    return run,calls

def test_upload_register_and_independently_read_exact_version_and_bytes(tmp_path):
    run,calls=setup(tmp_path); result=run()
    assert result['asset']==asset() and result['storageVerified'] is True
    assert result['engineVerified'] is False
    assert [(m,p) for m,p,_ in calls]==[('POST',BASE+'/files'),('POST',BASE),('GET',BASE+'/signal'),
        ('GET',BASE+'/signal/versions/1/files/'+DIGEST)]

@pytest.mark.parametrize('status,error',[(403,RegistrationRejected),(408,RegistrationUnknown),
                                       (503,RegistrationUnknown),(302,RegistrationUnknown)])
def test_error_classification_has_no_automatic_replay(tmp_path,status,error):
    run,calls=setup(tmp_path,lambda _:reply(status=status,outcomeUnknown=status!=403))
    with pytest.raises(error):run()
    assert len(calls)==1

def test_lost_registration_response_is_unknown_and_not_retried(tmp_path):
    def alter(request):
        if request.method=='POST' and request.url.path==BASE:
            raise httpx.ReadTimeout('response lost',request=request)
    run,calls=setup(tmp_path,alter)
    with pytest.raises(RegistrationUnknown):run()
    assert [m for m,_,_ in calls]==['POST','POST']

@pytest.mark.parametrize('target',['metadata','binary','etag','mime','compressed','oversized'])
def test_mismatched_or_unbounded_readback_cannot_confirm(tmp_path,target):
    def alter(request):
        if request.method!='GET':return
        if '/versions/' not in request.url.path:
            if target=='metadata':
                value=deepcopy(asset());value['name']='错误的资产'
                return reply({**public(),**value})
            if target=='oversized':return httpx.Response(200,content=b' '*(1024*1024+1))
            return
        headers={'content-type':'model/gltf-binary','etag':f'"{DIGEST}"'}
        if target=='etag':headers['etag']='"'+'0'*64+'"'
        if target=='mime':headers['content-type']='text/plain'
        if target=='compressed':headers['content-encoding']='unsupported'
        return httpx.Response(200,content=RAW+b'x' if target=='binary' else RAW,headers=headers)
    run,calls=setup(tmp_path,alter)
    with pytest.raises(RegistrationUnknown):run()
    assert len([1 for m,_,_ in calls if m!='GET'])==2


@pytest.mark.parametrize('mode',['missing-contract','wrong-contract','unknown-fourxx','missing-classification','wrong-code'])
def test_error_is_definite_only_with_exact_contract_and_explicit_false(tmp_path,mode):
    def alter(request):
        payload={'code':403,'contract':'aw-hil.actor-assets/1','data':None,'outcomeUnknown':False}
        if mode=='missing-contract':payload.pop('contract')
        if mode=='wrong-contract':payload['contract']='untrusted/2'
        if mode=='unknown-fourxx':payload['outcomeUnknown']=True
        if mode=='missing-classification':payload.pop('outcomeUnknown')
        if mode=='wrong-code':payload['code']=0
        return httpx.Response(403,json=payload)
    run,calls=setup(tmp_path,alter)
    with pytest.raises(RegistrationUnknown):run()
    assert len(calls)==1


@pytest.mark.parametrize('mode',['contract','upload-bytes','write-verification','write-document','inactive','history','duplicate-json'])
def test_strict_success_receipts_never_confirm_malformed_registration(tmp_path,mode):
    def alter(request):
        if request.method!='POST':return
        if mode=='contract':return httpx.Response(200,json={'code':0,'contract':'other/1','data':{}})
        if request.url.path.endswith('/files'):
            if mode=='upload-bytes':return reply({'sha256':DIGEST,'bytes':True,'storageVerified':True})
            if mode=='duplicate-json':return httpx.Response(200,content=b'{"code":0,"code":0}',headers={'Content-Type':'application/json'})
            return
        row=public()
        if mode=='write-verification':row['storageVerified']=False
        if mode=='write-document':row['name']='错误登记名称'
        if mode=='inactive':row['status']='retired'
        if mode=='history':row['versionNumbers']=[1,3]
        return reply(row)
    run,calls=setup(tmp_path,alter)
    with pytest.raises(RegistrationUnknown):run()
    assert len(calls)<=2


def test_total_deadline_includes_response_headers_and_never_retries(tmp_path):
    path=tmp_path/'candidate.glb';path.write_bytes(RAW);calls=[]
    async def handler(request):
        calls.append(request)
        await asyncio.Event().wait()
    started=time.monotonic()
    with pytest.raises(RegistrationUnknown):
        register_candidate(str(path),asset(),platform_url='http://platform.invalid',user='operator',
                           timeout=.03,transport=httpx.MockTransport(handler))
    assert time.monotonic()-started<1 and len(calls)==1


def test_total_deadline_stops_a_continuous_trickle_body(tmp_path):
    class Trickle(httpx.AsyncByteStream):
        async def __aiter__(self):
            while True:
                await asyncio.sleep(.005)
                yield b' '
    calls=[];path=tmp_path/'candidate.glb';path.write_bytes(RAW)
    def handler(request):
        calls.append(request)
        return httpx.Response(200,headers={'Content-Type':'application/json'},stream=Trickle())
    with pytest.raises(RegistrationUnknown):
        register_candidate(str(path),asset(),platform_url='http://platform.invalid',user='operator',
                           timeout=.03,transport=httpx.MockTransport(handler))
    assert len(calls)==1


def test_bounded_chunked_receipt_is_rejected_without_reading_unlimited_tail(tmp_path):
    reads=[]
    class Oversized(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(100):
                reads.append(1)
                yield b' '*(64*1024)
    path=tmp_path/'candidate.glb';path.write_bytes(RAW)
    with pytest.raises(RegistrationUnknown):
        register_candidate(str(path),asset(),platform_url='http://platform.invalid',user='operator',
                           transport=httpx.MockTransport(lambda _:httpx.Response(200,headers={'Content-Type':'application/json'},stream=Oversized())))
    assert len(reads)==17


def bundled_setup(tmp_path, alter=None):
    fixture=package_fixture(tmp_path/'bundle-fixture')
    bundle=tmp_path/'candidate.zip'
    names=['candidate.glb','candidate.fbx','candidate.manifest.json','report.json']
    with zipfile.ZipFile(bundle,'w',compression=zipfile.ZIP_DEFLATED) as package:
        for name in names:package.write(fixture['output'].parent/name,name)
    raw=bundle.read_bytes();sha=hashlib.sha256(raw).hexdigest()
    report=json.loads(fixture['report'].read_bytes())
    info={'sha256':sha,'bytes':len(raw),'previewSha256':DIGEST,
          'fbxSha256':hashlib.sha256(fixture['output'].with_suffix('.fbx').read_bytes()).hexdigest(),
          'manifestSha256':hashlib.sha256(fixture['output'].with_suffix('.manifest.json').read_bytes()).hexdigest(),
          'profileSha256':report['profileSha256'],'sourceSha256':report['sourceSha256'],
          'url':f'{BASE}/signal/versions/1/bundles/{sha}','available':True,'availabilityError':None}
    calls=[]
    def handler(request):
        calls.append((request.method,request.url.path))
        if alter:
            changed=alter(request,info,raw)
            if changed is not None:return changed
        if request.method=='POST' and request.url.path==BASE+'/files':
            return reply({'sha256':DIGEST,'bytes':len(RAW),'storageVerified':True})
        if request.method=='POST' and request.url.path==BASE+'/bundles':
            assert request.content==raw and request.headers['x-asset-sha256']==sha
            return reply({'sha256':sha,'bytes':len(raw),'storageVerified':True})
        if request.method=='GET' and '/files/' in request.url.path:
            return httpx.Response(200,content=RAW,headers={'Content-Type':'model/gltf-binary','ETag':f'"{DIGEST}"'})
        if request.method=='GET' and '/bundles/' in request.url.path:
            return httpx.Response(200,content=raw,headers={'Content-Type':'application/zip','ETag':f'"{sha}"'})
        if request.method=='POST':assert json.loads(request.content)=={'asset':asset(),'bundleSha256':sha}
        return reply({**public(),'productionBundle':info})
    def run():
        return register_candidate(str(fixture['output']),asset(),platform_url='http://platform.invalid',
                                  user='operator',bundle=str(bundle),transport=httpx.MockTransport(handler))
    return run,calls,bundle,info


def test_bundle_registration_retains_and_independently_reads_both_authoritative_originals(tmp_path):
    run,calls,_,info=bundled_setup(tmp_path)
    result=run();assert result['productionBundle']==info
    assert calls==[('POST',BASE+'/files'),('GET',BASE+'/files/'+DIGEST),
                   ('POST',BASE+'/bundles'),('GET',BASE+'/bundles/'+info['sha256']),
                   ('POST',BASE),('GET',BASE+'/signal'),
                   ('GET',BASE+'/signal/versions/1/files/'+DIGEST),
                   ('GET',BASE+'/signal/versions/1/bundles/'+info['sha256'])]


@pytest.mark.parametrize('mode',['unbound-bytes','bound-bytes','bundle-receipt','metadata-sha','metadata-available','metadata-url'])
def test_bundle_failure_is_unknown_and_never_confirms_partial_delivery(tmp_path,mode):
    def alter(request,info,raw):
        if mode=='bundle-receipt' and request.method=='POST' and request.url.path==BASE+'/bundles':
            return reply({'sha256':info['sha256'],'bytes':len(raw),'storageVerified':False})
        if request.method!='GET':return
        if mode in ('unbound-bytes','bound-bytes') and '/bundles/' in request.url.path:
            bound='/versions/' in request.url.path
            if bound==(mode=='bound-bytes'):
                return httpx.Response(200,content=raw+b'x',headers={'Content-Type':'application/zip','ETag':f'"{info["sha256"]}"'})
        if request.url.path==BASE+'/signal' and mode.startswith('metadata-'):
            changed=deepcopy(info)
            if mode=='metadata-sha':changed['manifestSha256']='0'*64
            if mode=='metadata-available':changed['available']=False;changed['availabilityError']='bundle_missing'
            if mode=='metadata-url':changed['url']='http://other.invalid/file.zip'
            return reply({**public(),'productionBundle':changed})
    run,calls,_,_=bundled_setup(tmp_path,alter)
    with pytest.raises(RegistrationUnknown):run()
    assert len(calls)<=8 and len([1 for method,path in calls if method=='POST' and path==BASE])<=1


@pytest.mark.parametrize('mode',['members','manifest','dimensions','collision','crc'])
def test_invalid_local_bundle_is_rejected_before_any_authority_write(tmp_path,mode):
    run,calls,bundle,_=bundled_setup(tmp_path)
    if mode=='crc':bundle.write_bytes(bundle.read_bytes()[:-12])
    else:
        with zipfile.ZipFile(bundle) as original:members={name:original.read(name) for name in original.namelist()}
        if mode=='members':members['another.glb']=members['candidate.glb']
        if mode=='manifest':members['candidate.manifest.json']=b'{}'
        if mode in ('dimensions','collision'):
            report=json.loads(members['report.json']);report[mode]={};members['report.json']=json.dumps(report).encode()
        with zipfile.ZipFile(bundle,'w') as changed:
            for name,raw in members.items():changed.writestr(name,raw)
    with pytest.raises(ValueError):run()
    assert calls==[]
