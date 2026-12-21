import hashlib, json
import httpx
from app.blender_pipeline import register_candidate

def test_register_candidate_uploads_once_then_registers_and_checks_hash(tmp_path):
    raw = b'glTF' + b'candidate'; path = tmp_path/'candidate.glb'; path.write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest(); calls=[]
    def transport(request):
        calls.append((request.method, request.url.path, request.content))
        if request.url.path.endswith('/files'): return httpx.Response(200,json={'code':0,'data':{'sha256':digest,'storageVerified':True}})
        return httpx.Response(200,json={'code':0,'data':{'config':{'source':{'sha256':digest}}}})
    asset={'assetId':'candidate','source':{'sha256':digest}}
    row=register_candidate(str(path), asset, platform_url='http://platform.invalid', user='operator', timeout=3, transport=httpx.MockTransport(transport))
    assert row['config']['source']['sha256']==digest and [x[0] for x in calls]==['POST','POST']
