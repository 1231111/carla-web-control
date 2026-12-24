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


def test_imported_blend_keeps_explicit_source_declaration_in_the_reviewed_package(tmp_path):
    import zipfile
    from app.modeling import source_declaration
    declaration = {'mode': 'external', 'author': 'Original artist', 'origin': 'https://example.org/source',
        'licenseName': 'CC-BY-4.0', 'licenseReference': 'https://creativecommons.org/licenses/by/4.0/',
        'changes': 'Reviewed engineering changes', 'licenseConfirmed': True}
    store, draft, validation = candidate(tmp_path)
    draft.update(route='blender', sourceDeclaration=source_declaration(declaration))
    package = build_package(store, draft, validation)
    with zipfile.ZipFile(package) as archive:
        manifest = json.loads(archive.read('manifest.json'))
    assert manifest['license']['id'] == 'CC-BY-4.0'
    assert draft['sourceSha256'] in manifest['license']['source']
    assert manifest['sourceInfo']['provider'] == 'external-blend'
    assert manifest['sourceInfo']['sourceBlendSha256'] == draft['sourceSha256']
    assert manifest['sourceDeclaration'] == declaration
    store.save(draft)
    variant = store.duplicate(draft['id'], 'operator')
    assert variant['sourceDeclaration'] == declaration
    assert variant['sourceSha256'] is None and variant.get('generated') is None
    with pytest.raises(ModelingError):
        source_declaration({**declaration, 'licenseConfirmed': False})
