import hashlib, json
import httpx
import pytest
from app.blender_pipeline import register_candidate

def test_register_candidate_uploads_once_then_registers_and_checks_hash(tmp_path):
    raw = b'glTF' + b'candidate'; path = tmp_path/'candidate.glb'; path.write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest(); calls=[]
    def transport(request):
        calls.append((request.method, request.url.path, request.content))
        if request.url.path == '/api/v1/resources/actor-assets/files':
            assert request.headers['x-asset-sha256'] == digest
            return httpx.Response(200,json={'code':0,'data':{'sha256':digest,'storageVerified':True}})
        if request.method == 'POST':
            assert request.url.path == '/api/v1/resources/actor-assets'
        else:
            assert request.method == 'GET' and request.url.path == '/api/v1/resources/actor-assets/candidate'
        return httpx.Response(200,json={'code':0,'data':{'config':asset}})
    asset={'assetId':'candidate','version':1,'source':{'sha256':digest}}
    row=register_candidate(str(path), asset, platform_url='http://platform.invalid', user='operator', timeout=3, transport=httpx.MockTransport(transport))
    assert row['config']['source']['sha256']==digest and [x[0] for x in calls]==['POST','POST','GET']


def test_register_candidate_refuses_mismatched_independent_readback(tmp_path):
    raw=b'glTFcandidate'; path=tmp_path/'candidate.glb'; path.write_bytes(raw)
    digest=hashlib.sha256(raw).hexdigest()
    asset={'assetId':'candidate','version':1,'source':{'sha256':digest}}
    calls=[]
    def transport(request):
        calls.append(request.method)
        if request.url.path.endswith('/files'):
            return httpx.Response(200,json={'code':0,'data':{'sha256':digest,'storageVerified':True}})
        record = {**asset,'version':2} if request.method=='GET' else asset
        return httpx.Response(200,json={'code':0,'data':{'config':record}})
    with pytest.raises(RuntimeError,match='独立读回'):
        register_candidate(str(path),asset,platform_url='http://platform.invalid',user='operator',transport=httpx.MockTransport(transport))
    assert calls==['POST','POST','GET']


def test_register_candidate_does_not_retry_or_create_after_upload_rejection(tmp_path):
    path=tmp_path/'candidate.glb'; path.write_bytes(b'glTFcandidate')
    calls=[]
    def transport(request):
        calls.append((request.method,request.url.path))
        return httpx.Response(403,json={'code':403})
    asset={'assetId':'candidate','version':1,'source':{'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}}
    with pytest.raises(RuntimeError,match='上传失败'):
        register_candidate(str(path),asset,platform_url='http://platform.invalid',user='operator',transport=httpx.MockTransport(transport))
    assert calls==[('POST','/api/v1/resources/actor-assets/files')]
