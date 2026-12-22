"""Bounded authenticated ActorAsset gateway; no retries or second registry."""
from __future__ import annotations
import asyncio
import hashlib
import json
import math
import re
from urllib.parse import quote
import httpx
from fastapi import APIRouter,Request
from fastapi.responses import JSONResponse,Response
from pydantic import ValidationError
from .schemas import ActorAsset
from .asset_frames import validate_frame

CONTRACT='aw-hil.actor-assets/1'
BASE='/api/v1/resources/actor-assets'
MAX_JSON=1024*1024
MAX_FILE=16*1024*1024
MAX_BUNDLE=64*1024*1024
ID=re.compile(r'^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$')
USER=re.compile(r'^[A-Za-z0-9_][A-Za-z0-9_.:@-]{0,127}$')
SHA=re.compile(r'^[0-9a-f]{64}$')

class Failure(Exception):
    def __init__(self,status,message):super().__init__(message);self.status=status

def unique(pairs):
    value={}
    for k,v in pairs:
        if k in value:raise ValueError('重复字段')
        value[k]=v
    return value

async def request_bytes(request,limit):
    value=bytearray()
    async for part in request.stream():
        if len(value)+len(part)>limit:raise Failure(413,'资产请求超过约定大小')
        value.extend(part)
    return bytes(value)

async def response_bytes(response,limit):
    if response.headers.get('content-encoding','identity').lower()!='identity':raise Failure(502,'资产服务返回了非约定压缩字节流')
    value=bytearray()
    async for part in response.aiter_bytes():
        if len(value)+len(part)>limit:raise Failure(502,'资产服务回执超过约定大小')
        value.extend(part)
    return bytes(value)

def create_asset_router(platform_url:str,timeout:float,transport):
    if not math.isfinite(timeout) or timeout<=0:raise ValueError('资产调用超时须为有限正数')
    router=APIRouter(prefix='/api/v1/scene-editor/assets')
    async def proxy(request,path='',*,file=False,upload=False,bundle=False):
        writing=False;operation=None;value=None
        try:
            parts=path.lstrip('/').split('/') if path else []
            if any(part in ('.','..') or not ID.fullmatch(part) for part in parts):raise Failure(400,'资产路径编号无效')
            if file and (not parts or not SHA.fullmatch(parts[-1])):raise Failure(400,'资产摘要路径无效')
            users=request.headers.getlist('x-aw-user');auth=request.headers.getlist('authorization')
            if len(users)!=1 or not USER.fullmatch(users[0]) or len(auth)>1:raise Failure(401,'资产接口需要唯一且有效的主平台登录身份')
            headers={'X-AW-User':users[0],'Accept-Encoding':'identity'}
            if auth:headers['Authorization']=auth[0]
            if request.method in ('POST','PUT'):
                headers['Content-Type']=('application/zip' if bundle else 'model/gltf-binary') if upload else 'application/json'
            if upload:
                hashes=request.headers.getlist('x-asset-sha256')
                if len(hashes)!=1 or not SHA.fullmatch(hashes[0]):raise Failure(400,'上传必须携带唯一 X-Asset-Sha256')
                headers['X-Asset-Sha256']=hashes[0];operation=('bundle:' if bundle else 'file:')+hashes[0]
            try:
                async with asyncio.timeout(timeout):raw=await request_bytes(request,(MAX_BUNDLE if bundle else MAX_FILE) if upload else MAX_JSON)
            except TimeoutError:raise Failure(408,'资产请求体接收超时，未开始转发')
            if upload and hashlib.sha256(raw).hexdigest()!=headers['X-Asset-Sha256']:raise Failure(409,'上传原件与声明摘要不一致')
            if raw and not upload:
                try:
                    value=json.loads(raw,object_pairs_hook=unique,parse_constant=lambda _:(_ for _ in ()).throw(ValueError('非有限数字')))
                    if type(value)is not dict:raise ValueError()
                except (ValueError,UnicodeError,RecursionError):raise Failure(400,'资产JSON无效、重复字段或非有限数字')
                asset=value.get('asset')
                if request.method in ('POST','PUT') and isinstance(asset,dict):operation=f"{request.method.lower()}:{asset.get('assetId')}@{asset.get('version')}"
            if request.method=='DELETE':operation=f"retire:{path.lstrip('/')}@{request.query_params.get('expectedVersion')}"
            async with httpx.AsyncClient(base_url=platform_url,timeout=timeout,transport=transport(),follow_redirects=False)as client:
                async with asyncio.timeout(timeout):
                    writing=request.method in ('POST','PUT','DELETE')
                    async with client.stream(request.method,BASE+path,params=list(request.query_params.multi_items()),content=raw or None,headers=headers)as upstream:
                        status=upstream.status_code
                        content=await response_bytes(upstream,(MAX_BUNDLE if bundle else MAX_FILE) if file and status==200 else MAX_JSON)
                        mime=upstream.headers.get('content-type','')
                        if file and status==200:
                            expected_mime='application/zip' if bundle else 'model/gltf-binary'
                            if mime.split(';')[0]!=expected_mime:raise Failure(502,'资产文件回执类型无效')
                            digest=path.rsplit('/',1)[-1]
                            if not SHA.fullmatch(digest)or hashlib.sha256(content).hexdigest()!=digest or upstream.headers.get('etag')!=f'"{digest}"':raise Failure(502,'资产文件读回字节或摘要不一致')
                            return Response(content,media_type=expected_mime,headers={'ETag':f'"{digest}"','X-Asset-Sha256':digest,'X-Content-Type-Options':'nosniff','Cache-Control':'no-store'})
                        if mime.split(';')[0]!='application/json':raise Failure(502,'资产服务回执类型无效')
                        try:payload=json.loads(content,object_pairs_hook=unique,parse_constant=lambda _:(_ for _ in ()).throw(ValueError('非有限数字')))
                        except(ValueError,UnicodeError,RecursionError):raise Failure(502,'资产回执JSON无效')
                        if type(payload)is not dict or payload.get('contract')!=CONTRACT or type(payload.get('code'))is not int:raise Failure(502,'资产服务契约回执不符')
                        if not 200<=status<300:
                            if payload['code']!=status:raise Failure(502,'资产错误分类与HTTP回执不一致')
                            if writing:
                                if 400<=status<500 and payload.get('outcomeUnknown')is False:writing=False
                                else:raise Failure(502,'资产服务未确认写入结果')
                            return JSONResponse(status_code=status,content=payload)
                        if payload['code']!=0 or not isinstance(payload.get('data'),dict):raise Failure(502,'资产服务成功回执不完整')
                        data=payload['data']
                        listing=request.method=='GET'and path==''
                        document=not upload and request.method in ('GET','POST','PUT')and not listing
                        rows=data.get('assets')if listing else[data]if document else[]
                        if not isinstance(rows,list):raise Failure(502,'资产列表回执无效')
                        if listing and (type(data.get('total'))is not int or data['total']!=len(rows)):raise Failure(502,'资产列表数量回执无效')
                        if upload and (data.get('sha256')!=headers['X-Asset-Sha256']or data.get('bytes')!=len(raw)or data.get('storageVerified')is not True):raise Failure(502,'资产原件落盘回执无效')
                        if request.method=='DELETE' and(data.get('retired')!=path.lstrip('/')or type(data.get('version'))is not int or str(data['version'])!=request.query_params.get('expectedVersion')):raise Failure(502,'资产退役回执无效')
                        for row in rows:
                            if not isinstance(row,dict):raise Failure(502,'资产文档回执无效')
                            try:canonical=ActorAsset.model_validate({k:row.get(k)for k in ActorAsset.model_fields}).model_dump(mode='json')
                            except ValidationError:raise Failure(502,'资产字段回执不完整或无效')
                            aid,version=row.get('assetId'),row.get('version');source=row.get('source')
                            if not isinstance(source,dict):raise Failure(502,'资产来源回执无效')
                            digest=source.get('sha256')
                            if not isinstance(aid,str)or not ID.fullmatch(aid)or type(version)is not int or version<1 or not isinstance(digest,str)or not SHA.fullmatch(digest):raise Failure(502,'资产身份回执无效')
                            versions=row.get('versionNumbers');state=row.get('status');available=row.get('available')
                            if type(versions)is not list or not versions or any(type(v)is not int for v in versions)or versions!=list(range(1,len(versions)+1))or version not in versions or state not in ('active','retired')or type(available)is not bool or(state=='retired'and available):raise Failure(502,'资产状态或版本目录回执无效')
                            if available and row.get('availabilityError')is not None:raise Failure(502,'资产可用性回执矛盾')
                            if document and request.method=='GET':
                                if aid!=path.lstrip('/')or(request.query_params.get('version')is not None and str(version)!=request.query_params['version']):raise Failure(502,'资产详情身份或版本回执不符')
                            if request.method in ('POST','PUT'):
                                try:submitted=ActorAsset.model_validate(value.get('asset')).model_dump(mode='json')
                                except(ValidationError,AttributeError):raise Failure(502,'资产提交文档无效')
                                if canonical!=submitted or row.get('storageVerified')is not True or not available:raise Failure(502,'资产写入读回与提交文档不一致')
                            bound=f'/api/v1/scene-editor/assets/{aid}/versions/{version}/files/{digest}'
                            row['previewUrl']=row['originalUrl']=bound
                            declaration=row.get('frameDeclaration')
                            if declaration is not None:
                                try:row['frameDeclaration']=validate_frame(declaration,digest)
                                except ValueError:raise Failure(502,'资产坐标声明与精确版本不一致')
                            package=row.get('productionBundle')
                            if package is not None:
                                fields=('sha256','previewSha256','fbxSha256','manifestSha256','profileSha256','sourceSha256')
                                if (type(package)is not dict or any(type(package.get(k))is not str or not SHA.fullmatch(package[k]) for k in fields)
                                        or type(package.get('bytes'))is not int or not 0<package['bytes']<=MAX_BUNDLE
                                        or package['previewSha256']!=digest or type(package.get('available'))is not bool
                                        or(package['available']and package.get('availabilityError')is not None)):
                                    raise Failure(502,'资产候选包回执不完整或与预览原件不符')
                                package['url']=f"/api/v1/scene-editor/assets/{quote(aid,safe='')}/versions/{version}/bundles/{package['sha256']}"
                            if request.method in ('POST','PUT') and value.get('bundleSha256') is not None:
                                if not package or package['sha256']!=value['bundleSha256'] or package['available']is not True:
                                    raise Failure(502,'资产候选包绑定未确认')
                            if request.method in ('POST','PUT') and value.get('frameDeclaration') is not None:
                                try:submitted_frame=validate_frame(value['frameDeclaration'],digest,recorded=False)
                                except ValueError:raise Failure(502,'坐标提交文档无效')
                                returned_frame={key:item for key,item in (row.get('frameDeclaration') or {}).items() if key not in ('recordedBy','recordedAt')}
                                if returned_frame!=submitted_frame:raise Failure(502,'资产坐标写后读回与目标不符')
                        return JSONResponse(status_code=status,content=payload)
        except Failure as exc:status,message=exc.status,str(exc)
        except(httpx.HTTPError,TimeoutError):status,message=502,'资产服务不可达或请求超时'
        except(Exception):status,message=502,'资产服务回执处理失败'
        unknown=writing
        if unknown:status=502;message='写入结果未知，请核对主平台，禁止自动重发。'+message
        return JSONResponse(status_code=status,content={'code':status,'message':message,'contract':CONTRACT,'data':None,'outcomeUnknown':unknown,'operation':operation})
    @router.get('')
    async def listing(request:Request):return await proxy(request)
    @router.post('')
    async def create(request:Request):return await proxy(request)
    @router.post('/files')
    async def upload(request:Request):return await proxy(request,'/files',upload=True)
    @router.post('/bundles')
    async def upload_bundle(request:Request):return await proxy(request,'/bundles',upload=True,bundle=True)
    @router.get('/bundles/{digest}')
    async def read_bundle(request:Request,digest:str):return await proxy(request,'/bundles/'+digest,file=True,bundle=True)
    @router.get('/files/{digest}')
    async def unbound(request:Request,digest:str):return await proxy(request,'/files/'+digest,file=True)
    @router.get('/{asset_id}')
    async def get(request:Request,asset_id:str):return await proxy(request,'/'+asset_id)
    @router.put('/{asset_id}')
    async def update(request:Request,asset_id:str):return await proxy(request,'/'+asset_id)
    @router.delete('/{asset_id}')
    async def delete(request:Request,asset_id:str):return await proxy(request,'/'+asset_id)
    @router.get('/{asset_id}/versions/{version}/files/{digest}')
    async def file(request:Request,asset_id:str,version:int,digest:str):return await proxy(request,f'/{asset_id}/versions/{version}/files/{digest}',file=True)
    @router.get('/{asset_id}/versions/{version}/bundles/{digest}')
    async def bundle_file(request:Request,asset_id:str,version:int,digest:str):return await proxy(request,f'/{asset_id}/versions/{version}/bundles/{digest}',file=True,bundle=True)
    return router
