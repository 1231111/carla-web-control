"""Surface changes create a new source and preserve all geometry and topology."""
from copy import deepcopy
from hashlib import sha256
import json
from lxml import etree as ET
import httpx
import pytest
from app.road_friction import actual_surface,derive_surface
from app.schemas import FrictionSegment,RoadReference
from test_road_routes import RAW,ROAD,DIGEST,USER,URL,SOURCE,client

def geometry(raw):
    root=ET.fromstring(raw)
    for node in root.findall('.//lane/material'):node.getparent().remove(node)
    return ET.tostring(root,method='c14n')

def test_actual_materials_are_read_not_defaulted_and_missing_material_is_rejected():
    raw=RAW.replace(b'friction="0.8"',b'friction="0.35"')
    reference,validation,preview=actual_surface(raw)
    assert reference.roadMu==.35 and reference.fileSha256==sha256(raw).hexdigest()
    assert validation['passed'] and preview['roads']
    with pytest.raises(ValueError):actual_surface(raw.replace(b'<material sOffset="0" friction="0.35"/>',b''))

def test_derived_surface_has_new_hash_exact_segments_and_identical_nonmaterial_data():
    reference=RoadReference.model_validate(ROAD)
    segments=[FrictionSegment(roadId='0',startM=20,endM=40,roadMu=.2)]
    original=bytes(RAW)
    raw,road,validation,_=derive_surface(RAW,reference,.5,segments)
    assert RAW==original and road.fileSha256!=DIGEST and road.roadMu==.5
    assert [(s.startM,s.endM,s.roadMu) for s in road.segments]==[(0,20,.5),(20,40,.2),(40,120,.5)]
    assert geometry(RAW)==geometry(raw) and validation['passed']
    restored,_,_=actual_surface(raw)
    assert restored.roadMu==.5
    assert any(s.startM==20 and s.endM==40 and s.roadMu==.2 for s in restored.segments)

def test_redundant_but_explicit_material_boundaries_survive_surface_extraction():
    raw=RAW.replace(b'<material sOffset="0" friction="0.8"/>',
                    b'<material sOffset="0" friction="0.8"/><material sOffset="20" friction="0.8"/>')
    reference,validation,_=actual_surface(raw)
    assert validation['passed'] and [(s.startM,s.endM,s.roadMu) for s in reference.segments]==[(0,20,.8),(20,120,.8)]

def test_only_friction_changes_while_surface_roughness_and_their_boundaries_are_preserved():
    raw=RAW.replace(b'<material sOffset="0" friction="0.8"/>',
        b'<material sOffset="0" friction="0.8" surface="asphalt" roughness="0.03"/><material sOffset="20" friction="0.8" surface="concrete" roughness="0.07"/>')
    reference,_,_=actual_surface(raw)
    derived,road,_,_=derive_surface(raw,reference,.4,[])
    root=ET.fromstring(derived)
    for lane in root.findall('.//lane[@type="driving"]'):
        assert [(m.get('sOffset'),float(m.get('friction')),m.get('surface'),m.get('roughness')) for m in lane.findall('material')]==[
            ('0',.4,'asphalt','0.03'),('20',.4,'concrete','0.07')]
    assert [(s.startM,s.endM,s.roadMu) for s in road.segments]==[(0,20,.4),(20,120,.4)]
    assert b'friction="0.8"' in raw and geometry(raw)==geometry(derived)

def test_material_derivation_preserves_comments_processing_instructions_and_source_bytes():
    source=RAW.replace(b'<OpenDRIVE>',b'<?authoring proof="source"?><OpenDRIVE><!--road license and attribution-->')
    reference,_,_=actual_surface(source)
    derived,_,_,_=derive_surface(source,reference,.4,[])
    assert b'<?authoring proof="source"?>' in derived
    assert b'<!--road license and attribution-->' in derived
    assert source!=derived and b'friction="0.8"' in source

@pytest.mark.parametrize('segments',[
    [FrictionSegment(roadId='99',startM=0,endM=1,roadMu=.3)],
    [FrictionSegment(roadId='0',startM=10,endM=121,roadMu=.3)],
    [FrictionSegment(roadId='0',startM=10,endM=30,roadMu=.3),FrictionSegment(roadId='0',startM=20,endM=40,roadMu=.4)]])
def test_invalid_surface_does_not_produce_an_original(segments):
    with pytest.raises(ValueError):derive_surface(RAW,RoadReference.model_validate(ROAD),.5,segments)

def test_http_list_load_and_derive_store_then_exact_byte_readback():
    records={DIGEST:RAW};calls=[]
    def upstream(request):
        calls.append((request.method,request.url.path))
        if request.method=='GET' and request.url.path==SOURCE:
            return httpx.Response(200,json={'code':0,'data':{'files':[{'id':DIGEST,'format':'OpenDRIVE','fileName':'原道路.xodr','bytes':len(RAW)}]}})
        if request.method=='GET':return httpx.Response(200,content=records[request.url.path.split('/')[-2]])
        assert request.headers['x-aw-user']==USER['X-AW-User']
        raw=request.content;digest=sha256(raw).hexdigest();records[digest]=raw
        return httpx.Response(200,json={'code':0,'data':{'id':digest,'format':'OpenDRIVE','revision':'1.6','bytes':len(raw)}})
    with client(upstream) as api:
        assert api.get(URL+'/library').json()['data']['roads'][0]['sha256']==DIGEST
        loaded=api.get(URL+'/bound/'+DIGEST).json()['data']
        assert loaded['road']['roadMu']==.8 and loaded['storageVerified']
        response=api.post(URL+'/derive-friction',headers=USER,json={'road':ROAD,'roadMu':.4,'segments':[]})
        assert response.status_code==200,response.text
        data=response.json()['data'];new=data['road']['fileSha256']
        assert new!=DIGEST and data['storageVerified'] and data['preview']['roads']
        assert records[DIGEST]==RAW and geometry(records[new])==geometry(RAW)
        assert calls[-2:]==[('POST',SOURCE),('GET',SOURCE+'/'+new+'/original')]

def test_http_wrong_hash_and_lost_receipt_fail_without_retry():
    with client(lambda _:httpx.Response(200,content=RAW+b'changed')) as api:
        assert api.get(URL+'/bound/'+DIGEST).status_code==409
    calls=[]
    def broken(request):
        calls.append(request.method)
        if request.method=='GET':return httpx.Response(200,content=RAW)
        raise httpx.ReadTimeout('lost after publish',request=request)
    with client(broken) as api:
        response=api.post(URL+'/derive-friction',headers=USER,json={'road':ROAD,'roadMu':.4,'segments':[]})
        assert response.status_code==502 and response.json()['outcomeUnknown']
    assert calls==['GET','POST']
