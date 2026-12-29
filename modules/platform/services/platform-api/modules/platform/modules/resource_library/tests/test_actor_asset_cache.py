"""Only verified structure is memoized: originals are always read and hashed."""

# Tests and fixtures use their owning module; subprocesses retain the platform
# source root so deployment checks do not select a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_PLATFORM_ROOT = _REPOSITORY_ROOT / "modules/platform/services/platform-api"
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from app.actor_asset_files import ActorAssetFileStore, AssetPublicationUnknown
from app.actor_asset_bundles import ActorAssetBundleStore
from modules.platform.modules.resource_library.tests.test_actor_assets import glb, unpack_document
from modules.platform.modules.resource_library.tests.test_actor_asset_bundles import candidate
import modules.platform.modules.resource_library.tests.test_actor_asset_bundles as bundle_tests


def sha(raw): return hashlib.sha256(raw).hexdigest()


class StructureCacheTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='actor-structure-cache-')
        self.addCleanup(self.temporary.cleanup)
        self.files = ActorAssetFileStore(self.temporary.name)
        self.raw, self.digest = glb(), sha(glb())
        self.decoder = Mock(wraps=self.files.validator)
        self.files.validator = self.decoder

    def test_same_digest_decodes_once_but_every_read_and_inspect_reopen_and_rehash(self):
        self.files.write(self.raw, self.digest)
        actual_open, actual_sha = Path.open, hashlib.sha256
        opened = []
        def counted_open(path, mode='r', *args, **kwargs):
            if path == self.files.path(self.digest) and mode == 'rb': opened.append(path)
            return actual_open(path, mode, *args, **kwargs)
        with patch('app.actor_asset_files.Path.open', new=counted_open), patch('app.actor_asset_files.hashlib.sha256', wraps=actual_sha) as hashing:
            for _ in range(3):
                self.assertEqual(self.raw, self.files.read(self.digest))
                self.assertEqual(1, self.files.inspect(self.digest)['primitives'])
            self.assertEqual(6, len(opened))
            self.assertEqual(6, hashing.call_count)
        self.assertEqual(1, self.decoder.call_count)

    def test_same_size_and_mtime_tampering_cannot_reuse_structure_evidence(self):
        self.files.write(self.raw, self.digest)
        path = self.files.path(self.digest); previous = path.stat()
        damaged = bytearray(self.raw); damaged[-1] ^= 1
        path.write_bytes(damaged)
        os.utime(path, ns=(previous.st_atime_ns, previous.st_mtime_ns))
        self.assertEqual(previous.st_size, path.stat().st_size)
        self.assertEqual(previous.st_mtime_ns, path.stat().st_mtime_ns)
        with self.assertRaisesRegex(RuntimeError, 'asset_hash_mismatch'): self.files.read(self.digest)
        with self.assertRaisesRegex(RuntimeError, 'asset_hash_mismatch'): self.files.inspect(self.digest)
        self.assertEqual(1, self.decoder.call_count)

    def test_cached_structure_never_substitutes_for_a_missing_original(self):
        self.files.write(self.raw, self.digest)
        self.files.path(self.digest).unlink()
        for method in (self.files.read, self.files.inspect):
            with self.assertRaises(FileNotFoundError): method(self.digest)
        self.assertEqual(1, self.decoder.call_count)

    def test_different_payload_and_new_store_instance_each_require_validation(self):
        self.files.write(self.raw, self.digest)
        document, binary = unpack_document(self.raw); document['nodes'][0]['name'] = 'other-payload'
        other = glb(document, binary); other_digest = sha(other)
        self.files.write(other, other_digest)
        self.assertEqual(2, self.decoder.call_count)
        restarted = ActorAssetFileStore(self.temporary.name); restarted.validator = self.decoder
        self.assertEqual(self.raw, restarted.read(self.digest))
        self.assertEqual(3, self.decoder.call_count)

    def test_lru_is_bounded_to_128_and_a_recently_read_entry_is_retained(self):
        originals = []
        for index in range(129):
            document, binary = unpack_document(self.raw); document['nodes'][0]['name'] = f'lru-{index}'
            raw = glb(document, binary); digest = sha(raw); originals.append(digest)
            self.files.write(raw, digest)
        self.assertEqual(129, self.decoder.call_count)
        self.files.inspect(originals[1])  # Touch the oldest retained entry.
        self.files.inspect(originals[0])  # Evicted entry is decoded again; index 2 now evicted.
        self.assertEqual(130, self.decoder.call_count)
        self.files.inspect(originals[1])
        self.assertEqual(130, self.decoder.call_count)
        self.files.inspect(originals[2])
        self.assertEqual(131, self.decoder.call_count)

    def test_invalid_structure_is_not_cached_even_when_file_hash_matches(self):
        raw = b'invalid-GLB-with-a-valid-hash'; digest = sha(raw)
        self.files.path(digest).write_bytes(raw)
        for _ in range(2):
            with self.assertRaises(ValueError): self.files.inspect(digest)
        self.assertEqual(2, self.decoder.call_count)

    def test_write_hash_mismatch_is_rejected_before_any_decode(self):
        with self.assertRaises(ValueError): self.files.write(self.raw, '0' * 64)
        self.assertEqual(0, self.decoder.call_count)
        self.assertEqual([], list(Path(self.temporary.name).iterdir()))

    def test_inspection_returns_isolated_evidence_and_never_raw_bytes(self):
        self.files.write(self.raw, self.digest)
        evidence = self.files.inspect(self.digest); evidence['primitives'] = 999
        self.assertEqual({'meshes': 1, 'primitives': 1, 'bytes': len(self.raw)}, self.files.inspect(self.digest))
        self.assertFalse(any(isinstance(value, (bytes, bytearray, memoryview)) for value in self.files.inspect(self.digest).values()))

    def test_failed_publication_does_not_memoize_storage_success(self):
        with patch('app.actor_asset_files.os.link', side_effect=OSError('disk full')):
            with self.assertRaises(OSError): self.files.write(self.raw, self.digest)
        self.assertFalse(self.files.path(self.digest).exists())
        with self.assertRaises(FileNotFoundError): self.files.read(self.digest)
        self.files.write(self.raw, self.digest)
        self.assertEqual(self.raw, self.files.read(self.digest))
        self.assertEqual(1, self.decoder.call_count)

    def test_parallel_reads_share_only_one_successful_decoder_invocation(self):
        self.files.path(self.digest).write_bytes(self.raw)
        original = self.files.validator; entered, permitted = threading.Event(), threading.Event()
        barrier = threading.Barrier(8)
        def delayed(raw):
            entered.set()
            if not permitted.wait(3): raise RuntimeError('test validation was not released')
            return original(raw)
        self.files.validator = Mock(side_effect=delayed)
        def read(): barrier.wait(timeout=3); return self.files.read(self.digest)
        with ThreadPoolExecutor(max_workers=8) as pool:
            pending = [pool.submit(read) for _ in range(8)]
            self.assertTrue(entered.wait(3)); permitted.set()
            self.assertEqual([self.raw] * 8, [future.result(timeout=3) for future in pending])
        self.assertEqual(1, self.files.validator.call_count)

    def test_bundle_subclass_uses_the_same_verified_structure_cache(self):
        package, _, _ = candidate(); digest = sha(package)
        bundles = ActorAssetBundleStore(Path(self.temporary.name) / 'bundles')
        decoder = Mock(wraps=bundles.validator); bundles.validator = decoder
        bundles.write(package, digest)
        self.assertEqual(package, bundles.read(digest))
        first = bundles.inspect(digest); first['dimensions']['lengthM'] = 999
        second = bundles.inspect(digest)
        self.assertNotEqual(999, second['dimensions']['lengthM'])
        self.assertEqual(digest, second['sha256'])
        self.assertEqual(1, decoder.call_count)

    def test_publication_readback_failure_is_unknown_and_same_digest_can_recover(self):
        for kind in ('glb', 'bundle'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as directory:
                store = ActorAssetFileStore(directory) if kind == 'glb' else ActorAssetBundleStore(directory)
                raw = self.raw if kind == 'glb' else candidate()[0]
                digest = sha(raw)
                with patch.object(store, 'read', side_effect=OSError('injected readback I/O failure')):
                    with self.assertRaises(AssetPublicationUnknown) as caught: store.write(raw, digest)
                self.assertEqual(digest, caught.exception.digest)
                self.assertIsInstance(caught.exception, OSError)
                self.assertEqual(raw, store.path(digest).read_bytes())
                self.assertEqual(raw, store.read(digest))
                self.assertIsInstance(store.inspect(digest), dict)
                self.assertEqual(digest, store.write(raw, digest))
                self.assertEqual(1, len(list(Path(directory).glob('*' + store.suffix))))
                self.assertEqual([], list(Path(directory).glob('*.tmp')))

    def test_publication_cleanup_failure_is_unknown_and_never_deletes_the_original(self):
        actual_unlink = os.unlink
        for kind in ('glb', 'bundle'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as directory:
                store = ActorAssetFileStore(directory) if kind == 'glb' else ActorAssetBundleStore(directory)
                raw = self.raw if kind == 'glb' else candidate()[0]
                digest = sha(raw)
                def fail_temporary(path, *args, **kwargs):
                    if Path(path).name.startswith('.asset-') and Path(path).suffix == '.tmp':
                        raise OSError('injected unlink failure after publication')
                    return actual_unlink(path, *args, **kwargs)
                with patch('app.actor_asset_files.os.unlink', side_effect=fail_temporary):
                    with self.assertRaises(AssetPublicationUnknown) as caught: store.write(raw, digest)
                self.assertEqual(digest, caught.exception.digest)
                self.assertEqual(raw, store.read(digest))
                self.assertEqual(digest, store.write(raw, digest))
                self.assertEqual(1, len(list(Path(directory).glob('*' + store.suffix))))

    def test_failure_before_publication_remains_definite(self):
        with patch('app.actor_asset_files.os.link', side_effect=OSError('disk full')):
            with self.assertRaises(OSError) as caught: self.files.write(self.raw, self.digest)
        self.assertNotIsInstance(caught.exception, AssetPublicationUnknown)
        self.assertFalse(self.files.path(self.digest).exists())


class PublicationRecoveryHttpTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = bundle_tests.BundleHttpTests.asyncSetUp
    call = bundle_tests.BundleHttpTests.call

    async def recovery(self, kind, cleanup):
        raw = glb() if kind == 'glb' else candidate()[0]
        digest = sha(raw)
        store = self.files if kind == 'glb' else self.bundles
        route = '/files' if kind == 'glb' else '/bundles'
        actual_unlink = os.unlink
        def fail_temporary(path, *args, **kwargs):
            if Path(path).name.startswith('.asset-') and Path(path).suffix == '.tmp':
                raise OSError('injected temporary cleanup failure')
            return actual_unlink(path, *args, **kwargs)
        fault = patch('app.actor_asset_files.os.unlink', side_effect=fail_temporary) if cleanup else patch.object(store, 'read', side_effect=OSError('injected post-link read failure'))
        with fault:
            status, receipt, _ = await self.call('POST', route, raw, {'X-Asset-Sha256': digest})
        self.assertEqual(502, status, receipt)
        self.assertIs(receipt['outcomeUnknown'], True)
        self.assertIn(digest, receipt['operation'])
        status, read, headers = await self.call('GET', route + '/' + digest)
        self.assertEqual(200, status)
        self.assertEqual(raw, read)
        self.assertEqual(f'"{digest}"'.encode(), headers[b'etag'])
        self.assertEqual(digest, sha(read))
        self.assertEqual(1, len(list(store.root.glob('*' + store.suffix))))

    async def test_glb_readback_failure_can_be_reconciled_by_exact_digest_get(self):
        await self.recovery('glb', False)

    async def test_bundle_readback_failure_can_be_reconciled_by_exact_digest_get(self):
        await self.recovery('bundle', False)

    async def test_glb_cleanup_failure_can_be_reconciled_by_exact_digest_get(self):
        await self.recovery('glb', True)

    async def test_bundle_cleanup_failure_can_be_reconciled_by_exact_digest_get(self):
        await self.recovery('bundle', True)


if __name__ == '__main__': unittest.main()
