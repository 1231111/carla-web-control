# Published aw-hil.scene-document/1 contract. DO NOT EDIT; use tools/publish-contract.py.
"""Source/material binding, stdlib-only published authority guard."""
from hashlib import sha256
import math
from xml.parsers import expat

def _road_material_data(raw,reference):
    def require(ok,message):
        if not ok:raise ValueError(message)
    require(type(raw) is bytes and 0<len(raw)<=2*1024*1024,'道路原件为空或超过2MiB')
    digest=sha256(raw).hexdigest()
    require(reference.get('source')=='opendrive' and reference.get('sourceFileId')==digest==reference.get('fileSha256'), '道路原件与完整引用摘要不符')
    base=reference.get('roadMu');segments=reference.get('segments',[])
    require(type(base) in (int,float) and math.isfinite(base) and .1<=base<=.9 and type(segments) is list,'道路摩擦参数无效')
    parser=expat.ParserCreate();stack=[];roads={};road=None;lane=None;nodes=0
    def number(attrs,key):
        try:value=float(attrs[key])
        except (KeyError,ValueError,TypeError) as exc:raise ValueError('道路材料字段无效：'+key) from exc
        require(math.isfinite(value),'道路材料包含非有限数值');return value
    def start(tag,attrs):
        nonlocal road,lane,nodes
        nodes+=1;require(nodes<=32768 and len(stack)<48,'道路结构超过可处理上限');stack.append(tag)
        if len(stack)==1:require(tag=='OpenDRIVE','道路原件根节点无效')
        elif len(stack)==2 and tag=='road':
            rid=attrs.get('id');length=number(attrs,'length')
            require(type(rid)is str and rid not in roads and 0<length<=100_000,'道路编号或长度无效')
            road={'id':rid,'length':length,'lanes':[],'geometries':0,'sections':0};roads[rid]=road
        elif tag=='geometry' and road is not None:
            require(stack==['OpenDRIVE','road','planView','geometry'], '道路几何未绑定planView')
            require(number(attrs,'length')>0,'道路几何长度无效');road['geometries']+=1
        elif tag=='laneSection' and road is not None:
            require(stack==['OpenDRIVE','road','lanes','laneSection'] and road['sections']==0
                    and number(attrs,'s')==0,'仅支持唯一从零开始的道路车道段');road['sections']+=1
        elif tag=='lane' and road is not None:
            require(len(stack)==6 and stack[:4]==['OpenDRIVE','road','lanes','laneSection']
                    and stack[-2] in ('left','center','right'),'车道结构无效')
            lane={'driving':attrs.get('type')=='driving','materials':[],'id':attrs.get('id')}
            if lane['driving']:road['lanes'].append(lane)
        elif tag=='material' and lane is not None and lane['driving']:
            require(stack[-2]=='lane','材料未绑定车道')
            position,mu=number(attrs,'sOffset'),number(attrs,'friction');rows=lane['materials']
            require((position==0 if not rows else position>rows[-1][0]) and position<road['length'] and .1<=mu<=.9, '道路车道材料起点或摩擦值无效')
            rows.append((position,mu))
    def end(tag):
        nonlocal road,lane
        if tag=='lane':lane=None
        if tag=='road':road=None
        stack.pop()
    def reject(*_):raise ValueError('道路原件禁止DTD或外部实体')
    parser.StartElementHandler=start;parser.EndElementHandler=end;parser.StartDoctypeDeclHandler=reject;parser.EntityDeclHandler=reject
    try:parser.Parse(raw,True)
    except (expat.ExpatError,LookupError) as exc:raise ValueError('道路原件XML无效') from exc
    require(roads and len(roads)<=512 and sum(r['length'] for r in roads.values())<=100_000,'道路集合或总长无效')
    require(any(r['lanes'] for r in roads.values()) and all(r['geometries'] and r['sections'] for r in roads.values()),'道路缺少真实几何、车道分段或可行驶车道')
    for road in roads.values():
        require(len(road['lanes']) <= 64, '道路材料索引的可行驶车道数超过64条上限')
    parts={}
    for segment in segments:
        require(type(segment)is dict and set(segment)=={'roadId','startM','endM','roadMu'},'道路分段字段不完整')
        rid=segment['roadId'];position,end,mu=(segment[k] for k in ('startM','endM','roadMu'))
        require(rid in roads and roads[rid]['lanes'] and all(type(v) in (int,float) and math.isfinite(v) for v in (position,end,mu))
                and 0<=position<end<=roads[rid]['length'] and .1<=mu<=.9,'材料分段范围或道路引用无效')
        prior=parts.setdefault(rid,[]);require(not prior or position>=prior[-1]['endM'],'材料分段重叠或未排序');prior.append(segment)
    for rid,road in roads.items():
        expected={0.:base}
        for segment in parts.get(rid,[]):
            expected[segment['startM']]=segment['roadMu']
            if segment['endM']<road['length']:expected[segment['endM']]=base
        for lane in road['lanes']:require(lane['materials']==list(expected.items()),'道路原件实际摩擦与场景引用不一致')
    return digest,roads,parts

def verify_road_material(raw,reference):
    digest,roads,_parts=_road_material_data(raw,reference)
    return {'sha256':digest,'roads':len(roads),'materialVerified':True}

def build_road_material_index(raw,reference):
    """Derive a bounded immutable projection from the same verified original.

    Road-level intervals apply to all driving lanes of the single supported
    lane section. This says nothing about native contact materials or forces.
    No file, persistent index or second road store is created here.
    """
    digest,roads,parts=_road_material_data(raw,reference)
    output=[]
    for rid,road in sorted(roads.items()):
        if not rid.isascii() or not rid.isdecimal() or str(int(rid))!=rid or not 0<=int(rid)<=2147483647:
            raise ValueError('道路材料索引需要规范非负整数的道路编号')
        lane_ids=[]
        for lane in road['lanes']:
            try:
                value=int(lane['id'])
                if str(value)!=lane['id'] or value==0 or abs(value)>2147483647 or value in lane_ids:
                    raise ValueError()
            except (TypeError,ValueError,OverflowError):
                raise ValueError('道路材料索引需要唯一非零规范整数的可行驶车道编号') from None
            lane_ids.append(value)
        if len(lane_ids)>64:raise ValueError('道路材料索引的可行驶车道数超过64条上限')
        boundaries={0.,road['length']}
        for segment in parts.get(rid,[]):boundaries.update((segment['startM'],segment['endM']))
        stations=sorted(boundaries);intervals=[]
        for start,end in zip(stations,stations[1:]):
            found=[(index,segment) for index,segment in enumerate(reference.get('segments',[]))
                   if segment['roadId']==rid and segment['startM']<=start<segment['endM']]
            if len(found)>1:raise ValueError('道路材料索引分段重叠')
            index,mu=(found[0][0],found[0][1]['roadMu']) if found else (None,reference['roadMu'])
            intervals.append({'startM':start,'endM':end,'roadMu':mu,'segmentIndex':index})
        output.append({'roadId':rid,'lengthM':road['length'],'sectionId':0,
                       'laneIds':sorted(lane_ids),'intervals':intervals})
    return {'schemaVersion':'aw-hil.road-material-index/1','sourceSha256':digest,'roads':output}
