"""Bounded modeling integration with the platform's sole identity and asset stores.

No account, asset registry or execution authority is maintained here. A request
which may have reached a platform writer is never retried automatically.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import inspect
import re
import io
import zipfile
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx

IDENTITY_CONTRACT = "aw-hil.scene-editor-session/1"
ASSET_CONTRACT = "aw-hil.actor-assets/1"
MAX_JSON = 5 * 1024 * 1024
MAX_FILE = 128 * 1024 * 1024
USER = re.compile(r"[A-Za-z0-9_.@-]{1,128}")
PROOF = re.compile(r"Bearer [A-Za-z0-9_-]{1,128}")
ID = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}")


class PlatformFailure(Exception):
    def __init__(self, status, message, *, outcome_unknown=False, operation_id=None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.outcome_unknown = outcome_unknown
        self.operation_id = operation_id


def _unique(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("duplicate field")
    return value


def _json(raw):
    return json.loads(raw, object_pairs_hook=_unique,
        parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite value")))


def _headers(headers):
    def values(name):
        if hasattr(headers, "getlist"):
            return headers.getlist(name)
        if isinstance(headers, dict):
            return [value for key, value in headers.items() if key.lower() == name]
        return [value for key, value in headers if key.lower() == name]
    users, proofs = values("x-aw-user"), values("authorization")
    if (len(users) != 1 or len(proofs) != 1 or not isinstance(users[0], str)
            or not USER.fullmatch(users[0]) or not isinstance(proofs[0], str) or not PROOF.fullmatch(proofs[0])):
        raise PlatformFailure(401, "建模操作需要唯一且有效的主平台用户及凭据")
    return {"X-AW-User": users[0], "Authorization": proofs[0], "Accept-Encoding": "identity"}


class ModelingPlatform:
    def __init__(self, platform_url, timeout=15, transport=None):
        endpoint = urlsplit(platform_url)
        if (endpoint.scheme not in ("http", "https") or not endpoint.hostname or endpoint.username
                or endpoint.password or endpoint.path not in ("", "/") or endpoint.query or endpoint.fragment
                or not math.isfinite(timeout) or timeout <= 0):
            raise ValueError("Modeling platform requires a fixed HTTPS or loopback HTTP origin and finite deadline")
        self.platform_url, self.timeout, self.transport = platform_url.rstrip("/"), timeout, transport

    async def request(self, headers, method, path, *, payload=None, raw=None, mime=None,
                      limit=MAX_JSON, writing=False, operation_id=None, extra_headers=None, params=None):
        outgoing = _headers(headers)
        if mime:
            outgoing["Content-Type"] = mime
        if extra_headers:
            outgoing.update(extra_headers)
        if not path.startswith("/api/v1/") or "?" in path or "#" in path:
            raise PlatformFailure(400, "平台接口路径不在建模契约范围")
        sent = False
        try:
            transport = self.transport() if callable(self.transport) else self.transport
            async with httpx.AsyncClient(base_url=self.platform_url, transport=transport,
                    timeout=self.timeout, trust_env=False, follow_redirects=False) as client:
                async with asyncio.timeout(self.timeout):
                    sent = writing
                    async with client.stream(method, path, headers=outgoing, json=payload, content=raw, params=params) as response:
                        buffer = bytearray()
                        if response.headers.get("content-encoding", "identity").lower() != "identity":
                            raise ValueError("unexpected encoding")
                        async for part in response.aiter_bytes():
                            if len(buffer) + len(part) > limit:
                                raise ValueError("response too large")
                            buffer.extend(part)
                        if not 200 <= response.status_code < 300:
                            body = _json(buffer)
                            if writing and isinstance(body, dict) and body.get("outcomeUnknown") is False:
                                sent = False
                            status = response.status_code if 400 <= response.status_code < 500 else 503
                            raise PlatformFailure(status,
                                "主平台拒绝建模身份或权限" if status in (401, 403) else
                                "主平台接口未部署或目标不存在" if status == 404 else
                                "主平台未确认建模请求，请按操作号核对结果",
                                outcome_unknown=sent, operation_id=operation_id)
                        return bytes(buffer), dict(response.headers)
        except PlatformFailure:
            raise
        except Exception:
            raise PlatformFailure(502 if sent else 503,
                "主平台写入结果未知，请先只读对账，禁止重发" if sent else "主平台服务不可达或回执无效，未开始建模写入",
                outcome_unknown=sent, operation_id=operation_id) from None

    async def json_request(self, headers, method, path, *, contract=None, **options):
        writing = options.get("writing", False)
        operation = options.get("operation_id")
        raw, response_headers = await self.request(headers, method, path, **options)
        try:
            value = _json(raw)
            if (response_headers.get("content-type", "").split(";")[0] != "application/json"
                    or not isinstance(value, dict) or type(value.get("code")) is not int or value["code"] != 0
                    or contract is not None and value.get("contract") != contract
                    or not isinstance(value.get("data"), dict)):
                raise ValueError()
            return value["data"]
        except Exception:
            raise PlatformFailure(502, "主平台建模回执契约无效",
                outcome_unknown=writing, operation_id=operation) from None

    async def verify(self, headers, action="read"):
        endpoint=urlsplit(self.platform_url)
        if endpoint.scheme=='http' and endpoint.hostname not in ('127.0.0.1','localhost','::1'):
            raise PlatformFailure(503,'跨机建模身份核验需要HTTPS主平台地址，未发送用户凭据')
        outgoing = _headers(headers)
        actor = await self.json_request(outgoing, "POST", "/api/v1/scene-editor/identity/verify",
                                        contract=IDENTITY_CONTRACT, limit=8192)
        if (set(actor) != {"userId", "name", "role"} or actor["userId"] != outgoing["X-AW-User"]
                or not isinstance(actor["name"], str) or actor["role"] not in ("operator", "viewer")):
            raise PlatformFailure(502, "主平台建模身份回执不一致")
        if action not in ("read", "write", "review", "publish", "bind"):
            raise PlatformFailure(400, "建模操作权限类型无效")
        if action != "read" and actor["role"] != "operator":
            raise PlatformFailure(403, "当前主平台身份只允许读取建模内容")
        return actor

    async def publish(self, headers, *, draft, root: Path, operation_id, checkpoint=None):
        """Publish the exact approved delivery into the sole ActorAsset registry."""
        await self.verify(headers, "publish")
        from .schemas import ActorAsset
        try:
            root = Path(root)
            if root.is_symlink():
                raise ValueError()
            receipt = _json((root / 'delivery.json').read_bytes())
            manifest = _json((root / 'manifest.json').read_bytes())
            package_path=root/'package.zip'
            if package_path.is_symlink() or not 0<package_path.stat().st_size<=256*1024*1024:
                raise ValueError()
            package = package_path.read_bytes()
            def sha(raw): return hashlib.sha256(raw).hexdigest()
            claimed = receipt['deliverySha256']
            check = {key:value for key,value in receipt.items() if key != 'deliverySha256'}
            if (sha(json.dumps(check,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()) != claimed
                    or (draft.get('review') or {}).get('deliverySha256') != claimed
                    or receipt['packageSha256'] != sha(package) or not 0<len(package)<=256*1024*1024
                    or manifest['modelId'] != draft['modelId'] or manifest['version'] != 1):
                raise ValueError()
            with zipfile.ZipFile(io.BytesIO(package)) as archive:
                if (set(archive.namelist())!=set(receipt['files']) or len(archive.namelist())!=len(receipt['files'])
                        or sum(entry.file_size for entry in archive.infolist())>256*1024*1024):
                    raise ValueError()
                members={name:archive.read(name) for name in archive.namelist()}
            if {name:sha(content) for name,content in members.items()} != receipt['files']:
                raise ValueError()
            if members['manifest.json'] != (root/'manifest.json').read_bytes():
                raise ValueError()
            report=_json(members['report.json']);license=manifest['license']
            if license.get('verified') is not True:
                raise PlatformFailure(422,'来源许可尚未确认，请先完成许可审核')
            dims=report['dimensions'];low=report['collisionBounds']['min'];high=report['collisionBounds']['max']
            if (manifest.get('units')!='meter' or manifest.get('forwardAxis')!='+X' or manifest.get('upAxis')!='+Z'
                    or len(dims)!=3 or len(low)!=3 or len(high)!=3):
                raise ValueError()
            kind={'person':'pedestrian','vehicle':'vehicle','traffic-light':'traffic-light','building':'obstacle','obstacle':'obstacle'}[draft['type']]
            source=sha(members['model.glb']);bundle=sha(package)
            asset={'schemaVersion':'aw-hil.actor-asset/1','assetId':draft['modelId'],'version':1,
                'kind':kind,'blueprintId':None,'name':draft['name'],
                'dimensions':dict(zip(('lengthM','widthM','heightM'),dims)),
                'collision':{'shape':'box','dimensions':dict(zip(('lengthM','widthM','heightM'),[b-a for a,b in zip(low,high)])),
                    'center':dict(zip(('x','y','z'),[(a+b)/2 for a,b in zip(low,high)]))},
                'license':{'name':license['id'],'reference':license['source']},
                'source':{'fileName':'model.glb','sha256':source,'origin':f"modeling:{draft['modelId']}@1;package-sha256:{bundle}",
                    'tool':'Blender modeling workbench','toolVersion':str(manifest.get('blenderVersion') or 'unrecorded')},
                'physics':[]}
            if kind=='vehicle':
                asset['physics']=[{'key':key,'unit':unit,'source':'建模设计候选，原生物理未接入','effect':'unavailable',
                    'reason':'候选尚未映射引擎蓝图，参数未应用'} for key,unit in (
                    ('wheelWidthM','m'),('corneringStiffness','N/rad'),('springRate','N/m'),('suspensionDampingRatio','1'))]
            asset=ActorAsset.model_validate(asset).model_dump(mode='json')
            frame={'schemaVersion':'aw-hil.actor-frame/1','glbSha256':source,'unit':'m','handedness':'right',
                'glb':{'forward':[1,0,0],'left':[0,0,-1],'up':[0,1,0],'origin':[0,0,0]},
                'collision':{'forward':[1,0,0],'left':[0,1,0],'up':[0,0,1],'origin':[0,0,0]},
                'source':{'method':'manual-review','reference':f"sha256:{bundle}#manifest.json;review:{claimed}",
                    'evidenceSha256':bundle},'engineVerified':False}
        except PlatformFailure:
            raise
        except Exception:
            raise PlatformFailure(422,'批准交付包的成员、摘要、实际碰撞几何或坐标不完整，未开始平台发布') from None

        base='/api/v1/resources/actor-assets'
        if checkpoint is not None:
            prepared={'phase':'PREPARED','assetRef':{'assetId':asset['assetId'],'version':1,'assetVersion':1,
                'sourceSha256':source,'packageSha256':bundle,
                'assetSha256':hashlib.sha256(json.dumps(asset,ensure_ascii=True,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()}}
            recorded=checkpoint(prepared)
            if inspect.isawaitable(recorded):await recorded
        async def original(path, expected, content, mime):
            result=await self.json_request(headers,'POST',base+path,raw=content,mime=mime,
                extra_headers={'X-Asset-Sha256':expected},contract=ASSET_CONTRACT,writing=True,operation_id=operation_id)
            if result.get('sha256')!=expected or result.get('bytes')!=len(content) or result.get('storageVerified') is not True:
                raise PlatformFailure(502,'平台原件落盘回执不一致',outcome_unknown=True,operation_id=operation_id)
            back, _=await self.request(headers,'GET',base+path+'/'+expected,limit=256*1024*1024)
            if back!=content:
                raise PlatformFailure(502,'平台原件独立读回字节不一致',outcome_unknown=True,operation_id=operation_id)
        # A previous ambiguous publication may already exist. Read it first;
        # never overwrite an occupied identity or repeat a completed create.
        aid=quote(asset['assetId'],safe='')
        try:
            row=await self.json_request(headers,'GET',base+'/'+aid,contract=ASSET_CONTRACT)
            exists=True
        except PlatformFailure as exc:
            if exc.status!=404:raise
            row=None;exists=False
        if not exists:
            await original('/files',source,members['model.glb'],'model/gltf-binary')
            await original('/bundles',bundle,package,'application/zip')
            row=await self.json_request(headers,'POST',base,payload={'asset':asset,'bundleSha256':bundle,'frameDeclaration':frame},
                contract=ASSET_CONTRACT,writing=True,operation_id=operation_id)
        elif ({key:row.get(key) for key in asset}!=asset or row.get('productionBundle',{}).get('sha256')!=bundle):
            raise PlatformFailure(409,'平台已存在不同资产内容，禁止覆盖或重绑模型身份',operation_id=operation_id)
        back=await self.json_request(headers,'GET',base+'/'+aid,params={'version':'1'},contract=ASSET_CONTRACT)
        return await self._publication_receipt(headers, asset, bundle, members['model.glb'], back, operation_id)

    async def _publication_receipt(self, headers, asset, bundle, original, row, operation_id):
        from .schemas import ActorAsset
        try:
            canonical=ActorAsset.model_validate({key:row.get(key) for key in ActorAsset.model_fields}).model_dump(mode='json')
            if (canonical!=asset or row.get('available') is not True or row.get('status')!='active'
                    or row.get('productionBundle',{}).get('sha256')!=bundle
                    or row['productionBundle'].get('available') is not True):
                raise ValueError()
            aid=quote(asset['assetId'],safe='');digest=asset['source']['sha256']
            glb,_=await self.request(headers,'GET',f'/api/v1/resources/actor-assets/{aid}/versions/1/files/{digest}',limit=MAX_FILE)
            package,_=await self.request(headers,'GET',f'/api/v1/resources/actor-assets/{aid}/versions/1/bundles/{bundle}',limit=256*1024*1024)
            if glb!=original or hashlib.sha256(package).hexdigest()!=bundle:raise ValueError()
            return {'assetId':asset['assetId'],'assetVersion':1,'resourceId':row['resourceId'],
                'version':1,
                'sourceSha256':digest,'packageSha256':bundle,'platformStored':True,
                'assetSha256':hashlib.sha256(json.dumps(asset,ensure_ascii=True,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest(),
                'blueprintId':None,'engineVerified':False,'productionAccepted':False,'formalReady':False}
        except PlatformFailure:
            raise
        except Exception:
            raise PlatformFailure(502,'平台资产独立读回与批准交付包不一致，请保留操作号核对',outcome_unknown=True,operation_id=operation_id) from None

    async def read_asset(self, headers, reference):
        """Only GETs after identity proof; verify source, bundle and metadata together."""
        await self.verify(headers,'read')
        from .schemas import ActorAsset
        try:
            aid=reference['assetId'];version=reference.get('version',reference.get('assetVersion'))
            if not ID.fullmatch(aid) or type(version)is not int or version<1:raise ValueError()
            row=await self.json_request(headers,'GET','/api/v1/resources/actor-assets/'+quote(aid,safe=''),
                params={'version':str(version)},contract=ASSET_CONTRACT)
            asset=ActorAsset.model_validate({key:row.get(key) for key in ActorAsset.model_fields}).model_dump(mode='json')
            if (asset['assetId']!=aid or asset['version']!=version or row.get('available') is not True
                    or asset['source']['sha256']!=reference['sourceSha256']
                    or row.get('productionBundle',{}).get('sha256')!=reference['packageSha256']
                    or row['productionBundle'].get('available') is not True):raise ValueError()
            source=asset['source']['sha256'];bundle=reference['packageSha256']
            glb,_=await self.request(headers,'GET',f'/api/v1/resources/actor-assets/{quote(aid,safe="")}/versions/{version}/files/{source}',limit=MAX_FILE)
            package,_=await self.request(headers,'GET',f'/api/v1/resources/actor-assets/{quote(aid,safe="")}/versions/{version}/bundles/{bundle}',limit=256*1024*1024)
            if hashlib.sha256(glb).hexdigest()!=source or hashlib.sha256(package).hexdigest()!=bundle:raise ValueError()
            with zipfile.ZipFile(io.BytesIO(package)) as archive:
                if sum(entry.file_size for entry in archive.infolist())>256*1024*1024:raise ValueError()
                manifest=_json(archive.read('manifest.json'));report=_json(archive.read('report.json'))
                if archive.read('model.glb')!=glb or manifest['modelId']!=aid or manifest['version']!=version:raise ValueError()
                license=manifest['license'];dims=report['dimensions'];low=report['collisionBounds']['min'];high=report['collisionBounds']['max']
                if (license.get('verified') is not True or asset['license']!={'name':license['id'],'reference':license['source']}
                        or asset['dimensions']!=dict(zip(('lengthM','widthM','heightM'),dims))
                        or asset['collision']['dimensions']!=dict(zip(('lengthM','widthM','heightM'),[b-a for a,b in zip(low,high)]))):
                    raise ValueError()
                if asset['kind']=='vehicle' and _json(archive.read('dynamics.json'))!=manifest.get('dynamicsSnapshot'):
                    raise ValueError()
            digest=hashlib.sha256(json.dumps(asset,ensure_ascii=True,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
            if reference.get('assetSha256') is not None and digest!=reference['assetSha256']:raise ValueError()
            return {**reference,'version':version,'assetVersion':version,'resourceId':row['resourceId'],'assetSha256':digest,
                'asset':row,'packageManifest':manifest,'dynamicsSnapshot':manifest.get('dynamicsSnapshot'),
                'platformStored':True,'engineVerified':False,'productionAccepted':False,'formalReady':False}
        except PlatformFailure:raise
        except Exception:
            raise PlatformFailure(409,'权威建模资产的精确版本、许可、动力学或原件摘要不符，禁止用当前版本替代') from None

    async def bind(self, headers, *, reference, data, operation_id, checkpoint=None, state=None, reconcile_only=False):
        """Conditionally change an existing scene actor and an optional draft task.

        The caller persists checkpoints in its existing operation ledger. A
        partial or ambiguous write never triggers rollback or an automatic retry.
        """
        await self.verify(headers,'bind')
        from .schemas import ActorAsset, SceneDocument
        from .documents import canonical_sha256, scenario_fields
        allowed={'scenarioId','actorId','expectedDocumentSha256','taskId','expectedTaskUpdatedAt'}
        if (type(data)is not dict or set(data)-allowed or not {'scenarioId','actorId','expectedDocumentSha256'}<=set(data)
                or not operation_id or type(data['scenarioId'])is not str or not ID.fullmatch(data['scenarioId'])
                or type(data['actorId'])is not str or not ID.fullmatch(data['actorId'])
                or not re.fullmatch(r'[0-9a-f]{64}',str(data['expectedDocumentSha256']))):
            raise PlatformFailure(422,'绑定需要真实场景、既有Actor、基线文档摘要和稳定操作号')
        if data.get('taskId') and (not ID.fullmatch(data['taskId']) or not data.get('expectedTaskUpdatedAt')):
            raise PlatformFailure(422,'绑定任务必须选择已有草稿任务并提供expectedTaskUpdatedAt')
        if checkpoint is None:
            raise PlatformFailure(501,'绑定操作持久化相位未接入，未开始写入')
        phase=dict(state or {})
        async def record(name, **values):
            phase.update(phase=name,operationId=operation_id,**values)
            result=checkpoint(dict(phase))
            if inspect.isawaitable(result):await result
        def partial(error):
            failure=PlatformFailure(error.status,str(error),outcome_unknown=True,operation_id=operation_id)
            failure.phase=phase.get('phase');failure.receipt=dict(phase)
            return failure
        sid=quote(data['scenarioId'],safe='');aid=quote(reference['assetId'],safe='')
        scene=await self.json_request(headers,'GET','/api/v1/scenarios/'+sid)
        task=await self.json_request(headers,'GET','/api/v1/test-tasks/'+quote(data['taskId'],safe='')) if data.get('taskId') else None
        if reconcile_only:
            version_id=phase.get('scenarioVersionId')
            task_receipt=(task or {}).get('modelingCandidateBinding') or {}
            if task and task_receipt.get('operationId')==operation_id:
                version_id=task.get('scenarioVersionId')
            if version_id and (not task or task_receipt.get('operationId')==operation_id
                    and task_receipt.get('assetId')==reference['assetId']
                    and task_receipt.get('assetVersion')==reference.get('version',reference.get('assetVersion'))
                    and task_receipt.get('executable') is False):
                published=await self.json_request(headers,'GET',f'/api/v1/scenarios/{sid}/versions/{quote(version_id,safe="")}')
                actual=(((published.get('snapshot')or{}).get('metadata')or{}).get('authoringDocument')or{}).get('sha256')
                if actual==phase.get('targetDocumentSha256'):
                    return {**phase,'phase':'SUCCEEDED','scenarioVersionId':version_id,
                        **({'taskUpdatedAt':task['updatedAt']} if task else {}),'partial':False,'executable':False,
                        'engineVerified':False,'productionAccepted':False,'outcomeUnknown':False}
            return {'operationId':operation_id,'phase':phase.get('phase','UNCONFIRMED'),'partial':True,
                'scenarioId':data['scenarioId'],'observedDocumentSha256':(((scene.get('snapshot')or{}).get('metadata')or{}).get('authoringDocument')or{}).get('sha256'),
                'taskId':data.get('taskId'),'task':task,'receipt':phase,'executable':False,'outcomeUnknown':True}
        if phase:
            raise PlatformFailure(409,'原绑定已有相位记录，请按原操作号只读对账，禁止重发',outcome_unknown=True,operation_id=operation_id)
        try:
            row=await self.json_request(headers,'GET','/api/v1/resources/actor-assets/'+aid,
                params={'version':str(reference.get('version',reference.get('assetVersion')))},contract=ASSET_CONTRACT)
            asset=ActorAsset.model_validate({key:row.get(key) for key in ActorAsset.model_fields})
            if (row.get('available') is not True or row.get('placementReady') is not True or row.get('status')!='active'
                    or asset.source.sha256!=reference['sourceSha256']
                    or row.get('productionBundle',{}).get('sha256')!=reference['packageSha256']):
                raise ValueError()
            envelope=scene['snapshot']['metadata']['authoringDocument']
            if envelope['sha256']!=data['expectedDocumentSha256']:
                raise PlatformFailure(409,'场景已改变，原内容保留，请重新读回后绑定')
            document=SceneDocument.model_validate(envelope['document'])
            actors=[actor for actor in document.actors if actor.id==data['actorId']]
            if len(actors)!=1 or actors[0].kind!=asset.kind:
                raise PlatformFailure(409,'只能绑定既有且种类相同的Actor，不能隐式新增或改变对象类型')
            actor=actors[0];actor.assetId=asset.assetId;actor.assetVersion=asset.version
            actor.blueprintId=asset.blueprintId;actor.dynamicsProfile=asset.dynamicsProfile
            if actor.assetDigest is not None or document.script is not None:
                actor.assetDigest=asset.source.sha256
            document=SceneDocument.model_validate(document.model_dump(mode='json',exclude_none=True))
            wanted=canonical_sha256(document)
            if task:
                if (task.get('status')!='draft' or task.get('runIds') or task.get('runSnapshotHashes')
                        or task.get('updatedAt')!=data['expectedTaskUpdatedAt']):
                    raise PlatformFailure(409,'任务必须是未执行且未改变的草稿，旧任务禁止改写')
                if scene.get('projectId') not in (None,task.get('projectId')):
                    raise PlatformFailure(409,'场景与任务项目归属不一致')
        except PlatformFailure:raise
        except Exception:
            raise PlatformFailure(409,'平台资产、场景文档或精确版本不完整，未开始绑定') from None
        await record('PRECHECKED',scenarioId=data['scenarioId'],actorId=data['actorId'],taskId=data.get('taskId'),
            expectedDocumentSha256=data['expectedDocumentSha256'],targetDocumentSha256=wanted,
            previousVersionId=scene.get('currentVersionId'),assetRef=reference)
        try:
            await record('SCENE_UPDATE_SENT')
            await self.json_request(headers,'PUT','/api/v1/scenarios/'+sid,
                payload=scenario_fields(document,data['scenarioId']),extra_headers={'If-Match':'"'+data['expectedDocumentSha256']+'"'},
                writing=True,operation_id=operation_id)
            back=await self.json_request(headers,'GET','/api/v1/scenarios/'+sid)
            if back['snapshot']['metadata']['authoringDocument']['sha256']!=wanted:
                raise PlatformFailure(502,'场景绑定写后独立读回不一致')
            await record('SCENE_UPDATED')
            await record('SCENE_PUBLISH_SENT')
            version=await self.json_request(headers,'POST',f'/api/v1/scenarios/{sid}/versions',
                extra_headers={'If-Match':'"'+wanted+'"'},writing=True,operation_id=operation_id)
            version_id=version['versionRecord']['id']
            version_back=await self.json_request(headers,'GET',f'/api/v1/scenarios/{sid}/versions/{quote(version_id,safe="")}')
            if version_back['snapshot']['metadata']['authoringDocument']['sha256']!=wanted:
                raise PlatformFailure(502,'场景发布版本独立读回不一致')
            await record('SCENE_PUBLISHED',scenarioVersionId=version_id)
            if task:
                await record('TASK_BIND_SENT')
                snapshot=version_back['snapshot']
                snapshot_hash=hashlib.sha256(json.dumps(snapshot,ensure_ascii=True,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
                await self.json_request(headers,'POST',f'/api/v1/test-tasks/{quote(data["taskId"],safe="")}/modeling-binding',
                    payload={'scenarioVersionId':version_id,'expectedUpdatedAt':data['expectedTaskUpdatedAt'],
                        'assetId':asset.assetId,'assetVersion':asset.version,'expectedSceneHash':snapshot_hash,'operationId':operation_id},
                    writing=True,operation_id=operation_id)
                task_back=await self.json_request(headers,'GET','/api/v1/test-tasks/'+quote(data['taskId'],safe=''))
                if (task_back.get('scenarioVersionId')!=version_id
                        or task_back.get('modelingCandidateBinding',{}).get('executable') is not False
                        or task_back.get('modelingCandidateBinding',{}).get('operationId')!=operation_id):
                    raise PlatformFailure(502,'任务冻结独立读回不一致')
                await record('TASK_BOUND',taskUpdatedAt=task_back['updatedAt'])
            await record('SUCCEEDED')
            return {**phase,'partial':False,'executable':False,'engineVerified':False,'productionAccepted':False,'outcomeUnknown':False}
        except PlatformFailure as exc:
            raise partial(exc) from None
        except Exception:
            raise partial(PlatformFailure(502,'绑定部分完成或回执未知，请按原操作号核对实际相位')) from None
