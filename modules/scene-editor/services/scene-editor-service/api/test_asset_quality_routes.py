"""Independent HTTP evidence boundaries; no platform source or live service imports."""
import asyncio
import copy
import hashlib
import json

import httpx
import pytest

from app.asset_routes import MAX_JSON
from test_asset_routes import AUTH, BASE, SHA, UPSTREAM, client, public, reply


CONTEXT = 'c' * 64  # Opaque authoritative-platform context, not a gateway recomputation.
REVIEW_PATH = '/signal/versions/1/quality-review'


def submission(latest=1):
    return {'expectedLatestVersion': latest, 'expectedContextSha256': CONTEXT,
            'decision': 'approved', 'checks': {key: 'not-applicable' if key == 'rig' else 'passed'
                                             for key in ('parts', 'rig', 'collision', 'pbr', 'frame', 'license')},
            'reference': '人工审核的隔离协议夹具，非生产签收。'}


def rehash(receipt):
    unsigned = {key: value for key, value in receipt.items() if key != 'sha256'}
    receipt['sha256'] = hashlib.sha256(json.dumps(unsigned, ensure_ascii=False, sort_keys=True,
                                                 separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()
    return receipt


def reviewed(*, latest=1, bundle=False):
    row = public()
    row.update(versionNumbers=list(range(1, latest + 1)), qualityContextSha256=CONTEXT,
               placementReady=True, formalReviewReady=True)
    if bundle:
        row['productionBundle'] = {'sha256': 'b' * 64, 'previewSha256': SHA, 'fbxSha256': '1' * 64,
                                  'manifestSha256': '2' * 64, 'profileSha256': '3' * 64,
                                  'sourceSha256': '4' * 64, 'bytes': 100, 'available': True,
                                  'availabilityError': None, 'url': 'https://not-forwarded.invalid/package'}
    target = submission(latest)
    row['qualityReview'] = rehash({'schemaVersion': 'aw-hil.actor-quality-review/1', 'assetId': 'signal',
                                  'version': 1, 'contextSha256': CONTEXT, 'sourceSha256': SHA,
                                  'bundleSha256': 'b' * 64 if bundle else None,
                                  **{key: target[key] for key in ('decision', 'checks', 'reference')},
                                  'reviewer': 'platform-user:42', 'reviewedAt': '2026-12-22T08:30:00+00:00',
                                  'engineVerified': False, 'productionAccepted': False})
    return row


@pytest.mark.parametrize('bundle', [False, True])
def test_post_forwards_once_and_preserves_exact_historical_review_with_platform_identity(bundle):
    calls = []
    row = reviewed(latest=3, bundle=bundle)
    def handler(request):
        calls.append(request)
        assert request.method == 'POST' and request.url.path == UPSTREAM + REVIEW_PATH
        assert request.url.query == b'' and json.loads(request.content) == submission(3)
        assert request.headers['x-aw-user'] == 'operator'
        assert request.headers['authorization'] == AUTH['Authorization']
        assert 'x-aw-role' not in request.headers
        return reply(copy.deepcopy(row))
    with client(handler) as session:
        result = session.post(BASE + REVIEW_PATH, json=submission(3), headers=AUTH)
    assert result.status_code == 200 and result.json()['data']['qualityReview'] == row['qualityReview']
    assert result.json()['data']['qualityReview']['reviewer'] != AUTH['X-AW-User']
    assert result.json()['data']['originalUrl'] == BASE + '/signal/versions/1/files/' + SHA
    if bundle:
        assert result.json()['data']['productionBundle']['url'] == BASE + '/signal/versions/1/bundles/' + 'b' * 64
    assert len(calls) == 1


def test_get_and_list_validate_pending_and_approved_evidence_without_changing_legacy_rows():
    pending = public(); pending.update(qualityContextSha256=CONTEXT, qualityReview=None, formalReviewReady=False)
    for row in (public(), pending, reviewed()):
        with client(lambda _: reply(copy.deepcopy(row))) as session:
            result = session.get(BASE + '/signal?version=1', headers=AUTH)
            assert result.status_code == 200
            assert result.json()['data'].get('qualityReview') == row.get('qualityReview')
        with client(lambda _: reply({'assets': [copy.deepcopy(row)], 'total': 1})) as session:
            assert session.get(BASE, headers=AUTH).status_code == 200


@pytest.mark.parametrize('mode', ['missing-body', 'extra-identity', 'missing-target', 'bool-latest',
                                  'zero-latest', 'large-latest', 'bad-context', 'null-context',
                                  'duplicate-json', 'overflow-json', 'oversize', 'zero-path', 'query'])
def test_invalid_local_review_targets_are_known_rejections_before_any_platform_write(mode):
    calls = []
    def handler(request): calls.append(request); return reply(reviewed())
    target = submission(); options = {'json': target}; path = REVIEW_PATH
    if mode == 'missing-body': options = {}
    if mode == 'extra-identity': target['reviewer'] = 'self-declared-admin'
    if mode == 'missing-target': del target['expectedContextSha256']
    if mode == 'bool-latest': target['expectedLatestVersion'] = True
    if mode == 'zero-latest': target['expectedLatestVersion'] = 0
    if mode == 'large-latest': target['expectedLatestVersion'] = 2**31
    if mode == 'bad-context': target['expectedContextSha256'] = 'C' * 64
    if mode == 'null-context': target['expectedContextSha256'] = None
    if mode == 'duplicate-json': options = {'content': b'{"expectedLatestVersion":1,"expectedLatestVersion":2}'}
    if mode == 'overflow-json': options = {'content': b'{"hidden":1e400}'}
    if mode == 'oversize': options = {'content': b' ' * (MAX_JSON + 1)}
    if mode == 'zero-path': path = REVIEW_PATH.replace('/1/', '/0/')
    if mode == 'query': path += '?version=2&version=1'
    with client(handler) as session:
        result = session.post(BASE + path, headers=AUTH, **options)
    assert result.status_code in (400, 413, 422) and result.json()['outcomeUnknown'] is False
    assert calls == []


@pytest.mark.parametrize('status', [401, 403, 409, 412, 422, 428])
def test_platform_review_semantic_or_permission_rejection_is_definite_and_never_retried(status):
    calls = []
    def handler(request): calls.append(request); return reply(status=status, outcomeUnknown=False)
    with client(handler) as session:
        result = session.post(BASE + REVIEW_PATH, json=submission(), headers=AUTH)
    assert result.status_code == status and result.json()['outcomeUnknown'] is False
    assert len(calls) == 1


@pytest.mark.parametrize('mode', ['identity', 'version', 'latest', 'context', 'decision', 'checks', 'reference', 'missing-review'])
def test_post_success_for_another_target_is_unknown_not_confirmation(mode):
    calls = []; row = reviewed()
    if mode == 'identity': row['assetId'] = row['qualityReview']['assetId'] = 'other'
    if mode == 'version': row['version'] = row['qualityReview']['version'] = 2; row['versionNumbers'] = [1, 2]
    if mode == 'latest': row['versionNumbers'] = [1, 2]
    if mode == 'context': row['qualityContextSha256'] = row['qualityReview']['contextSha256'] = 'd' * 64
    if mode == 'decision':
        row['qualityReview']['decision'] = 'rejected'; row['qualityReview']['checks']['pbr'] = 'failed'; row['formalReviewReady'] = False
    if mode == 'checks': row['qualityReview']['checks']['rig'] = 'passed'
    if mode == 'reference': row['qualityReview']['reference'] = '另一个人工审核目标'
    if mode == 'missing-review': row['qualityReview'] = None; row['formalReviewReady'] = False
    if row['qualityReview'] is not None: rehash(row['qualityReview'])
    def handler(request): calls.append(request); return reply(row)
    with client(handler) as session:
        result = session.post(BASE + REVIEW_PATH, json=submission(), headers=AUTH)
    assert result.status_code == 502 and result.json()['outcomeUnknown'] is True
    assert result.json()['operation'] == 'quality-review:signal@1' and len(calls) == 1


@pytest.mark.parametrize('mode', ['extra', 'missing', 'schema', 'receipt-identity', 'bool-version',
                                  'context', 'missing-context', 'null-context', 'bad-context', 'source',
                                  'bundle', 'bundle-missing', 'decision', 'checks-extra', 'checks-missing',
                                  'checks-value', 'checks-bool', 'pedestrian-rig', 'approved-failure',
                                  'rejected-no-failure', 'reference-empty', 'reference-large',
                                  'reviewer', 'reviewer-large', 'time', 'naive-time', 'large-time',
                                  'engine', 'production', 'hash', 'ready', 'unplaced-ready'])
@pytest.mark.parametrize('method', ['GET', 'LIST', 'POST'])
def test_invalid_review_evidence_cannot_escape_any_gateway_document_path(mode, method):
    row = reviewed(bundle=mode in ('bundle', 'bundle-missing')); receipt = row['qualityReview']
    if mode == 'extra': receipt['unapprovedCapability'] = True
    if mode == 'missing': del receipt['reviewedAt']
    if mode == 'schema': receipt['schemaVersion'] = 'other/1'
    if mode == 'receipt-identity': receipt['assetId'] = 'other'
    if mode == 'bool-version': receipt['version'] = True
    if mode == 'context': receipt['contextSha256'] = 'd' * 64
    if mode == 'missing-context': del row['qualityContextSha256']
    if mode == 'null-context': row['qualityContextSha256'] = None
    if mode == 'bad-context': row['qualityContextSha256'] = receipt['contextSha256'] = 'C' * 64
    if mode == 'source': receipt['sourceSha256'] = 'd' * 64
    if mode == 'bundle': receipt['bundleSha256'] = 'd' * 64
    if mode == 'bundle-missing': del row['productionBundle']
    if mode == 'decision': receipt['decision'] = 'accepted'
    if mode == 'checks-extra': receipt['checks']['physics'] = 'passed'
    if mode == 'checks-missing': del receipt['checks']['license']
    if mode == 'checks-value': receipt['checks']['parts'] = 'not-applicable'
    if mode == 'checks-bool': receipt['checks']['parts'] = True
    if mode == 'pedestrian-rig': row['kind'] = 'pedestrian'
    if mode == 'approved-failure': receipt['checks']['pbr'] = 'failed'
    if mode == 'rejected-no-failure': receipt['decision'] = 'rejected'; row['formalReviewReady'] = False
    if mode == 'reference-empty': receipt['reference'] = '  '
    if mode == 'reference-large': receipt['reference'] = '审' * 2001
    if mode == 'reviewer': receipt['reviewer'] = 'invalid reviewer'
    if mode == 'reviewer-large': receipt['reviewer'] = 'a' * 129
    if mode == 'time': receipt['reviewedAt'] = 'yesterday'
    if mode == 'naive-time': receipt['reviewedAt'] = '2026-12-22T08:30:00'
    if mode == 'large-time': receipt['reviewedAt'] = '2' * 65
    if mode == 'engine': receipt['engineVerified'] = True
    if mode == 'production': receipt['productionAccepted'] = True
    if mode == 'ready': row['formalReviewReady'] = 'true'
    if mode == 'unplaced-ready': row['placementReady'] = False
    rehash(receipt)
    if mode == 'hash': receipt['sha256'] = '0' * 64
    def handler(_): return reply({'assets': [row], 'total': 1} if method == 'LIST' else row)
    with client(handler) as session:
        result = (session.post(BASE + REVIEW_PATH, json=submission(), headers=AUTH) if method == 'POST'
                  else session.get(BASE if method == 'LIST' else BASE + '/signal?version=1', headers=AUTH))
    assert result.status_code == 502 and result.json()['outcomeUnknown'] is (method == 'POST')


@pytest.mark.parametrize('mode', ['timeout', 'disconnect', 'server-error', 'redirect', 'oversize',
                                  'duplicate-json', 'overflow-json', 'missing-outcome', 'wrong-code'])
def test_uncertain_review_transport_never_retries_or_falls_back(mode):
    calls = []
    async def handler(request):
        calls.append(request)
        if mode == 'timeout': await asyncio.Event().wait()
        if mode == 'disconnect': raise httpx.ReadError('fixture disconnect', request=request)
        if mode == 'server-error': return reply(status=503, outcomeUnknown=False)
        if mode == 'redirect': return httpx.Response(307, headers={'location': 'http://elsewhere.invalid'})
        if mode == 'oversize': return httpx.Response(200, content=b' ' * (MAX_JSON + 1), headers={'Content-Type': 'application/json'})
        if mode == 'duplicate-json': return httpx.Response(200, content=b'{"code":0,"code":0}', headers={'Content-Type': 'application/json'})
        if mode == 'overflow-json': return httpx.Response(200, content=b'{"hidden":1e400}', headers={'Content-Type': 'application/json'})
        if mode == 'missing-outcome': return reply(status=409)
        return httpx.Response(409, json={'code': 0, 'contract': 'aw-hil.actor-assets/1', 'data': None, 'outcomeUnknown': False})
    with client(handler, timeout=.02) as session:
        result = session.post(BASE + REVIEW_PATH, json=submission(), headers=AUTH)
    assert result.status_code == 502 and result.json()['outcomeUnknown'] is True
    assert result.json()['operation'] == 'quality-review:signal@1' and len(calls) == 1


def test_rejected_quality_review_remains_evidence_without_runtime_or_production_readiness():
    row = reviewed(); row['qualityReview'].update(decision='rejected'); row['qualityReview']['checks']['parts'] = 'failed'
    row['formalReviewReady'] = False; rehash(row['qualityReview'])
    target = submission(); target.update(decision='rejected', checks=copy.deepcopy(row['qualityReview']['checks']))
    with client(lambda _: reply(row)) as session:
        result = session.post(BASE + REVIEW_PATH, json=target, headers=AUTH)
    assert result.status_code == 200
    assert result.json()['data']['formalReviewReady'] is False
    assert result.json()['data']['qualityReview']['engineVerified'] is False
    assert result.json()['data']['qualityReview']['productionAccepted'] is False
