"""HTTP contract and failure tests for the sole-platform asset gateway."""
import asyncio
import hashlib
import json
import struct
import io
import zipfile

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.asset_routes import CONTRACT, MAX_FILE, MAX_JSON, create_asset_router

BASE = '/api/v1/scene-editor/assets'
UPSTREAM = '/api/v1/resources/actor-assets'
AUTH = {'X-AW-User': 'operator', 'Authorization': 'Bearer trusted-token'}


def triangle_glb():
    binary = struct.pack('<9f', 0, 0, 0, 1, 0, 0, 0, 1, 1)
    document = {'asset': {'version': '2.0'}, 'buffers': [{'byteLength': len(binary)}],
                'bufferViews': [{'buffer': 0, 'byteLength': len(binary)}],
                'accessors': [{'bufferView': 0, 'componentType': 5126, 'count': 3, 'type': 'VEC3'}],
                'meshes': [{'primitives': [{'attributes': {'POSITION': 0}}]}],
                'nodes': [{'mesh': 0}], 'scenes': [{'nodes': [0]}], 'scene': 0}
    raw = json.dumps(document, separators=(',', ':')).encode()
    raw += b' ' * (-len(raw) % 4)
    return (b'glTF' + struct.pack('<II', 2, 28 + len(raw) + len(binary))
            + struct.pack('<I4s', len(raw), b'JSON') + raw
            + struct.pack('<I4s', len(binary), b'BIN\0') + binary)


RAW = triangle_glb()
SHA = hashlib.sha256(RAW).hexdigest()


def asset(version=1):
    return {'schemaVersion': 'aw-hil.actor-asset/1', 'assetId': 'signal', 'version': version,
            'kind': 'traffic-light', 'blueprintId': 'traffic.traffic_light', 'name': '测试交通灯',
            'dimensions': {'lengthM': 1, 'widthM': 1, 'heightM': 3},
            'collision': {'shape': 'box', 'dimensions': {'lengthM': 1, 'widthM': 1, 'heightM': 3},
                          'center': {'x': 0, 'y': 0, 'z': 0}}, 'physics': [],
            'license': {'name': 'CC0', 'reference': 'https://creativecommons.org/publicdomain/zero/1.0/'},
            'source': {'fileName': 'triangle.glb', 'sha256': SHA, 'origin': '本测试构建的三角形'}}


def public(version=1):
    return {**asset(version), 'status': 'active', 'versionNumbers': list(range(1, version + 1)),
            'available': True, 'availabilityError': None, 'resourceId': 'platform-owned',
            'previewUrl': 'http://platform.invalid/untrusted', 'originalUrl': 'http://platform.invalid/untrusted',
            'storageVerified': True}


def reply(data=None, status=200, **extra):
    return httpx.Response(status, json={'code': 0 if status == 200 else status, 'message': '测试回执',
                                      'contract': CONTRACT, 'data': data, **extra})


def client(handler, timeout=1):
    app = FastAPI()
    app.include_router(create_asset_router('http://platform.invalid', timeout,
                                          lambda: httpx.MockTransport(handler)))
    return TestClient(app)


def native_catalog():
    from app.official_scene_contract import official_hash,native_asset_catalog
    blueprints=[{'id':'vehicle.fixture','tags':['vehicle'],'attributes':[]}]
    source={'schemaVersion':'aw-hil.official-native-source/1','serverVersion':'1.0','worldId':'123','mapName':'Town10HD_Opt',
        'opendriveSha256':'a'*64,'blueprints':blueprints,'blueprintsSha256':official_hash(blueprints),
        'spawnPoints':[],'mapActors':[],'weather':{key:0. for key in ('precipitation','fog_density','sun_altitude_angle','sun_azimuth_angle','wetness','cloudiness','wind_intensity')}}
    return native_asset_catalog(source)


def test_native_catalog_proxy_forwards_identity_and_exact_metadata_without_glb_projection():
    calls=[];data=native_catalog()
    def handler(request):calls.append(request);return reply(data)
    with client(handler) as session:
        assert session.get(BASE+'/native-source').status_code==401
        result=session.get(BASE+'/native-source',headers=AUTH)
    assert result.status_code==200 and result.json()['data']==data
    assert calls[0].url.path==UPSTREAM+'/native-source' and len(calls)==1
    assert calls[0].headers['authorization']==AUTH['Authorization']
    assert result.headers['cache-control']=='no-store'
    assert 'previewUrl' not in result.json()['data']['assets'][0]


@pytest.mark.parametrize('mutation',[
    lambda d:d.update(sourceSha256='b'*64),lambda d:d['assets'][0].update(assetDigest='b'*64),
    lambda d:d['assets'][0].update(assetId='custom-car'),lambda d:d['source'].update(worldId='124'),
])
def test_native_catalog_proxy_rejects_incomplete_or_laundered_refs(mutation):
    data=native_catalog();mutation(data)
    with client(lambda _:reply(data)) as session:
        result=session.get(BASE+'/native-source',headers=AUTH)
    assert result.status_code==502 and result.json()['outcomeUnknown'] is False


def test_native_catalog_proxy_rejects_source_overrides_without_upstream_access():
    calls=[]
    with client(lambda request:calls.append(request) or reply(native_catalog())) as session:
        assert session.get(BASE+'/native-source?worldId=124',headers=AUTH).status_code==400
    assert calls==[]


def test_identity_is_unique_and_forwarded_without_role_escalation():
    calls = []
    def handler(request):
        calls.append(request)
        return reply({'assets': [], 'total': 0})
    with client(handler) as session:
        assert session.get(BASE).status_code == 401
        for headers in ([('X-AW-User', 'operator'), ('X-AW-User', 'admin')],
                        [('X-AW-User', 'operator'), ('Authorization', 'a'), ('Authorization', 'b')]):
            assert session.get(BASE, headers=headers).status_code == 401
        assert session.get(BASE, headers=AUTH).status_code == 200
    assert len(calls) == 1
    assert calls[0].headers['x-aw-user'] == 'operator'
    assert calls[0].headers['authorization'] == AUTH['Authorization']
    assert 'x-aw-role' not in calls[0].headers
    assert calls[0].url.path == UPSTREAM
    assert calls[0].headers['accept-encoding'] == 'identity'


def test_upload_and_readback_preserve_exact_bytes_hash_and_etag():
    calls = []
    def handler(request):
        calls.append(request)
        if request.method == 'POST':
            assert request.content == RAW and request.headers['x-asset-sha256'] == SHA
            return reply({'sha256': SHA, 'bytes': len(RAW), 'storageVerified': True})
        return httpx.Response(200, content=RAW, headers={'Content-Type': 'model/gltf-binary', 'ETag': f'"{SHA}"'})
    with client(handler) as session:
        result = session.post(BASE + '/files', content=RAW, headers={**AUTH, 'X-Asset-Sha256': SHA})
        assert result.status_code == 200 and result.json()['data']['storageVerified']
        response = session.get(BASE + '/files/' + SHA, headers=AUTH)
        assert response.status_code == 200 and response.content == RAW
        assert response.headers['etag'] == f'"{SHA}"'
        assert response.headers['x-asset-sha256'] == hashlib.sha256(response.content).hexdigest()
    assert len(calls) == 2

def bundle_transport_fixture():
    """ZIP transport only; actual Blender package validation has separate tests."""
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w') as archive:
        for name,raw in [('candidate.glb',RAW),('candidate.fbx',b'protocol fixture'),
                         ('candidate.manifest.json',b'{}'),('report.json',b'{}')]:
            archive.writestr(name,raw)
    return stream.getvalue()

def test_bundle_upload_and_bound_download_preserve_original_zip():
    package=bundle_transport_fixture();digest=hashlib.sha256(package).hexdigest();calls=[]
    def handler(request):
        calls.append(request)
        if request.method=='POST':
            assert request.content==package and request.headers['content-type']=='application/zip'
            return reply({'sha256':digest,'bytes':len(package),'storageVerified':True})
        return httpx.Response(200,content=package,headers={'Content-Type':'application/zip','ETag':f'"{digest}"'})
    with client(handler) as session:
        assert session.post(BASE+'/bundles',content=package,headers={**AUTH,'X-Asset-Sha256':digest}).status_code==200
        for path in ('/bundles/'+digest,'/signal/versions/1/bundles/'+digest):
            read=session.get(BASE+path,headers=AUTH)
            assert read.status_code==200 and read.content==package and read.headers['etag']==f'"{digest}"'
    assert [x.url.path for x in calls]==[UPSTREAM+'/bundles',UPSTREAM+'/bundles/'+digest,
                                         UPSTREAM+'/signal/versions/1/bundles/'+digest]

@pytest.mark.parametrize('invalid',['preview','missing-sha','bytes','available','write-binding'])
def test_bundle_metadata_mismatch_cannot_confirm_a_version(tmp_path,invalid):
    row=public();info={'sha256':'a'*64,'bytes':100,'previewSha256':SHA,'fbxSha256':'b'*64,
        'manifestSha256':'c'*64,'profileSha256':'d'*64,'sourceSha256':'e'*64,
        'url':'https://untrusted.invalid/package','available':True,'availabilityError':None}
    if invalid=='preview':info['previewSha256']='0'*64
    if invalid=='missing-sha':del info['manifestSha256']
    if invalid=='bytes':info['bytes']=True
    if invalid=='available':info['available']='true'
    row['productionBundle']=info
    with client(lambda _:reply(row)) as session:
        if invalid=='write-binding':
            response=session.post(BASE,json={'asset':asset(),'bundleSha256':'0'*64},headers=AUTH)
            assert response.json()['outcomeUnknown'] is True
        else: response=session.get(BASE+'/signal',headers=AUTH)
        assert response.status_code==502

def test_bundle_metadata_url_is_derived_from_the_exact_version():
    row=public();row['productionBundle']={'sha256':'a'*64,'bytes':100,'previewSha256':SHA,
        'fbxSha256':'b'*64,'manifestSha256':'c'*64,'profileSha256':'d'*64,'sourceSha256':'e'*64,
        'url':'https://untrusted.invalid/package','available':True,'availabilityError':None}
    with client(lambda _:reply(row)) as session:
        response=session.get(BASE+'/signal?version=1',headers=AUTH)
        assert response.status_code==200
        assert response.json()['data']['productionBundle']['url']==BASE+'/signal/versions/1/bundles/'+'a'*64


def test_list_get_and_old_version_urls_are_fixed_to_exact_identity():
    def handler(request):
        if request.url.path == UPSTREAM:
            return reply({'assets': [public(2)], 'total': 1})
        assert request.url.params['version'] == '1'
        row = public(1); row['versionNumbers'] = [1, 2]
        return reply(row)
    with client(handler) as session:
        latest = session.get(BASE, headers=AUTH).json()['data']['assets'][0]
        old = session.get(BASE + '/signal?version=1', headers=AUTH).json()['data']
    assert latest['previewUrl'] == f'{BASE}/signal/versions/2/files/{SHA}'
    assert old['originalUrl'] == f'{BASE}/signal/versions/1/files/{SHA}'
    assert old['versionNumbers'] == [1, 2] and old['version'] == 1


def test_create_update_retire_are_forwarded_once_and_verified():
    calls = []
    def handler(request):
        calls.append(request)
        if request.method == 'DELETE':
            assert request.url.params['expectedVersion'] == '2'
            return reply({'retired': 'signal', 'version': 2})
        body = json.loads(request.content)
        assert body['asset'] == asset(1 if request.method == 'POST' else 2)
        if request.method == 'PUT': assert body['expectedVersion'] == 1
        return reply(public(body['asset']['version']))
    with client(handler) as session:
        assert session.post(BASE, headers=AUTH, json={'asset': asset()}).status_code == 200
        assert session.put(BASE + '/signal', headers=AUTH, json={'asset': asset(2), 'expectedVersion': 1}).status_code == 200
        assert session.delete(BASE + '/signal?expectedVersion=2', headers=AUTH).status_code == 200
    assert [request.method for request in calls] == ['POST', 'PUT', 'DELETE']


@pytest.mark.parametrize('status', [401, 403, 409, 412, 422, 428])
def test_definite_platform_rejection_remains_definite_and_never_retries(status):
    calls = []
    def handler(request): calls.append(request); return reply(status=status, outcomeUnknown=False)
    with client(handler) as session:
        result = session.post(BASE, headers=AUTH, json={'asset': asset()})
    assert result.status_code == status and result.json()['outcomeUnknown'] is False
    assert len(calls) == 1


@pytest.mark.parametrize('mode', ['timeout', 'disconnect', 'server-error', 'redirect', 'invalid-json',
                                  'wrong-contract', 'wrong-code', 'oversize', 'mismatched-write', 'missing-verification'])
def test_uncertain_writes_are_unknown_and_never_automatically_retried(mode):
    calls = []
    async def handler(request):
        calls.append(request)
        if mode == 'timeout': await asyncio.Event().wait()
        if mode == 'disconnect': raise httpx.ReadError('断网', request=request)
        if mode == 'server-error': return reply(status=503, outcomeUnknown=False)
        if mode == 'redirect': return httpx.Response(307, headers={'Location': 'http://other.invalid'})
        if mode == 'invalid-json': return httpx.Response(200, content=b'{', headers={'Content-Type': 'application/json'})
        if mode == 'wrong-contract': return httpx.Response(200, json={'code': 0, 'contract': 'other/2', 'data': {}})
        if mode == 'wrong-code': return httpx.Response(409, json={'code': 0, 'contract': CONTRACT, 'data': None})
        if mode == 'oversize': return httpx.Response(200, content=b' ' * (MAX_JSON + 1))
        row = public()
        if mode == 'mismatched-write': row['source']['sha256'] = '0' * 64
        if mode == 'missing-verification': row.pop('storageVerified')
        return reply(row)
    with client(handler, timeout=0.02) as session:
        result = session.post(BASE, headers=AUTH, json={'asset': asset()})
    assert result.status_code == 502 and result.json()['outcomeUnknown'] is True
    assert result.json()['operation'] == 'post:signal@1'
    assert len(calls) == 1


@pytest.mark.parametrize('mode', ['hash', 'etag', 'mime', 'oversize', 'encoding'])
def test_invalid_file_readback_cannot_appear_usable(mode):
    def handler(request):
        content = RAW if mode != 'hash' else RAW + b'x'
        if mode == 'oversize': content = b'x' * (MAX_FILE + 1)
        headers = {'Content-Type': 'model/gltf-binary', 'ETag': f'"{SHA}"'}
        if mode == 'etag': headers['ETag'] = '"wrong"'
        if mode == 'mime': headers['Content-Type'] = 'text/html'
        if mode == 'encoding': headers['Content-Encoding'] = 'gzip'
        return httpx.Response(200, content=content, headers=headers)
    with client(handler) as session:
        response = session.get(BASE + f'/signal/versions/1/files/{SHA}', headers=AUTH)
    assert response.status_code == 502 and response.json()['outcomeUnknown'] is False


@pytest.mark.parametrize('mode', ['json-size', 'file-size', 'duplicate-json', 'nonfinite-json',
                                  'missing-digest', 'wrong-digest', 'duplicate-digest', 'invalid-path'])
def test_invalid_local_requests_are_rejected_before_upstream_dispatch(mode):
    calls = []
    def handler(request): calls.append(request); return reply({})
    with client(handler) as session:
        if mode == 'json-size': result = session.post(BASE, headers=AUTH, content=b' ' * (MAX_JSON + 1))
        elif mode == 'file-size': result = session.post(BASE + '/files', headers={**AUTH, 'X-Asset-Sha256': SHA}, content=b'x' * (MAX_FILE + 1))
        elif mode == 'duplicate-json': result = session.post(BASE, headers=AUTH, content=b'{"asset":{},"asset":{}}')
        elif mode == 'nonfinite-json': result = session.post(BASE, headers=AUTH, content=b'{"asset":NaN}')
        elif mode == 'invalid-path': result = session.get(BASE + '/bad%20identity', headers=AUTH)
        else:
            headers = list(AUTH.items())
            if mode != 'missing-digest': headers.append(('X-Asset-Sha256', '0' * 64 if mode == 'wrong-digest' else SHA))
            if mode == 'duplicate-digest': headers.append(('X-Asset-Sha256', SHA))
            result = session.post(BASE + '/files', headers=headers, content=RAW)
    assert result.status_code in (400, 409, 413)
    assert result.json()['outcomeUnknown'] is False and calls == []


@pytest.mark.parametrize('mode', ['version', 'state', 'identity', 'history', 'fields', 'list-count'])
def test_invalid_asset_metadata_is_not_returned_as_success(mode):
    def handler(request):
        row = public()
        if mode == 'version': row['version'] = True
        if mode == 'state': row.update(status='retired', available=True)
        if mode == 'identity': row['assetId'] = 'another'
        if mode == 'history': row['versionNumbers'] = [1, 3]
        if mode == 'fields': row.pop('license')
        if mode == 'list-count': return reply({'assets': [row], 'total': 3})
        return reply(row)
    with client(handler) as session:
        response = session.get(BASE if mode == 'list-count' else BASE + '/signal?version=1', headers=AUTH)
    assert response.status_code == 502 and response.json()['outcomeUnknown'] is False


def test_gateway_requires_finite_positive_timeout():
    for value in (0, -1, float('inf'), float('nan')):
        with pytest.raises(ValueError): create_asset_router('http://platform.invalid', value, lambda: None)


def test_slow_request_body_times_out_before_any_upstream_write():
    calls = []
    class SlowBody(httpx.AsyncByteStream):
        async def __aiter__(self):
            await asyncio.Event().wait()
            yield b''
    def handler(request): calls.append(request); return reply({})
    async def run():
        app = FastAPI()
        app.include_router(create_asset_router('http://platform.invalid', 0.01,
                                              lambda: httpx.MockTransport(handler)))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://gateway') as session:
            response = await session.post(BASE, headers=AUTH, content=SlowBody())
        assert response.status_code == 408 and response.json()['outcomeUnknown'] is False
    asyncio.run(run())
    assert calls == []
