"""Draft-only modeling references in the existing platform task store.

Pending assets can be organized in a task, but never become an execution plan.
Run admission still builds the strict native authoring plan independently.
"""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
import re

from fastapi import APIRouter, HTTPException, Request
from modules.platform.modules.tasks.api.modeling_candidates import candidate_command

from modules.platform.modules.system.api.ports import run_access as _port_system_run_access
authenticate = _port_system_run_access.authenticate
from modules.platform.modules.tasks.api.ports import execution_preflight as _port_tasks_execution_preflight
content_hash = _port_tasks_execution_preflight.content_hash
from modules.platform.modules.scenarios.api.ports import authoring_document_v1 as _port_scenarios_authoring_document_v1
read_document = _port_scenarios_authoring_document_v1.read_document
from modules.platform.modules.resource_library.domain.actor_asset_frames import validate_frame
from modules.platform.modules.resource_library.domain.actor_assets import bounded_body, unique

CONTRACT='aw-hil.modeling-task-binding/1'


def freeze_candidates(binding, registry):
    snapshot=binding['snapshot'];document=read_document(snapshot)
    assets=[];seen=set();pending=False
    registry.validate_scene(snapshot,require_frame=True,verify_files=True)
    for actor in document.actors:
        key=(actor.assetId,actor.assetVersion)
        if key in seen:continue
        seen.add(key);row=registry.get(*key);config=row['config']
        raw=registry.files.read(config['source']['sha256'])
        if sha256(raw).hexdigest()!=config['source']['sha256']:
            raise ValueError('建模任务原件摘要不符')
        frame=validate_frame(row.get('frameDeclaration'),config['source']['sha256'])
        bundle=row.get('productionBundle');info=registry.bundle_info(config,bundle['sha256']) if bundle else None
        unmapped=not config.get('blueprintId')
        if unmapped and (not info or info.get('bundleContract')!='aw-hil.modeling/1'):
            raise ValueError('未映射任务只接受平台已核验的完整建模交付包')
        pending=pending or unmapped
        assets.append({'assetId':key[0],'version':key[1],'config':deepcopy(config),'configSha256':content_hash(config),
            'sourceSha256':config['source']['sha256'],'productionBundle':deepcopy(bundle),
            'frameDeclaration':frame,'engineAssetBinding':deepcopy(row.get('engineAssetBinding')),
            'qualityReview':deepcopy(row.get('qualityReview'))})
    if not pending:
        raise ValueError('草稿建模冻结仅适用于明确尚未映射蓝图的候选')
    return {'schemaVersion':'aw-hil.pending-modeling-inputs/1','executable':False,
        'reason':'engine_blueprint_missing','scene':deepcopy(binding),'assets':assets,
        'engineVerified':False,'productionAccepted':False}


def create_modeling_binding_router(provider):
    router=APIRouter()

    @router.post('/api/v1/test-tasks/{task_id}/modeling-binding')
    async def bind(request:Request,task_id:str):
        platform=provider()
        actor=authenticate(request.headers,platform.users)
        if actor['role']!='operator':raise HTTPException(403,'建模任务绑定需要编辑权限')
        try:
            body=json.loads(await bounded_body(request,16384),object_pairs_hook=unique,
                parse_constant=lambda _:(_ for _ in ()).throw(ValueError()))
        except (ValueError,UnicodeError,RecursionError):
            raise HTTPException(422,'建模任务绑定JSON无效') from None
        fields={'scenarioVersionId','expectedUpdatedAt','assetId','assetVersion','expectedSceneHash','operationId'}
        if type(body)is not dict or set(body)!=fields:
            raise HTTPException(422,'建模任务绑定字段不符')
        operation=body['operationId']
        if (type(operation)is not str or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',operation)
                or type(body['assetId'])is not str or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}',body['assetId'])
                or type(body['assetVersion'])is not int or body['assetVersion']<1
                or type(body['scenarioVersionId'])is not str or not 1<=len(body['scenarioVersionId'])<=128
                or not re.fullmatch(r'[0-9a-f]{64}',str(body['expectedSceneHash']))
                or type(body['expectedUpdatedAt'])is not str or not 1<=len(body['expectedUpdatedAt'])<=128):
            raise HTTPException(422,'建模任务绑定操作号无效')
        return candidate_command(provider, read_document).bind(task_id, body, actor)

    return router
