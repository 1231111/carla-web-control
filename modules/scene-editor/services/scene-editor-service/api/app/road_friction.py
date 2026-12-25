"""Read actual lane materials and derive a new immutable surface-only original."""
from __future__ import annotations
from hashlib import sha256
import io
from lxml import etree as ET
from .roadgen_geometry import number, require
from .roadgen_validate import inspect_xodr, parse, read_roads, friction_profiles
from .schemas import RoadReference
from .schemas import FrictionSegment

def actual_surface(raw):
    # Validate all geometry/topology/material profiles before deriving anything.
    validation,preview=inspect_xodr(raw)
    root=parse(raw);roads=read_roads(root);profiles={}
    for rid,road in roads.items():
        for lane in road.lanes.values():
            if lane.kind=='driving':
                profile=[(number(m,'sOffset'),number(m,'friction')) for m in lane.node.findall('material')]
                require(profile and profile[0][0]==0,'可行驶车道缺少明确起始摩擦')
                require(rid not in profiles or profiles[rid]==profile,'同一道路车道摩擦不一致')
                profiles[rid]=profile
    require(profiles,'道路不含可行驶车道')
    # No default is invented. Use the first actual material on the first road
    # and encode the actual intervals explicitly. Redundant equal-valued
    # material boundaries must not be silently discarded on load.
    first=next(iter(profiles));base=profiles[first][0][1];segments=[]
    for rid,profile in profiles.items():
        for index,(start,mu) in enumerate(profile):
            end=profile[index+1][0] if index+1<len(profile) else roads[rid].length
            segments.append({'roadId':rid,'startM':start,'endM':end,'roadMu':mu})
    digest=sha256(raw).hexdigest()
    reference=RoadReference(source='opendrive',sourceFileId=digest,fileSha256=digest,roadMu=base,segments=segments)
    inspect_xodr(raw,reference)
    return reference,validation,preview

def derive_surface(raw,reference,road_mu,segments):
    inspect_xodr(raw,reference)
    candidate=reference.model_copy(update={'roadMu':road_mu,'segments':segments})
    candidate=RoadReference.model_validate(candidate.model_dump(mode='json'))
    preserved=ET.parse(io.BytesIO(raw),ET.XMLParser(resolve_entities=False,load_dtd=False,no_network=True,
        encoding='utf-8',remove_comments=False,remove_pis=False,huge_tree=False))
    root=preserved.getroot();roads=read_roads(root);profiles=friction_profiles(roads,candidate.roadMu,candidate.segments)
    def without_material(node):
        value=ET.fromstring(ET.tostring(node))
        for material in value.findall('.//lane/material'):material.getparent().remove(material)
        return ET.tostring(value,method='c14n')
    original_geometry=without_material(root)
    updated_segments=[]
    for rid,road in roads.items():
        driving=[lane for lane in road.lanes.values() if lane.kind=='driving']
        requested=profiles[rid]
        breakpoints=sorted({point for point,_ in requested}|{number(m,'sOffset') for lane in driving for m in lane.node.findall('material')})
        effective=[(point,next(mu for start,mu in reversed(requested) if start<=point)) for point in breakpoints]
        for index,(point,mu) in enumerate(effective):
            end=effective[index+1][0] if index+1<len(effective) else road.length
            updated_segments.append(FrictionSegment(roadId=rid,startM=point,endM=end,roadMu=mu))
        for lane in road.lanes.values():
            if lane.kind!='driving':continue
            previous=lane.node.findall('material')
            originals=[(number(material,'sOffset'),dict(material.attrib)) for material in previous]
            insert=next((index for index,child in enumerate(lane.node) if child.tag=='material'),len(lane.node))
            for element in previous:lane.node.remove(element)
            for index,(start,mu) in enumerate(effective):
                attributes=next(attrs.copy() for position,attrs in reversed(originals) if position<=start)
                attributes.update(sOffset=format(start,'.17g'),friction=format(mu,'.17g'))
                lane.node.insert(insert+index,ET.Element('material',**attributes))
    require(without_material(root)==original_geometry,'材料派生改变了道路几何或非材料数据')
    derived=ET.tostring(preserved,encoding='utf-8',xml_declaration=True)
    digest=sha256(derived).hexdigest()
    candidate=RoadReference.model_validate(candidate.model_copy(update={'sourceFileId':digest,'fileSha256':digest,'segments':updated_segments}).model_dump(mode='json'))
    validation,preview=inspect_xodr(derived,candidate)
    return derived,candidate,validation,preview
