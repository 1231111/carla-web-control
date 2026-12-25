"""Exact-version, server-owned human review receipts; no native attestation.

This metadata lives in the platform's existing asset record and history.
The public ActorAsset configuration never accepts it as client input.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from hashlib import sha256
import json
import re
from modules.platform.modules.scenarios.contracts.authoring_schema_v1 import ActorAsset

SCHEMA = 'aw-hil.actor-quality-review/1'
SHA = re.compile(r'^[0-9a-f]{64}$')
USER = re.compile(r'^[A-Za-z0-9_][A-Za-z0-9_.:@-]{0,127}$')
CHECKS = {'parts', 'rig', 'collision', 'pbr', 'frame', 'license'}
SUBMISSION = {'expectedLatestVersion', 'expectedContextSha256', 'decision', 'checks', 'reference'}
RECEIPT = {'schemaVersion', 'assetId', 'version', 'contextSha256', 'sourceSha256',
           'bundleSha256', 'decision', 'checks', 'reference', 'reviewer', 'reviewedAt',
           'sha256', 'engineVerified', 'productionAccepted'}


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                             ensure_ascii=False, allow_nan=False).encode('utf-8')).hexdigest()


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def review_context(row):
    """Hash normalized config (including nulls) and all exact-version inputs."""
    config = ActorAsset.model_validate(row['config']).model_dump(mode='json')
    return digest({'config': config, 'frameDeclaration': row.get('frameDeclaration'),
                   'productionBundle': row.get('productionBundle'),
                   'dynamicsProfileSha256': row.get('dynamicsProfileSha256')})


def _decision(value, kind):
    _require(type(value.get('decision')) is str and value['decision'] in ('approved', 'rejected'),
             'quality_review_invalid：审核决定无效')
    checks = value.get('checks')
    _require(type(checks) is dict and set(checks) == CHECKS,
             'quality_review_invalid：必须逐项审核分件、骨骼、碰撞、PBR、坐标和许可')
    for key, result in checks.items():
        _require(type(result) is str and (result in ('passed', 'failed')
                 or key == 'rig' and result == 'not-applicable' and kind != 'pedestrian'),
                 'quality_review_invalid：审核项无效，行人骨骼不得不适用')
    reference = value.get('reference')
    _require(type(reference) is str and reference.strip() and len(reference) <= 2000,
             'quality_review_invalid：必须填写人工核对依据及骨骼不适用原因')
    _require((value['decision'] == 'approved') == ('failed' not in checks.values()),
             'quality_review_invalid：批准必须逐项通过；拒绝必须指出失败项')


def validate_review_submission(value, kind):
    _require(type(value) is dict and set(value) == SUBMISSION,
             'quality_review_invalid：审核请求字段无效，禁止自报审核者或引擎绑定')
    _require(type(value['expectedLatestVersion']) is int and value['expectedLatestVersion'] > 0,
             'quality_review_invalid：缺少有效的最新版本条件')
    _require(type(value['expectedContextSha256']) is str and SHA.fullmatch(value['expectedContextSha256']),
             'quality_review_invalid：缺少有效的精确审核上下文摘要')
    _decision(value, kind)
    return deepcopy(value)


def validate_quality_review(value, row):
    _require(type(value) is dict and set(value) == RECEIPT,
             'quality_review_invalid：人工审核回执字段损坏')
    config = row['config']
    _require(value['schemaVersion'] == SCHEMA and value['assetId'] == config['assetId']
             and type(value['version']) is int and value['version'] == config['version']
             and value['contextSha256'] == review_context(row)
             and value['sourceSha256'] == config['source']['sha256']
             and value['bundleSha256'] == (row.get('productionBundle') or {}).get('sha256'),
             'quality_review_invalid：人工审核与精确版本、配置、原件、帧、包或动力学摘要不符')
    _decision(value, config['kind'])
    _require(value['engineVerified'] is False and value['productionAccepted'] is False,
             'quality_review_invalid：人工质量审核不能宣称原生验证或生产验收')
    _require(type(value['reviewer']) is str and USER.fullmatch(value['reviewer']),
             'quality_review_invalid：人工审核者无效')
    _require(type(value['reviewedAt']) is str and len(value['reviewedAt']) <= 64,
             'quality_review_invalid：人工审核时刻无效')
    try:
        timestamp = datetime.fromisoformat(value['reviewedAt'].replace('Z', '+00:00'))
        _require(timestamp.utcoffset() is not None, 'quality_review_invalid：人工审核时刻缺少时区')
    except (ValueError, TypeError) as exc:
        raise ValueError('quality_review_invalid：人工审核时刻无效') from exc
    _require(type(value['sha256']) is str and SHA.fullmatch(value['sha256'])
             and value['sha256'] == digest({key: item for key, item in value.items() if key != 'sha256'}),
             'quality_review_invalid：人工审核回执摘要不符')
    if value['decision'] == 'approved':
        _require(row.get('frameDeclaration') is not None,
                 'quality_review_invalid：缺少坐标声明不能批准')
    return deepcopy(value)


def validate_engine_binding(value, config, *, derived_blueprint=None):
    """Keep the established native binding wire format frozen and separate."""
    fields = {'sourceSha256', 'blueprintId', 'targetCarlaVersion', 'reviewState', 'evidenceSha256'}
    blueprint = config.get('blueprintId') or derived_blueprint
    _require(type(blueprint) is str and bool(blueprint),
             'engine_blueprint_missing：候选尚未映射真实引擎蓝图，禁止正式运行')
    _require(type(value) is dict and set(value) == fields,
             'engine_asset_binding_missing：资产精确版本缺少原生模型审核绑定，未接入')
    _require(value['sourceSha256'] == config['source']['sha256']
             and value['blueprintId'] == blueprint
             and value['targetCarlaVersion'] in ('1.0', '0.9.16')
             and value['reviewState'] == 'approved'
             and type(value['evidenceSha256']) is str and SHA.fullmatch(value['evidenceSha256']),
             'engine_asset_binding_invalid：原生模型审核绑定与资产原件、蓝图或版本不一致')
    return deepcopy(value)
