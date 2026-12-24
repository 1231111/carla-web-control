"""Delivery invariants reproduced against the original modeling implementation."""
import json
from pathlib import Path
import tempfile

import pytest

from app.modeling import ModelingError, ModelingStore, build_package, _sha


def candidate(tmp_path):
    store = ModelingStore(tmp_path)
    draft = store.create_draft(name='integrity fixture', kind='obstacle',
                               route='parametric', params={}, author='operator')
    root = store.draft_dir(draft['id'])
    (root / 'build').mkdir()
    for path in ('source.blend', 'build/model.glb', 'build/model.fbx'):
        (root / path).write_bytes(b'isolated integrity fixture; not engine evidence')
    report = {'dimensions': [2, .5, .8], 'bounds': {'min': [-1, -.25, 0], 'max': [1, .25, .8]},
              'exportReadback': {'passed': True}}
    (root / 'build/report.json').write_text(json.dumps(report), encoding='utf-8')
    draft['sourceSha256'] = _sha(root / 'source.blend')
    return store, draft, {'passed': True, 'report': report}


def test_missing_glb_cannot_build_a_publishable_package(tmp_path):
    store, draft, validation = candidate(tmp_path)
    (store.draft_dir(draft['id']) / 'build/model.glb').unlink()
    with pytest.raises(ModelingError):
        build_package(store, draft, validation)


def test_stale_source_cannot_build_a_publishable_package(tmp_path):
    store, draft, validation = candidate(tmp_path)
    (store.draft_dir(draft['id']) / 'source.blend').write_bytes(b'changed after validation')
    with pytest.raises(ModelingError):
        build_package(store, draft, validation)


def test_optimistic_revision_is_required(tmp_path):
    store, draft, _ = candidate(tmp_path)
    with pytest.raises(ModelingError):
        store.update_draft(draft['id'], name='lost update', params=None,
                           expected_revision=None)
