"""Isolated human-review protocol tests, never real model/native approval."""

# Tests and fixtures use their owning module; subprocesses retain the platform
# source root so deployment checks do not select a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_PLATFORM_ROOT = _REPOSITORY_ROOT / "modules/platform/services/platform-api"
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
import uuid

from fastapi import FastAPI, HTTPException
from app.actor_asset_files import ActorAssetFileStore
from app.actor_assets import ActorAssetRegistry, AssetError, asset_resource_id, create_actor_asset_router
from app.actor_asset_reviews import digest, review_context, validate_quality_review
from app.management_store import JsonFileManagementStore
from modules.platform.modules.resource_library.tests.test_actor_assets import asset, glb, asgi_request
from modules.platform.modules.tasks.tests.test_authoring_execution import AuthoringFixture


def frame(source):
    basis = {'forward': [1, 0, 0], 'left': [0, 1, 0], 'up': [0, 0, 1], 'origin': [0, 0, 0]}
    return {'schemaVersion': 'aw-hil.actor-frame/1', 'glbSha256': source,
            'unit': 'm', 'handedness': 'right', 'glb': deepcopy(basis), 'collision': deepcopy(basis),
            'source': {'method': 'manual-review', 'reference': '仅隔离协议坐标，不是真实模型审核'},
            'engineVerified': False}


def request(registry, asset_id='test-car', version=1):
    return {'expectedLatestVersion': registry._latest(asset_id)['version'],
            'expectedContextSha256': registry.public(registry.get(asset_id, version))['qualityContextSha256'],
            'decision': 'approved',
            'checks': {key: 'passed' for key in ('parts', 'rig', 'collision', 'pbr', 'frame', 'license')},
            'reference': '隔离协议：人工逐项核对替身，非真实Blender/CARLA/生产证据'}


class ReviewTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.files = ActorAssetFileStore(self.root / 'files')
        self.store = JsonFileManagementStore(self.root / 'management')
        self.resources = {}
        self.writes = []
        self.persist_fail = False

        def persist(row, previous):
            if self.persist_fail:
                raise OSError('isolated disk failure')
            self.store.save('resources', row)
            self.writes.append(deepcopy(row))

        self.registry = ActorAssetRegistry(self.resources, persist, lambda _: [], self.files)
        self.raw = glb()
        self.source = sha256(self.raw).hexdigest()
        self.registry.create(asset(self.source), self.raw, frame=frame(self.source), recorder='fixture-author')

    @property
    def record(self):
        return self.resources[asset_resource_id('test-car')]

    def approve(self):
        return self.registry.review_quality('test-car', 1, request(self.registry), 'fixture-reviewer')[0]

    def test_pending_assets_remain_available_for_drafts_and_have_no_formal_review(self):
        public = self.registry.public(self.registry.get('test-car'))
        self.assertTrue(public['available'])
        self.assertTrue(public['placementReady'])
        self.assertIsNone(public['qualityReview'])
        self.assertFalse(public['formalReviewReady'])
        self.assertEqual(review_context(self.record), public['qualityContextSha256'])
        with self.assertRaisesRegex(AssetError, 'quality_review_missing'):
            self.registry.require_quality_review(self.registry.get('test-car'))

    def test_approval_is_server_owned_unicode_hashed_and_not_native_or_production(self):
        row = self.approve()
        review = row['qualityReview']
        self.assertEqual('fixture-reviewer', review['reviewer'])
        self.assertEqual(review, validate_quality_review(review, row))
        expected = sha256(json.dumps({key: value for key, value in review.items() if key != 'sha256'},
            ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()
        self.assertEqual(expected, review['sha256'])
        self.assertFalse(review['engineVerified'])
        self.assertFalse(review['productionAccepted'])
        self.assertIsNone(row['engineAssetBinding'])
        self.assertFalse(self.registry.public(row)['formalReviewReady'])
        self.assertEqual(review, self.registry.require_quality_review(row))

    def test_old_omitted_optional_fields_share_normalized_null_context_and_review_survives_reload(self):
        normalized = review_context(self.record)
        for key in list(self.record['config']):
            if self.record['config'][key] is None:
                del self.record['config'][key]
        self.assertEqual(normalized, review_context(self.record))
        self.approve()
        self.registry.validate_loaded()
        self.assertEqual(normalized, self.registry.public(self.registry.get('test-car'))['qualityContextSha256'])

    def test_context_closes_full_config_frame_bundle_and_dynamics_even_with_identical_source(self):
        initial = review_context(self.record)
        changes = [lambda row: row['config']['license'].update(reference='new-legal-evidence'),
            lambda row: row['config']['collision']['center'].update(x=1),
            lambda row: row['frameDeclaration']['source'].update(reference='new-frame-evidence'),
            lambda row: row.update(productionBundle={'sha256': 'a' * 64}),
            lambda row: row.update(dynamicsProfileSha256='b' * 64)]
        for change in changes:
            different = deepcopy(self.record)
            change(different)
            self.assertEqual(self.source, different['config']['source']['sha256'])
            self.assertNotEqual(initial, review_context(different))

    def test_same_request_is_read_only_and_different_content_or_reviewer_is_conflict(self):
        body = request(self.registry)
        first, changed = self.registry.review_quality('test-car', 1, body, 'fixture-reviewer')
        self.assertTrue(changed)
        writes = len(self.writes)
        second, changed = self.registry.review_quality('test-car', 1, body, 'fixture-reviewer')
        self.assertFalse(changed)
        self.assertEqual(first, second)
        self.assertEqual(writes, len(self.writes))
        for reviewer, change in (('other-reviewer', {}), ('fixture-reviewer', {'reference': 'different evidence'})):
            with self.subTest(reviewer=reviewer), self.assertRaises(AssetError) as caught:
                self.registry.review_quality('test-car', 1, {**body, **change}, reviewer)
            self.assertEqual(409, caught.exception.status)
        self.assertEqual(writes, len(self.writes))

    def test_stale_latest_condition_cannot_bypass_cas_by_reusing_existing_review(self):
        body = request(self.registry)
        self.approve()
        self.registry.update('test-car', asset(self.source, 2), 1)
        with self.assertRaises(AssetError) as caught:
            self.registry.review_quality('test-car', 1, body, 'fixture-reviewer')
        self.assertEqual(412, caught.exception.status)

    def test_version_and_context_conditions_reject_before_writing(self):
        body = request(self.registry)
        writes = len(self.writes)
        for change in ({'expectedLatestVersion': 2}, {'expectedContextSha256': '0' * 64}):
            with self.subTest(change=change), self.assertRaises(AssetError) as caught:
                self.registry.review_quality('test-car', 1, {**body, **change}, 'fixture-reviewer')
            self.assertEqual(412, caught.exception.status)
        self.assertEqual(writes, len(self.writes))

    def test_public_submission_cannot_supply_server_identity_native_claims_or_omit_checks(self):
        body = request(self.registry)
        invalid = [{**body, key: value} for key, value in (
            ('reviewer', 'admin'), ('reviewedAt', '2026-12-22'), ('qualityReview', {}),
            ('engineAssetBinding', {}), ('engineVerified', True), ('productionAccepted', True))]
        missing = deepcopy(body)
        del missing['checks']['license']
        invalid += [missing, {**body, 'expectedLatestVersion': True}, {**body, 'reference': ' '},
                    {**body, 'reference': 'x' * 2001}, {**body, 'expectedContextSha256': 'bad'}]
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(AssetError) as caught:
                self.registry.review_quality('test-car', 1, value, 'fixture-reviewer')
            self.assertEqual(422, caught.exception.status)
        self.assertNotIn('qualityReview', self.record)

    def test_approval_requires_all_quality_checks_and_only_rig_can_be_inapplicable(self):
        for key in ('parts', 'rig', 'collision', 'pbr', 'frame', 'license'):
            body = request(self.registry)
            body['checks'][key] = 'failed'
            with self.subTest(key=key), self.assertRaises(AssetError):
                self.registry.review_quality('test-car', 1, body, 'fixture-reviewer')
        body = request(self.registry)
        body['checks']['parts'] = 'not-applicable'
        with self.assertRaises(AssetError):
            self.registry.review_quality('test-car', 1, body, 'fixture-reviewer')
        body = request(self.registry)
        body['checks']['rig'] = 'not-applicable'
        body['reference'] = '隔离协议依据：此车只有分件关节，无骨骼；所有parts仍必须逐项通过'
        self.registry.review_quality('test-car', 1, body, 'fixture-reviewer')

    def test_pedestrian_cannot_skip_rig_review(self):
        value = asset(self.source, asset_id='pedestrian', kind='pedestrian')
        value['blueprintId'] = 'walker.pedestrian.0001'
        value['name'] = '隔离协议行人'
        self.registry.create(value, frame=frame(self.source))
        body = request(self.registry, 'pedestrian')
        body['checks']['rig'] = 'not-applicable'
        with self.assertRaises(AssetError) as caught:
            self.registry.review_quality('pedestrian', 1, body, 'fixture-reviewer')
        self.assertEqual(422, caught.exception.status)

    def test_rejection_requires_a_failed_check_and_never_passes_formal_gate(self):
        body = request(self.registry)
        body['decision'] = 'rejected'
        with self.assertRaises(AssetError):
            self.registry.review_quality('test-car', 1, body, 'fixture-reviewer')
        body['checks']['license'] = 'failed'
        row, _ = self.registry.review_quality('test-car', 1, body, 'fixture-reviewer')
        self.assertTrue(self.registry.public(row)['placementReady'])
        self.assertFalse(self.registry.public(row)['formalReviewReady'])
        with self.assertRaisesRegex(AssetError, 'quality_review_rejected'):
            self.registry.require_quality_review(row)

    def test_new_version_archives_both_approvals_and_never_inherits_either(self):
        old = self.approve()
        self.assertFalse(self.registry.public(old)['formalReviewReady'])
        value = deepcopy(old['config'])
        value.update(version=2, name='隔离新版本')
        value['license']['reference'] += '#new-declaration'
        self.registry.update('test-car', value, 1)
        new = self.registry.get('test-car')
        historical = self.registry.get('test-car', 1)
        self.assertIsNone(new['qualityReview'])
        self.assertIsNone(new['engineAssetBinding'])
        self.assertEqual(old['qualityReview'], historical['qualityReview'])
        self.assertEqual(old['carlaContent'], historical['carlaContent'])
        self.assertNotEqual(review_context(old), review_context(new))
        self.assertEqual(review_context(old), review_context(historical))
        self.assertFalse(self.registry.public(new)['formalReviewReady'])
        self.registry.validate_loaded()

    def test_formal_ready_requires_real_registered_native_derivative_not_only_manual_blueprint(self):
        self.approve()
        self.assertFalse(self.registry.public(self.registry.get('test-car'))['formalReviewReady'])

    def test_history_can_receive_its_first_review_with_latest_version_condition(self):
        self.registry.update('test-car', asset(self.source, 2), 1)
        body = request(self.registry, version=1)
        row, _ = self.registry.review_quality('test-car', 1, body, 'fixture-reviewer')
        self.assertEqual(1, row['qualityReview']['version'])
        self.assertIsNone(self.registry.get('test-car', 2)['qualityReview'])

    def test_startup_and_reads_reject_corrupt_review_or_cross_version_native_binding(self):
        self.approve()
        clean = deepcopy(self.record)
        changes = [lambda row: row['qualityReview'].update(sha256='0' * 64),
            lambda row: row['qualityReview'].update(engineVerified=True),
            lambda row: row['qualityReview'].update(version=2),
            lambda row: row['config']['license'].update(name='tampered'),
            lambda row: row['frameDeclaration']['source'].update(reference='tampered'),
            lambda row: row.update(engineAssetBinding={'sourceSha256': '0' * 64,
                'blueprintId': 'vehicle.test', 'targetCarlaVersion': '1.0',
                'reviewState': 'approved', 'evidenceSha256': 'e' * 64})]
        for change in changes:
            corrupt = deepcopy(clean)
            change(corrupt)
            self.resources[clean['id']] = corrupt
            with self.subTest(change=change), self.assertRaises(AssetError):
                self.registry.validate_loaded()
            with self.assertRaises(AssetError):
                self.registry.get('test-car')
        self.resources[clean['id']] = clean

    def test_disk_failure_does_not_publish_a_review(self):
        body = request(self.registry)
        before = deepcopy(self.record)
        self.persist_fail = True
        with self.assertRaises(AssetError):
            self.registry.review_quality('test-car', 1, body, 'fixture-reviewer')
        self.assertEqual(before, self.record)
        self.assertEqual(before, self.store.load('resources', before['id']))

    def test_missing_original_missing_frame_and_retired_records_cannot_be_approved(self):
        body = request(self.registry)
        self.files.path(self.source).unlink()
        with self.assertRaises(AssetError):
            self.registry.review_quality('test-car', 1, body, 'fixture-reviewer')
        self.files.write(self.raw, self.source)
        del self.record['frameDeclaration']
        body = request(self.registry)
        with self.assertRaises(AssetError):
            self.registry.review_quality('test-car', 1, body, 'fixture-reviewer')
        self.registry.delete('test-car', 1)
        with self.assertRaises(AssetError):
            self.registry.review_quality('test-car', 1, body, 'fixture-reviewer')

    def test_receipts_survive_storage_restart_without_a_second_store(self):
        approved = self.approve()
        self.registry.update('test-car', asset(self.source, 2), 1)
        loaded = {row['id']: row for row in self.store.list('resources')}
        restarted = ActorAssetRegistry(loaded, lambda *_: self.fail('unexpected write'), lambda _: [], self.files)
        restarted.validate_loaded()
        self.assertEqual(approved['qualityReview'], restarted.get('test-car', 1)['qualityReview'])
        self.assertIsNone(restarted.get('test-car', 2)['qualityReview'])

    def test_formal_freeze_requires_human_approval_even_with_native_fixture(self):
        fixture = AuthoringFixture(self.root / 'authoring')
        del fixture.asset_record['qualityReview']
        del fixture.asset_record['carlaContent']
        with self.assertRaisesRegex(ValueError, 'quality_review_missing'):
            fixture.freeze()
        self.assertTrue(fixture.asset_record['engineAssetBinding'])


class ReviewHttpTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fixture = ReviewTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.registry = self.fixture.registry
        self.audits = []
        self.audit_fail = False

        def auth(request, action):
            identity = request.headers['x-aw-user']
            if identity not in ('operator', 'viewer'):
                raise HTTPException(401, 'isolated unknown user')
            if action != 'read' and identity == 'viewer':
                raise HTTPException(403, 'isolated read-only user')
            return {'id': identity}

        def audit(*args, **kwargs):
            if self.audit_fail:
                raise OSError('isolated audit failure')
            self.audits.append(args)

        self.app = FastAPI()
        self.app.include_router(create_actor_asset_router(self.registry, auth, audit))
        self.base = '/api/v1/resources/actor-assets'

    async def call(self, method, path, body=None, user='operator'):
        status, raw, _ = await asgi_request(self.app, method, self.base + path,
            body if body is not None else b'', {'X-AW-User': user} if user else {})
        return status, json.loads(raw)

    async def test_review_uses_write_permission_and_identity_from_auth(self):
        body = request(self.registry)
        path = '/test-car/versions/1/quality-review'
        for user, expected in ((None, 401), ('viewer', 403), ('unknown', 401)):
            status, result = await self.call('POST', path, body, user)
            self.assertEqual(expected, status, result)
        status, result = await self.call('POST', path, body)
        self.assertEqual(200, status, result)
        review = result['data']['qualityReview']
        self.assertEqual('operator', review['reviewer'])
        self.assertTrue(result['data']['storageVerified'])
        self.assertEqual(1, len(self.audits))
        status, retry = await self.call('POST', path, body)
        self.assertEqual(200, status, retry)
        self.assertEqual(review, retry['data']['qualityReview'])
        self.assertEqual(1, len(self.audits))
        status, read = await self.call('GET', '/test-car?version=1')
        self.assertEqual(200, status, read)
        self.assertEqual(review, read['data']['qualityReview'])

    async def test_required_audit_failure_never_publishes_approval_or_allows_retry_to_bypass_audit(self):
        self.audit_fail = True
        body = request(self.registry)
        for _ in range(2):
            status, result = await self.call('POST', '/test-car/versions/1/quality-review', body)
            self.assertEqual(503, status, result)
            self.assertFalse(result['outcomeUnknown'])
        status, read = await self.call('GET', '/test-car?version=1')
        self.assertEqual(200, status, read)
        self.assertIsNone(read['data']['qualityReview'])
        self.assertFalse(read['data']['formalReviewReady'])
        self.audit_fail = False
        status, result = await self.call('POST', '/test-car/versions/1/quality-review', body)
        self.assertEqual(200, status, result)
        self.assertEqual('approved', result['data']['qualityReview']['decision'])
        self.assertEqual(1, len(self.audits))
        self.assertEqual('quality-review-admit', self.audits[0][1])
        self.assertIn(result['data']['qualityReview']['sha256'], self.audits[0][4])

    async def test_asset_create_and_update_keep_quality_and_native_fields_server_only(self):
        for field in ('qualityReview', 'engineAssetBinding'):
            for method, path, body in (('POST', '', {'asset': asset(self.fixture.source, asset_id='other'), field: {}}),
                ('PUT', '/test-car', {'asset': asset(self.fixture.source, 2), 'expectedVersion': 1, field: {}})):
                status, result = await self.call(method, path, body)
                self.assertEqual(422, status, result)
            config = asset(self.fixture.source, asset_id='other')
            config[field] = {}
            status, result = await self.call('POST', '', {'asset': config})
            self.assertEqual(422, status, result)
        self.assertEqual(1, len(self.registry.resources))
        self.assertEqual([], self.audits)

    async def test_missing_http_audit_hook_never_degrades_to_registry_only_approval(self):
        self.app = FastAPI()
        self.app.include_router(create_actor_asset_router(self.registry,
            lambda *_: {'id': 'operator'}, None))
        status, result = await self.call('POST', '/test-car/versions/1/quality-review', request(self.registry))
        self.assertEqual(503, status, result)
        self.assertFalse(result['outcomeUnknown'])
        self.assertIsNone(self.registry.get('test-car')['qualityReview'])

    async def test_admission_audit_records_attempt_but_disk_failure_does_not_claim_approval(self):
        self.fixture.persist_fail = True
        status, result = await self.call('POST', '/test-car/versions/1/quality-review', request(self.registry))
        self.assertEqual(503, status, result)
        self.assertFalse(result['outcomeUnknown'])
        self.assertIsNone(self.registry.get('test-car')['qualityReview'])
        self.assertEqual('quality-review-admit', self.audits[0][1])


if __name__ == '__main__':
    unittest.main()
