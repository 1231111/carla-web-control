"""Versioned ActorAsset registry in the platform's sole resources collection."""
from __future__ import annotations
import copy
import asyncio
import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Callable
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError
from .actor_asset_files import ActorAssetFileStore, MAX_ASSET_BYTES, SHA_RE, unique
from .authoring_schema_v1 import ActorAsset

ASSET_RESOURCE_TYPE = 'actor-asset'
CONTRACT = 'aw-hil.actor-assets/1'
MAX_JSON_BYTES = 1024 * 1024
BODY_TIMEOUT_SECONDS = 15
USER_RE = re.compile(r'^[A-Za-z0-9_][A-Za-z0-9_.:@-]{0,127}$')
ASSET_ID_RE = re.compile(r'^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$')

class AssetError(Exception):
    def __init__(self, status, message, *, unknown=False, operation=None):
        super().__init__(message); self.status=status; self.unknown=unknown; self.operation=operation

def _now(): return datetime.now(timezone.utc).isoformat()

def validate_asset(value: dict) -> dict:
    try: return ActorAsset.model_validate(value).model_dump(mode='json')
    except ValidationError as exc:
        raise AssetError(422, '资产字段无效：' + '；'.join('.'.join(map(str,e['loc'])) for e in exc.errors()[:20])) from exc

def asset_resource_id(asset_id): return 'actor-asset-' + hashlib.sha256(asset_id.encode('utf-8')).hexdigest()

class ActorAssetRegistry:
    """persist(record,previous) must durably save only, without publishing memory.

    Mutations are synchronous in a single platform worker. Records are copied
    before mutation; memory is published only after the persistence callback.
    """
    def __init__(self, resources: dict, persist: Callable, references: Callable, files: ActorAssetFileStore):
        self.resources,self.persist,self.references,self.files=resources,persist,references,files

    def _rows(self): return [r for r in self.resources.values() if r.get('type') == ASSET_RESOURCE_TYPE]

    def validate_loaded(self):
        """Fail startup validation on corrupt identities/history; never auto-migrate."""
        for key, row in self.resources.items():
            if row.get('type') != ASSET_RESOURCE_TYPE: continue
            if key != row.get('id'): raise AssetError(409, '资产集合键与资源编号不一致')
            self._latest(row.get('assetId'))

    def _latest(self, asset_id):
        if type(asset_id) is not str or not ASSET_ID_RE.fullmatch(asset_id): raise AssetError(400,'资产编号无效')
        rows=[r for r in self._rows() if r.get('assetId') == asset_id]
        if not rows: raise AssetError(404,'未找到资产')
        if len(rows)!=1: raise AssetError(409,'资产权威记录重复，需管理员核对')
        row=rows[0]
        if row.get('id')!=asset_resource_id(asset_id): raise AssetError(409,'资产资源编号无效，禁止自动迁移历史')
        history=row.get('history')
        if (type(row.get('version')) is not int or row['version'] < 1 or type(history) is not list
                or len(history)!=row['version']-1 or row.get('status') not in ('active','retired')):
            raise AssetError(409,'资产版本链无效或历史缺失')
        for index,item in enumerate([row]+history):
            config=validate_asset(item.get('config'))
            if config['assetId']!=asset_id or config['version']!=row['version']-index or item.get('version')!=config['version']:
                raise AssetError(409,'资产版本历史不连续或内容身份不符')
        return row

    def list(self, kind=None):
        output=[]
        for row in self._rows():
            latest=self._latest(row.get('assetId'))
            if kind is None or latest['config']['kind']==kind: output.append(copy.deepcopy(latest))
        return sorted(output,key=lambda row:row['assetId'])

    def get(self, asset_id, version=None):
        latest=self._latest(asset_id)
        if version is None: version=latest['version']
        if type(version) is not int or version<1: raise AssetError(400,'资产版本须为正整数')
        for item in [latest]+latest['history']:
            if item['version']==version:
                return {**copy.deepcopy(latest), 'version':version, 'name':item['config']['name'],
                        'config':copy.deepcopy(item['config']), 'versionNumbers':list(range(1,latest['version']+1))}
        raise AssetError(404,'未找到资产版本')

    def _verify_file(self, asset):
        try: return self.files.read(asset['source']['sha256'])
        except FileNotFoundError as exc: raise AssetError(410,'asset_file_missing：资产原件缺失') from exc
        except RuntimeError as exc: raise AssetError(409,'asset_hash_mismatch：资产原件摘要不一致') from exc
        except ValueError as exc: raise AssetError(422,str(exc)) from exc
        except OSError as exc: raise AssetError(503,'资产文件存储不可用') from exc

    def public(self,row):
        config=copy.deepcopy(row['config']); error=None
        try: self._verify_file(config); available=row['status']=='active'
        except AssetError as exc:
            available=False; error='asset_file_missing' if exc.status==410 else 'asset_hash_mismatch' if exc.status==409 else 'asset_file_invalid'
        if row['status']=='retired': available=False; error='asset_retired'
        digest=config['source']['sha256']; base=f"/api/v1/resources/actor-assets/{config['assetId']}/versions/{config['version']}/files/{digest}"
        return {**config,'resourceId':row['id'],'status':row['status'],'versionNumbers':row.get('versionNumbers',list(range(1,row['version']+1))),
                'available':available,'availabilityError':error,'previewUrl':base,'originalUrl':base}

    def _save(self, record, previous):
        try: self.persist(copy.deepcopy(record),copy.deepcopy(previous))
        except AssetError:
            raise
        except Exception as exc:
            if previous is None: self.resources.pop(record['id'],None)
            else: self.resources[record['id']]=previous
            raise AssetError(503,'资产记录落盘失败，未确认写入') from exc
        self.resources[record['id']]=record
        return copy.deepcopy(record)

    def create(self,value,raw=None):
        asset=validate_asset(value)
        if asset['version']!=1: raise AssetError(422,'新资产必须从版本 1 开始')
        if any(row.get('assetId')==asset['assetId'] for row in self._rows()): raise AssetError(409,'资产编号已存在或已退役，禁止重绑')
        if raw is not None: self.files.write(raw,asset['source']['sha256'])
        self._verify_file(asset)
        now=_now(); record={'id':asset_resource_id(asset['assetId']),'type':ASSET_RESOURCE_TYPE,'assetId':asset['assetId'],
            'version':1,'name':asset['name'],'config':asset,'history':[],'status':'active','createdAt':now,'updatedAt':now}
        return self._save(record,None)

    def update(self,asset_id,value,expected):
        current=self._latest(asset_id)
        if expected is None: raise AssetError(428,'更新资产必须携带 expectedVersion')
        if type(expected) is not int or expected!=current['version']: raise AssetError(412,'资产版本已变化，请重新加载')
        if current['status']!='active': raise AssetError(409,'退役资产禁止更新或重新绑定')
        asset=validate_asset(value)
        if asset['assetId']!=asset_id or asset['version']!=current['version']+1: raise AssetError(422,'资产编号须保持不变，版本须递增一版')
        self._verify_file(asset)
        candidate=copy.deepcopy(current)
        candidate['history']=[{'version':current['version'],'config':copy.deepcopy(current['config']),'updatedAt':current['updatedAt']}]+candidate['history']
        candidate.update(version=asset['version'],name=asset['name'],config=asset,updatedAt=_now())
        return self._save(candidate,current)

    def delete(self,asset_id,expected):
        current=self._latest(asset_id)
        if expected is None: raise AssetError(428,'退役资产必须携带 expectedVersion')
        if type(expected) is not int or expected!=current['version']: raise AssetError(412,'资产版本已变化，请重新加载')
        if current['status']=='retired': raise AssetError(409,'资产已经退役，禁止重复执行')
        if self.references(asset_id): raise AssetError(409,'资产被当前场景、历史版本或任务引用，禁止退役')
        candidate=copy.deepcopy(current); candidate.update(status='retired',retiredAt=_now(),updatedAt=_now())
        self._save(candidate,current); return {'retired':asset_id,'version':current['version']}

    def validate_scene(self,snapshot):
        doc=(((snapshot or {}).get('metadata') or {}).get('authoringDocument') or {}).get('document')
        if not isinstance(doc,dict): return
        for actor in doc.get('actors',[]):
            row=self.get(actor.get('assetId'),actor.get('assetVersion')); config=row['config']
            if row['status']!='active' or config['kind']!=actor.get('kind') or config['blueprintId']!=actor.get('blueprintId'):
                raise AssetError(409,'场景 Actor 资产版本、种类或蓝图不符，或已退役')
            self._verify_file(config)

async def bounded_body(request,limit):
    raw=bytearray()
    try:
        async with asyncio.timeout(BODY_TIMEOUT_SECONDS):
            async for part in request.stream():
                if len(raw)+len(part)>limit: raise AssetError(413,'资产请求超过约定大小')
                raw.extend(part)
    except TimeoutError as exc: raise AssetError(408,'资产请求体接收超时，未开始写入') from exc
    return bytes(raw)

async def json_body(request):
    try:
        value=json.loads(await bounded_body(request,MAX_JSON_BYTES),object_pairs_hook=unique,
                         parse_constant=lambda _:(_ for _ in ()).throw(ValueError('非有限数值')))
        if type(value) is not dict: raise ValueError()
        return value
    except (ValueError,UnicodeError,RecursionError) as exc: raise AssetError(400,'资产 JSON 无效、重复字段或非有限数值') from exc

def create_actor_asset_router(registry,actor=None,audit=None):
    router=APIRouter(prefix='/api/v1/resources/actor-assets')
    def auth(request,action):
        users=request.headers.getlist('x-aw-user'); authorization=request.headers.getlist('authorization')
        if len(users)!=1 or not USER_RE.fullmatch(users[0]) or len(authorization)>1: raise AssetError(401,'资产接口需要唯一且有效的可信用户身份')
        if actor is None: raise AssetError(501,'资产权限服务未接入')
        return actor(request,action)
    def success(data): return {'code':0,'message':'成功','contract':CONTRACT,'data':data}
    def audit_write(who,action,identity,operation):
        try:
            if audit is None: raise RuntimeError('审计服务未接入')
            audit(who,action,ASSET_RESOURCE_TYPE,identity,operation,required=True)
        except Exception as exc: raise AssetError(502,'数据已落盘但审计未确认，请先核对，禁止自动重发',unknown=True,operation=operation) from exc
    async def execute(request,action,asset_id=None,version=None,digest=None):
        committed=False; operation=None
        try:
            who=auth(request,'read' if action in ('list','get','file','unbound-read') else 'delete' if action=='delete' else 'write')
            if action=='list':
                kind=request.query_params.get('kind'); rows=registry.list(kind)
                return success({'assets':[registry.public(row) for row in rows],'total':len(rows)})
            if action=='get':
                if len(request.query_params.getlist('version'))>1: raise AssetError(400,'version 只能声明一次')
                text=request.query_params.get('version')
                if text is not None:
                    if not re.fullmatch(r'[1-9][0-9]{0,9}',text): raise AssetError(400,'资产版本格式无效')
                    version=int(text)
                return success(registry.public(registry.get(asset_id,version)))
            if action in ('file','unbound-read'):
                if action=='file':
                    row=registry.get(asset_id,version)
                    if row['config']['source']['sha256']!=digest: raise AssetError(409,'资产摘要与精确版本不一致')
                try: raw=registry.files.read(digest)
                except FileNotFoundError: raise AssetError(410,'asset_file_missing：资产原件缺失')
                except RuntimeError: raise AssetError(409,'asset_hash_mismatch：资产原件摘要不一致')
                return Response(raw,media_type='model/gltf-binary',headers={'ETag':f'"{digest}"','X-Asset-Sha256':digest,'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})
            if action=='upload':
                expected=request.headers.getlist('x-asset-sha256')
                if len(expected)!=1 or not SHA_RE.fullmatch(expected[0]): raise AssetError(400,'上传必须携带唯一 X-Asset-Sha256')
                raw=await bounded_body(request,MAX_ASSET_BYTES); operation=f'file:{expected[0]}'
                if hashlib.sha256(raw).hexdigest()!=expected[0]: raise AssetError(409,'上传原件与声明摘要不一致')
                registry.files.write(raw,expected[0]); committed=True
                if registry.files.read(expected[0])!=raw: raise AssetError(502,'原件落盘读回不符',unknown=True,operation=operation)
                audit_write(who,'upload',expected[0],operation)
                return success({'sha256':expected[0],'bytes':len(raw),'storageVerified':True})
            if action=='delete':
                if len(request.query_params.getlist('expectedVersion'))>1: raise AssetError(400,'expectedVersion 只能声明一次')
                text=request.query_params.get('expectedVersion')
                if text is not None and not re.fullmatch(r'[1-9][0-9]{0,9}',text): raise AssetError(400,'expectedVersion 格式无效')
                operation=f'retire:{asset_id}@{text}'; result=registry.delete(asset_id,int(text) if text else None); committed=True
                audit_write(who,'retire',asset_id,operation); return success(result)
            body=await json_body(request)
            allowed={'asset'} if action=='create' else {'asset','expectedVersion'}
            if set(body)-allowed or 'asset' not in body or type(body['asset']) is not dict: raise AssetError(422,'资产请求字段无效')
            expected=body.get('expectedVersion')
            if expected is not None and (type(expected) is not int or expected<1): raise AssetError(422,'expectedVersion 须为正整数')
            operation=f"{action}:{body['asset'].get('assetId')}@{body['asset'].get('version')}"
            result=registry.create(body['asset']) if action=='create' else registry.update(asset_id,body['asset'],expected); committed=True
            public=registry.public(registry.get(result['assetId'],result['version']))
            if not public['available']: raise AssetError(502,'资产写后原件未确认',unknown=True,operation=operation)
            audit_write(who,action,result['id'],operation)
            return success({**public,'storageVerified':True})
        except AssetError as exc:
            return JSONResponse(status_code=exc.status,content={'code':exc.status,'message':str(exc),'contract':CONTRACT,'data':None,'outcomeUnknown':exc.unknown,'operation':exc.operation or operation})
        except HTTPException as exc:
            return JSONResponse(status_code=exc.status_code,content={'code':exc.status_code,'message':str(exc.detail),'contract':CONTRACT,'data':None,'outcomeUnknown':committed,'operation':operation})
        except (OSError,ValueError,TypeError,KeyError) as exc:
            status=502 if committed else 503 if isinstance(exc,OSError) else 422
            return JSONResponse(status_code=status,content={'code':status,'message':'资产存储或结构处理失败，请核对原件','contract':CONTRACT,'data':None,'outcomeUnknown':committed,'operation':operation})
    @router.get('')
    async def list_assets(request:Request): return await execute(request,'list')
    @router.post('')
    async def create(request:Request): return await execute(request,'create')
    @router.post('/files')
    async def upload(request:Request): return await execute(request,'upload')
    @router.get('/files/{digest}')
    async def unbound(request:Request,digest:str): return await execute(request,'unbound-read',digest=digest)
    @router.get('/{asset_id}')
    async def get(request:Request,asset_id:str): return await execute(request,'get',asset_id)
    @router.put('/{asset_id}')
    async def update(request:Request,asset_id:str): return await execute(request,'update',asset_id)
    @router.delete('/{asset_id}')
    async def delete(request:Request,asset_id:str): return await execute(request,'delete',asset_id)
    @router.get('/{asset_id}/versions/{version}/files/{digest}')
    async def file(request:Request,asset_id:str,version:int,digest:str): return await execute(request,'file',asset_id,version,digest)
    return router
