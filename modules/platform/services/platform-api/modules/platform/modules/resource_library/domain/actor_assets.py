"""Versioned ActorAsset registry in the platform's sole resources collection."""
from __future__ import annotations
import copy
import asyncio
import hashlib
import json
import re
import uuid
from datetime import datetime, timezone
from typing import Callable
from urllib.parse import quote
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from pydantic import ValidationError
from modules.platform.modules.resource_library.infrastructure.actor_asset_files import ActorAssetFileStore, AssetPublicationUnknown, MAX_ASSET_BYTES, SHA_RE, unique
from modules.platform.modules.scenarios.contracts.authoring_schema_v1 import ActorAsset
from modules.platform.modules.resource_library.infrastructure.actor_asset_bundles import MAX_BUNDLE_BYTES, FIELDS as BUNDLE_FIELDS
from modules.platform.modules.resource_library.domain.actor_asset_frames import derive_frame, same_axes, validate_frame
from modules.platform.modules.resource_library.contracts.dynamics_contract import validate_profile as validate_dynamics_profile
from modules.platform.modules.tasks.api.ports import execution_preflight as _port_tasks_execution_preflight
content_hash = _port_tasks_execution_preflight.content_hash
from modules.platform.modules.resource_library.domain.actor_asset_reviews import SCHEMA as REVIEW_SCHEMA, digest as review_digest, review_context, validate_quality_review, validate_review_submission, validate_engine_binding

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


def validate_carla_content(value,config,binding,quality_review):
    """Verify the existing platform derivative contract and its native receipt."""
    require=lambda ok,msg: (_ for _ in ()).throw(ValueError(msg)) if not ok else None
    require(type(value) is dict and set(value)=={'build','buildEvidenceSha256','native','engineVerified','productionAccepted'},
            'CARLA内容回执字段损坏')
    build=value['build']; pack=build.get('pack') if type(build) is dict else None
    asset_ref=build.get('assetRef') if type(build) is dict else None
    require(type(pack) is dict and type(asset_ref) is dict,'缺少精确资产版本构建回执')
    require(asset_ref.get('assetId')==config['assetId'] and asset_ref.get('version')==config['version']
            and asset_ref.get('sourceSha256')==config['source']['sha256']
            and type(asset_ref.get('packageSha256')) is str and SHA_RE.fullmatch(asset_ref['packageSha256']),
            '构建回执未绑定同一精确ActorAsset和制作包')
    blueprints=pack.get('blueprintIds')
    require(type(blueprints) is list and len(blueprints)==1 and type(blueprints[0]) is str and bool(blueprints[0])
            and (config.get('blueprintId') is None or config['blueprintId']==blueprints[0]),
            '构建包必须包含同一候选资产的唯一真实蓝图，不得替换已声明蓝图')
    require(pack.get('targetCarlaVersion') in {'1.0','1.0.0'}
            and pack.get('targetPlatform')=='Win64' and bool(pack.get('baseRelease'))
            and type(pack.get('manifestSha256')) is str and SHA_RE.fullmatch(pack['manifestSha256'])
            and type(pack.get('archiveSha256')) is str and SHA_RE.fullmatch(pack['archiveSha256']),
            '构建包版本、平台、摘要或精确车型蓝图不符')
    require(type(value['buildEvidenceSha256']) is str and SHA_RE.fullmatch(value['buildEvidenceSha256'])
            and review_digest(build)==value['buildEvidenceSha256']
            and type(value['productionAccepted']) is bool and value['productionAccepted'] is False,
            '构建证据摘要无效或内容被错误标记为生产验收')
    native=value['native']
    if native is None:
        require(value['engineVerified'] is False and binding is None,'未完成原生验收不得有正式引擎绑定')
        return copy.deepcopy(value)
    require(type(native) is dict and value['engineVerified'] is True and value['productionAccepted'] is False,
            '原生内容回执或验收标记无效')
    blueprint = blueprints[0]
    require(native.get('schemaVersion')=='aw-hil.carla-native-qualification/1'
            and native.get('assetRef')==asset_ref and native.get('packSha256')==pack['archiveSha256']
            and native.get('blueprintIds')==blueprints
            and native.get('passed') is True
            and native.get('steps')==['version','mount','blueprints','spawn','control','readback','cleanup']
            and native.get('engineVerified') is True and native.get('productionAccepted') is False,
            '原生内容未通过同一资产、Cook包和完整步骤闭包')
    native_payload={key:item for key,item in native.items() if key not in {'evidenceSha256','engineVerified','productionAccepted'}}
    require(type(native.get('evidenceSha256')) is str and SHA_RE.fullmatch(native['evidenceSha256'])
            and review_digest(native_payload)==native['evidenceSha256'],
            'CARLA原生验收回执摘要不符')
    require(type(quality_review) is dict and quality_review.get('decision')=='approved',
            'CARLA原生绑定还需同一ActorAsset版本的人工质量、坐标和许可审核')
    require(type(binding) is dict and binding=={
        'sourceSha256':config['source']['sha256'],'blueprintId':blueprint,
        'targetCarlaVersion':'1.0','reviewState':'approved','evidenceSha256':native['evidenceSha256']},
        'engine_asset_binding_invalid：原生Actor蓝图绑定与同一Cook和qualification receipt不符')
    return copy.deepcopy(value)


def resolve_vehicle_dynamics(resources, reference, blueprint):
    """Resolve an exact version; never substitute the current car or profile.

    The asset pins the returned digest outside its public authoring document.
    No second configuration or physics writer is created here.
    """
    identity, version = reference['resourceId'], reference['resourceVersion']
    resource = resources.get(identity)
    if (not isinstance(resource, dict) or resource.get('id') != identity
            or resource.get('type') != 'vehicle' or resource.get('status') != 'active'):
        raise AssetError(409, '车辆动力学档案不存在、已退役或资源类型不符')
    history = resource.get('history', [])
    if not isinstance(history, list):
        raise AssetError(409, '车辆动力学档案历史无效')
    candidates = [row for row in [resource, *history] if isinstance(row, dict)
                  and type(row.get('version')) is int and row['version'] == version]
    if len(candidates) != 1:
        raise AssetError(409, '车辆动力学精确版本缺失或重复，禁止用当前版替代')
    config = candidates[0].get('config')
    try:
        profile = validate_dynamics_profile(config, enforce_capability=False)
        digest = content_hash(config)
    except (ValueError, TypeError, KeyError, OverflowError) as exc:
        raise AssetError(409, '车辆动力学档案内容损坏') from exc
    if profile['blueprintId'] != blueprint:
        raise AssetError(409, '车辆动力学档案蓝图与车辆资产蓝图不匹配')
    if candidates[0] is resource:
        declared = ((resource.get('capabilities') or {}).get('nativePhysics') or {}).get('sha256')
        if declared != digest:
            raise AssetError(409, '车辆动力学档案配置与登记摘要不一致')
    return digest


def freeze_vehicle_dynamics(resources, reference, blueprint):
    """Copy an authoritative exact profile for an immutable execution plan."""
    digest = resolve_vehicle_dynamics(resources, reference, blueprint)
    resource = resources[reference['resourceId']]
    selected = next(row for row in [resource, *resource.get('history', [])]
                    if isinstance(row, dict) and type(row.get('version')) is int
                    and row['version'] == reference['resourceVersion'])
    config = copy.deepcopy(selected['config'])
    validate_dynamics_profile(config, enforce_capability=True)
    return {'resourceId': reference['resourceId'], 'resourceVersion': reference['resourceVersion'],
            'configSha256': digest, 'config': config}


def referenced_dynamics_versions(resources, scenarios, scenario_versions, resource_id):
    """All pinned asset and scene versions, including retired/history records."""
    output = []

    def add(reference, kind, identity, name=None):
        if isinstance(reference, dict) and reference.get('resourceId') == resource_id:
            output.append({'type': kind, 'id': identity, 'name': name,
                           'resourceVersion': reference.get('resourceVersion')})

    for resource in resources.values():
        if resource.get('type') != ASSET_RESOURCE_TYPE:
            continue
        for row in [resource, *resource.get('history', [])]:
            config = row.get('config') or {}
            add(config.get('dynamicsProfile'), 'actor-asset', resource.get('assetId'), config.get('name'))

    def scene(snapshot, kind, identity, name):
        document = ((((snapshot or {}).get('metadata') or {}).get('authoringDocument') or {}).get('document') or {})
        for actor in document.get('actors') or []:
            add(actor.get('dynamicsProfile'), kind, identity, name)

    for row in scenarios.values():
        scene(row.get('snapshot'), 'scenario', row.get('id'), row.get('name'))
    for records in scenario_versions.values():
        for row in records:
            scene(row.get('snapshot'), 'scenario-version', row.get('id'), row.get('name'))
    return output

class ActorAssetRegistry:
    """persist(record,previous) must durably save only, without publishing memory.

    Mutations are synchronous in a single platform worker. Records are copied
    before mutation; memory is published only after the persistence callback.
    """
    def __init__(self, resources: dict, persist: Callable, references: Callable, files: ActorAssetFileStore, bundles=None):
        self.resources,self.persist,self.references,self.files=resources,persist,references,files
        self.bundles=bundles

    def _rows(self): return [r for r in self.resources.values() if r.get('type') == ASSET_RESOURCE_TYPE]

    def registered_asset_ids(self):
        # Includes retired records: a custom identity can never become native.
        return {row.get('assetId') for row in self._rows()}

    def _verify_dynamics(self, asset, expected=None, *, pinned=False):
        reference = asset.get('dynamicsProfile')
        if reference is None:
            if expected is not None:
                raise AssetError(409, '车辆资产动力学绑定摘要缺少对应引用')
            return None
        digest = resolve_vehicle_dynamics(self.resources, reference, asset['blueprintId'])
        if pinned and expected != digest:
            raise AssetError(409, '车辆资产绑定的动力学版本内容摘要不一致，禁止替换历史')
        return digest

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
            self._verify_dynamics(config,item.get('dynamicsProfileSha256'),pinned=True)
            bundle=item.get('productionBundle')
            if bundle is not None:
                if (type(bundle) is not dict or set(bundle)!=set(BUNDLE_FIELDS)
                        or any(type(bundle.get(k)) is not str or not SHA_RE.fullmatch(bundle[k]) for k in BUNDLE_FIELDS if k!='bytes')
                        or type(bundle.get('bytes')) is not int or not 0<bundle['bytes']<=MAX_BUNDLE_BYTES
                        or bundle['previewSha256']!=config['source']['sha256']):
                    raise AssetError(409,'资产候选包版本绑定损坏')
            if item.get('frameDeclaration') is not None:
                try: validate_frame(item['frameDeclaration'],config['source']['sha256'])
                except ValueError as exc: raise AssetError(409,'资产坐标版本绑定损坏') from exc
            try:
                if 'carlaContent' in item:
                    validate_carla_content(item['carlaContent'],config,item.get('engineAssetBinding'),item.get('qualityReview'))
                if 'engineAssetBinding' in item:
                    # Only the validated exact immutable derivative may resolve
                    # a previously-null authored blueprint. Config bytes stay fixed.
                    derivative = item.get('carlaContent') or {}
                    native_blueprints = ((derivative.get('native') or {}).get('blueprintIds') or [])
                    validate_engine_binding(item['engineAssetBinding'],config,
                        derived_blueprint=native_blueprints[0] if len(native_blueprints)==1 else None)
                if 'qualityReview' in item:
                    validate_quality_review(item['qualityReview'],{**item,'config':config})
            except (ValueError, TypeError, KeyError) as exc:
                raise AssetError(409,str(exc)) from exc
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
                        'updatedAt':item['updatedAt'],
                        'dynamicsProfileSha256':item.get('dynamicsProfileSha256'),
                        'productionBundle':copy.deepcopy(item.get('productionBundle')),
                        'frameDeclaration':copy.deepcopy(item.get('frameDeclaration')),
                        'engineAssetBinding':copy.deepcopy(item.get('engineAssetBinding')),
                        'qualityReview':copy.deepcopy(item.get('qualityReview')),
                        'carlaContent':copy.deepcopy(item.get('carlaContent')),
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
        bundle=row.get('productionBundle'); extra={}
        bundle_info=None
        if bundle is not None:
            available_bundle=True; bundle_error=None
            try:
                bundle_info=self.bundle_info(config,bundle['sha256'])
                actual={key:bundle_info[key] for key in BUNDLE_FIELDS}
                if actual!=bundle: raise AssetError(409,'候选包摘要索引不符')
            except AssetError as exc:
                available_bundle=False; bundle_error=str(exc); bundle_info=None
            extra['productionBundle']={**copy.deepcopy(bundle),'available':available_bundle,'availabilityError':bundle_error,
                'url':f"/api/v1/resources/actor-assets/{quote(config['assetId'],safe='')}/versions/{config['version']}/bundles/{bundle['sha256']}"}
            if bundle_info is not None and bundle_info.get('bundleContract')=='aw-hil.modeling/1':
                extra['productionBundle']['contract']='aw-hil.modeling/1'
        try:
            declaration=self.frame(config,row.get('frameDeclaration'),bundle_info=bundle_info)
            if declaration is not None: extra['frameDeclaration']=declaration
            extra['placementReady']=available and declaration is not None and (bundle is None or bundle_info is not None)
            extra['frameError']=None if declaration is not None else '模型坐标待审核，请登记新版本声明，不能猜朝向'
        except AssetError as exc:
            extra.update(placementReady=False,frameError=str(exc))
        review=copy.deepcopy(row.get('qualityReview'))
        extra.update(qualityContextSha256=review_context(row),qualityReview=review,
                     formalReviewReady=bool(extra.get('placementReady') and review
                         and review['decision']=='approved' and row.get('engineAssetBinding')
                         and row.get('carlaContent') is not None))
        if row.get('engineAssetBinding') is not None: extra['engineAssetBinding']=copy.deepcopy(row['engineAssetBinding'])
        if row.get('carlaContent') is not None: extra['carlaContent']=copy.deepcopy(row['carlaContent'])
        return {**config,**extra,'resourceId':row['id'],'status':row['status'],
                'versionNumbers':row.get('versionNumbers',list(range(1,row['version']+1))),
                'available':available,'availabilityError':error,'previewUrl':base,'originalUrl':base}

    def bundle_info(self, asset, digest):
        if self.bundles is None: raise AssetError(501,'候选包存储未接入')
        # Plans omit null optional fields while stored packages retain their
        # schema defaults. Compare the same canonical asset representation;
        # never rewrite the package or weaken its geometry/source binding.
        asset = validate_asset(asset)
        try: info=self.bundles.inspect(digest)
        except FileNotFoundError as exc: raise AssetError(410,'候选包原件缺失') from exc
        except RuntimeError as exc: raise AssetError(409,'候选包原件摘要不符') from exc
        except ValueError as exc: raise AssetError(422,str(exc)) from exc
        except OSError as exc: raise AssetError(503,'候选包存储不可用') from exc
        if (info['previewSha256']!=asset['source']['sha256'] or info['kind']!=asset['kind']
                or info['dimensions']!=asset['dimensions'] or info['collision']!=asset['collision']
                or info['license']!=asset['license']):
            raise AssetError(409,'候选包与资产原件、类型、尺寸、碰撞或许可证声明不一致')
        return info

    def bundle(self, asset, digest):
        info=self.bundle_info(asset,digest)
        return {key:info[key] for key in BUNDLE_FIELDS}

    def frame(self,asset,stored=None,*,bundle_info=None,proposed=None,recorder=None):
        digest=asset['source']['sha256']
        try:
            derived=derive_frame(bundle_info,digest) if bundle_info is not None else None
            current=validate_frame(stored,digest) if stored is not None else None
            requested=validate_frame(proposed,digest,recorded=False) if proposed is not None else None
            if derived is not None:
                if any(value is not None and not same_axes(value,derived) for value in (current,requested)):
                    raise ValueError('坐标声明与制作包坐标证据不一致')
                if requested is not None and requested['source']!=derived['source']:
                    raise ValueError('制作包坐标只能引用其权威报告来源')
                result=derived
                if current is not None:
                    result.update({key:current[key] for key in ('recordedBy','recordedAt') if key in current})
            else:
                if requested is not None and requested['source']['method']!='manual-review':
                    raise ValueError('没有完整制作包不能声明Blender审核坐标')
                result=requested or current
                if result is not None and result['source']['method']=='blender-profile' and bundle_info is None:
                    raise ValueError('坐标依据的制作包不可用')
            if result is not None and recorder is not None:
                result={**result,'recordedBy':recorder,'recordedAt':_now()}
            return copy.deepcopy(result)
        except ValueError as exc: raise AssetError(422,str(exc)) from exc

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

    def create(self,value,raw=None,*,bundle_sha=None,frame=None,recorder=None):
        asset=validate_asset(value)
        if asset['assetId'] in {'authoring-access','native-source'} or asset['assetId'].startswith('carla-native-'):
            raise AssetError(422,'资产编号占用原生目录或服务保留路径；自制资产不得使用原生身份')
        if asset['version']!=1: raise AssetError(422,'新资产必须从版本 1 开始')
        if any(row.get('assetId')==asset['assetId'] for row in self._rows()): raise AssetError(409,'资产编号已存在或已退役，禁止重绑')
        dynamics_digest=self._verify_dynamics(asset)
        if raw is not None: self.files.write(raw,asset['source']['sha256'])
        self._verify_file(asset)
        now=_now(); record={'id':asset_resource_id(asset['assetId']),'type':ASSET_RESOURCE_TYPE,'assetId':asset['assetId'],
            'version':1,'name':asset['name'],'config':asset,'history':[],'status':'active','createdAt':now,'updatedAt':now}
        if dynamics_digest is not None: record['dynamicsProfileSha256']=dynamics_digest
        if bundle_sha is not None: record['productionBundle']=self.bundle(asset,bundle_sha)
        info=self.bundle_info(asset,bundle_sha) if bundle_sha is not None else None
        declaration=self.frame(asset,bundle_info=info,proposed=frame,recorder=recorder)
        if declaration is not None: record['frameDeclaration']=declaration
        return self._save(record,None)

    def update(self,asset_id,value,expected,*,bundle_sha=None,frame=None,recorder=None):
        current=self._latest(asset_id)
        if expected is None: raise AssetError(428,'更新资产必须携带 expectedVersion')
        if type(expected) is not int or expected!=current['version']: raise AssetError(412,'资产版本已变化，请重新加载')
        if current['status']!='active': raise AssetError(409,'退役资产禁止更新或重新绑定')
        asset=validate_asset(value)
        if asset['assetId']!=asset_id or asset['version']!=current['version']+1: raise AssetError(422,'资产编号须保持不变，版本须递增一版')
        dynamics_digest=self._verify_dynamics(asset)
        self._verify_file(asset)
        candidate=copy.deepcopy(current)
        candidate['history']=[{'version':current['version'],'config':copy.deepcopy(current['config']),
                               'productionBundle':copy.deepcopy(current.get('productionBundle')),
                               'frameDeclaration':copy.deepcopy(current.get('frameDeclaration')),
                               **{key:copy.deepcopy(current[key]) for key in ('engineAssetBinding','qualityReview','carlaContent') if key in current},
                               **({'dynamicsProfileSha256':current['dynamicsProfileSha256']} if 'dynamicsProfileSha256' in current else {}),
                               'updatedAt':current['updatedAt']}]+candidate['history']
        candidate.update(version=asset['version'],name=asset['name'],config=asset,updatedAt=_now())
        candidate.pop('engineAssetBinding',None)
        candidate.pop('carlaContent',None)
        candidate.pop('qualityReview',None)
        if dynamics_digest is not None: candidate['dynamicsProfileSha256']=dynamics_digest
        else: candidate.pop('dynamicsProfileSha256',None)
        if bundle_sha is not None: candidate['productionBundle']=self.bundle(asset,bundle_sha)
        elif asset['source']['sha256']!=current['config']['source']['sha256']: candidate.pop('productionBundle',None)
        elif current.get('productionBundle') is not None:
            candidate['productionBundle']=self.bundle(asset,current['productionBundle']['sha256'])
        binding=candidate.get('productionBundle')
        info=self.bundle_info(asset,binding['sha256']) if binding is not None else None
        old_frame=current.get('frameDeclaration') if asset['source']['sha256']==current['config']['source']['sha256'] else None
        declaration=self.frame(asset,old_frame,bundle_info=info,proposed=frame,recorder=recorder if frame is not None or old_frame is None else None)
        if declaration is not None: candidate['frameDeclaration']=declaration
        else: candidate.pop('frameDeclaration',None)
        return self._save(candidate,current)

    def review_quality(self,asset_id,version,value,reviewer,*,before_save=None):
        """One immutable human decision per exact version in the sole registry."""
        current=self._latest(asset_id)
        row=self.get(asset_id,version)
        try: request=validate_review_submission(value,row['config']['kind'])
        except ValueError as exc: raise AssetError(422,str(exc)) from exc
        if type(reviewer) is not str or not USER_RE.fullmatch(reviewer):
            raise AssetError(401,'人工质量审核需要权限服务解析的有效审核者')
        if request['expectedLatestVersion']!=current['version']:
            raise AssetError(412,'资产最新版本已变化，请重新核对')
        existing=row.get('qualityReview')
        if existing is not None:
            # A retry is a read-only comparison, never a second approval or audit.
            if (existing['reviewer']==reviewer and existing['contextSha256']==request['expectedContextSha256']
                    and all(existing[key]==request[key] for key in ('decision','checks','reference'))):
                return row,False
            raise AssetError(409,'该精确版本已有不可变审核回执；更改或重新审核须登记新版本')
        if request['expectedContextSha256']!=review_context(row):
            raise AssetError(412,'资产审核上下文已变化，请重新核对原件、配置、坐标、包和动力学')
        if current['status']!='active': raise AssetError(409,'退役资产禁止人工质量审核')
        self._verify_file(row['config'])
        bundle=row.get('productionBundle')
        info=self.bundle_info(row['config'],bundle['sha256']) if bundle is not None else None
        if bundle is not None and {key:info[key] for key in BUNDLE_FIELDS}!=bundle:
            raise AssetError(409,'制作包与审核版本完整描述不一致')
        declaration=self.frame(row['config'],row.get('frameDeclaration'),bundle_info=info)
        if request['decision']=='approved' and declaration is None:
            raise AssetError(409,'缺少精确原件的坐标声明，不能批准人工质量审核')
        receipt={'schemaVersion':REVIEW_SCHEMA,'assetId':asset_id,'version':version,
                 'contextSha256':review_context(row),'sourceSha256':row['config']['source']['sha256'],
                 'bundleSha256':(bundle or {}).get('sha256'),
                 **{key:copy.deepcopy(request[key]) for key in ('decision','checks','reference')},
                 'reviewer':reviewer,'reviewedAt':_now(),'engineVerified':False,'productionAccepted':False}
        receipt['sha256']=review_digest(receipt)
        try: validate_quality_review(receipt,row)
        except ValueError as exc: raise AssetError(409,str(exc)) from exc
        candidate=copy.deepcopy(current)
        selected=next(item for item in [candidate,*candidate['history']] if item['version']==version)
        selected['qualityReview']=receipt
        # The HTTP writer durably audits admission before publishing review.
        # A failed audit cannot leave an approved record that a retry bypasses.
        if before_save is not None: before_save(copy.deepcopy(receipt))
        self._save(candidate,current)
        return self.get(asset_id,version),True

    def require_quality_review(self,row):
        review=row.get('qualityReview')
        if review is None: raise AssetError(409,'quality_review_missing：资产精确版本尚未通过人工质量审核')
        try: validated=validate_quality_review(review,row)
        except ValueError as exc: raise AssetError(409,str(exc)) from exc
        if validated['decision']!='approved':
            raise AssetError(409,'quality_review_rejected：资产精确版本人工质量审核未批准')
        return validated

    def delete(self,asset_id,expected):
        current=self._latest(asset_id)
        if expected is None: raise AssetError(428,'退役资产必须携带 expectedVersion')
        if type(expected) is not int or expected!=current['version']: raise AssetError(412,'资产版本已变化，请重新加载')
        if current['status']=='retired': raise AssetError(409,'资产已经退役，禁止重复执行')
        if self.references(asset_id): raise AssetError(409,'资产被当前场景、历史版本或任务引用，禁止退役')
        candidate=copy.deepcopy(current); candidate.update(status='retired',retiredAt=_now(),updatedAt=_now())
        self._save(candidate,current); return {'retired':asset_id,'version':current['version']}

    def validate_scene(self,snapshot,*,require_frame=False,verify_files=True,native_source=None):
        doc=(((snapshot or {}).get('metadata') or {}).get('authoringDocument') or {}).get('document')
        if not isinstance(doc,dict): return
        actors=doc.get('actors',[])
        from modules.platform.modules.scenarios.contracts.official_scene_contract import is_native_editor_document, validate_native_editor_document, NATIVE_ASSET_PREFIX
        if is_native_editor_document(doc):
            if verify_files and native_source is None:
                raise AssetError(409,'native_source_missing：保存或执行原生编辑场景必须由服务器重新读取完整CARLA目录')
            try:
                from modules.platform.modules.scenarios.api.ports import authoring_document_v1
                # Offline readability still requires the exact server envelope
                # and its compatibility projection, never just a plausible ID.
                authoring_document_v1.read_document(snapshot)
                refs=validate_native_editor_document(doc,native_source if verify_files else None,
                    custom_asset_ids=self.registered_asset_ids())
            except ValueError as exc: raise AssetError(409,str(exc)) from exc
            if verify_files:
                for actor in refs['nativeActors']:
                    if actor.get('dynamicsProfile') is not None:
                        resolve_vehicle_dynamics(self.resources, actor['dynamicsProfile'], actor['blueprintId'])
            actors=refs['customActors']
        elif any(str(actor.get('assetId','')).startswith(NATIVE_ASSET_PREFIX) for actor in actors):
            raise AssetError(409,'native_editor_provenance：原生引用必须绑定显式原生编辑来源及完整目录摘要')
        for actor in actors:
            if not verify_files and actor.get('dynamicsProfile') is None and actor.get('assetDigest') is None:
                # Existing metadata-only reads did not require asset files or a
                # present legacy registry row. Add only the new binding check.
                resource=self.resources.get(asset_resource_id(actor.get('assetId',''))) or {}
                candidates=[resource,*resource.get('history',[])]
                declared=next((item.get('config',{}).get('dynamicsProfile') for item in candidates
                               if item.get('version')==actor.get('assetVersion')),None)
                if declared is None: continue
            row=self.get(actor.get('assetId'),actor.get('assetVersion')); config=row['config']
            if row['status']!='active' or config['kind']!=actor.get('kind') or config['blueprintId']!=actor.get('blueprintId'):
                raise AssetError(409,'场景 Actor 资产版本、种类或蓝图不符，或已退役')
            if actor.get('dynamicsProfile')!=config.get('dynamicsProfile'):
                raise AssetError(409,'场景车辆动力学引用必须与所用资产精确版本的默认档案一致')
            if actor.get('assetDigest') is not None and actor['assetDigest']!=config['source']['sha256']:
                raise AssetError(409,'场景参与者锁定的原件摘要与平台精确资产版本不一致')
            if verify_files: self._verify_file(config)
            if verify_files and row.get('productionBundle') is not None:
                self.bundle(config,row['productionBundle']['sha256'])
            if require_frame:
                info=self.bundle_info(config,row['productionBundle']['sha256']) if row.get('productionBundle') else None
                if self.frame(config,row.get('frameDeclaration'),bundle_info=info) is None:
                    raise AssetError(409,'场景资产缺少已绑定原件的坐标声明，禁止猜模型朝向')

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

def create_actor_asset_router(registry,actor=None,audit=None,gateway=None):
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
            who=auth(request,'read' if action in ('list','get','file','unbound-read','bundle-read','bundle-file','native-source') else 'delete' if action=='delete' else 'write')
            if action=='native-source':
                from modules.platform.modules.scenarios.api.official import current_native_source
                from modules.platform.modules.scenarios.contracts.official_scene_contract import native_asset_catalog
                if gateway is None: raise AssetError(503,'原生目录网关未接入')
                if request.query_params: raise AssetError(400,'原生目录不接受客户端世界或来源覆盖')
                data=await run_in_threadpool(native_asset_catalog,await current_native_source(gateway))
                if registry.registered_asset_ids().intersection(row['assetId'] for row in data['assets']):
                    raise AssetError(409,'native_asset_collision：已有自制资产占用原生精确身份，请管理员核对；禁止重绑')
                return success(data)
            if action=='authoring-access':
                return success({'canAuthor':True})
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
            if action in ('bundle-read','bundle-file','bundle-upload'):
                if registry.bundles is None: raise AssetError(501,'候选包存储未接入')
                if action=='bundle-upload':
                    hashes=request.headers.getlist('x-asset-sha256')
                    if len(hashes)!=1 or not SHA_RE.fullmatch(hashes[0]): raise AssetError(400,'候选包上传需要唯一 X-Asset-Sha256')
                    raw=await bounded_body(request,MAX_BUNDLE_BYTES); operation='bundle:'+hashes[0]
                    registry.bundles.write(raw,hashes[0]); committed=True
                    if registry.bundles.read(hashes[0])!=raw: raise AssetError(502,'候选包落盘读回不符',unknown=True,operation=operation)
                    audit_write(who,'upload-bundle',hashes[0],operation)
                    return success({'sha256':hashes[0],'bytes':len(raw),'storageVerified':True})
                if action=='bundle-file':
                    row=registry.get(asset_id,version); binding=row.get('productionBundle')
                    if not binding or binding['sha256']!=digest: raise AssetError(409,'候选包与精确资产版本不符')
                try: raw=registry.bundles.read(digest)
                except FileNotFoundError: raise AssetError(410,'候选包原件缺失')
                except RuntimeError: raise AssetError(409,'候选包原件摘要不符')
                return Response(raw,media_type='application/zip',headers={'ETag':f'"{digest}"','X-Asset-Sha256':digest,
                    'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})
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
            if action=='quality-review':
                operation=f'quality-review:{asset_id}@{version}'
                reviewer=who.get('id') if type(who) is dict else None
                def admit_review(receipt):
                    try:
                        if audit is None: raise RuntimeError('审计服务未接入')
                        detail=f"{operation};context={receipt['contextSha256']};receipt={receipt['sha256']};decision={receipt['decision']}"
                        audit(who,'quality-review-admit',ASSET_RESOURCE_TYPE,asset_id,detail,required=True)
                    except Exception as exc:
                        raise AssetError(503,'人工质量审核准入审计未确认，资产审核未写入',operation=operation) from exc
                result,changed=registry.review_quality(asset_id,version,body,reviewer,before_save=admit_review)
                committed=changed
                public=registry.public(registry.get(asset_id,version))
                if not public['available'] or (public.get('productionBundle') is not None and not public['productionBundle']['available']):
                    raise AssetError(502,'人工审核后原件或制作包读回未确认',unknown=changed,operation=operation)
                return success({**public,'storageVerified':True})
            allowed={'asset','bundleSha256','frameDeclaration'} if action=='create' else {'asset','expectedVersion','bundleSha256','frameDeclaration'}
            if set(body)-allowed or 'asset' not in body or type(body['asset']) is not dict: raise AssetError(422,'资产请求字段无效')
            expected=body.get('expectedVersion')
            bundle_sha=body.get('bundleSha256')
            frame=body.get('frameDeclaration')
            if 'frameDeclaration' in body and type(frame) is not dict: raise AssetError(422,'frameDeclaration须为明确的坐标声明对象')
            if 'bundleSha256' in body and (type(bundle_sha) is not str or not SHA_RE.fullmatch(bundle_sha)):
                raise AssetError(422,'bundleSha256 须为完整摘要')
            if expected is not None and (type(expected) is not int or expected<1): raise AssetError(422,'expectedVersion 须为正整数')
            operation=f"{action}:{body['asset'].get('assetId')}@{body['asset'].get('version')}"
            recorder=who.get('id') if type(who) is dict else None
            result=registry.create(body['asset'],bundle_sha=bundle_sha,frame=frame,recorder=recorder) if action=='create' else registry.update(asset_id,body['asset'],expected,bundle_sha=bundle_sha,frame=frame,recorder=recorder); committed=True
            public=registry.public(registry.get(result['assetId'],result['version']))
            if not public['available'] or (public.get('productionBundle') is not None and not public['productionBundle']['available']):
                raise AssetError(502,'资产写后原件或候选包未确认',unknown=True,operation=operation)
            audit_write(who,action,result['id'],operation)
            return success({**public,'storageVerified':True})
        except AssetError as exc:
            return JSONResponse(status_code=exc.status,content={'code':exc.status,'message':str(exc),'contract':CONTRACT,'data':None,'outcomeUnknown':exc.unknown,'operation':exc.operation or operation})
        except AssetPublicationUnknown as exc:
            return JSONResponse(status_code=502,content={'code':502,'message':'资产原件已发布但最终回读或清理未确认，请按摘要核对，禁止自动重发',
                'contract':CONTRACT,'data':None,'outcomeUnknown':True,'operation':operation or exc.digest})
        except HTTPException as exc:
            return JSONResponse(status_code=exc.status_code,content={'code':exc.status_code,'message':str(exc.detail),'contract':CONTRACT,'data':None,'outcomeUnknown':committed,'operation':operation})
        except (OSError,ValueError,TypeError,KeyError) as exc:
            status=502 if committed else 503 if isinstance(exc,OSError) else 422
            return JSONResponse(status_code=status,content={'code':status,'message':'资产存储或结构处理失败，请核对原件','contract':CONTRACT,'data':None,'outcomeUnknown':committed,'operation':operation})
    @router.get('')
    async def list_assets(request:Request): return await execute(request,'list')
    @router.get('/authoring-access')
    async def authoring_access(request:Request): return await execute(request,'authoring-access')
    @router.get('/native-source')
    async def native_source(request:Request): return await execute(request,'native-source')
    @router.post('')
    async def create(request:Request): return await execute(request,'create')
    @router.post('/files')
    async def upload(request:Request): return await execute(request,'upload')
    @router.post('/bundles')
    async def upload_bundle(request:Request): return await execute(request,'bundle-upload')
    @router.get('/bundles/{digest}')
    async def read_bundle(request:Request,digest:str): return await execute(request,'bundle-read',digest=digest)
    @router.get('/files/{digest}')
    async def unbound(request:Request,digest:str): return await execute(request,'unbound-read',digest=digest)
    @router.get('/{asset_id}')
    async def get(request:Request,asset_id:str): return await execute(request,'get',asset_id)
    @router.put('/{asset_id}')
    async def update(request:Request,asset_id:str): return await execute(request,'update',asset_id)
    @router.delete('/{asset_id}')
    async def delete(request:Request,asset_id:str): return await execute(request,'delete',asset_id)
    @router.post('/{asset_id}/versions/{version}/quality-review')
    async def quality_review(request:Request,asset_id:str,version:int): return await execute(request,'quality-review',asset_id,version)
    @router.get('/{asset_id}/versions/{version}/files/{digest}')
    async def file(request:Request,asset_id:str,version:int,digest:str): return await execute(request,'file',asset_id,version,digest)
    @router.get('/{asset_id}/versions/{version}/bundles/{digest}')
    async def bundle_file(request:Request,asset_id:str,version:int,digest:str): return await execute(request,'bundle-file',asset_id,version,digest)
    return router
