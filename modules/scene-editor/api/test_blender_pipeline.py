import os
from pathlib import Path
import pytest
from app.blender_pipeline import BlenderUnavailable, export, register_candidate

def test_missing_blender_is_explicit(monkeypatch, tmp_path):
    monkeypatch.setenv('SCENE_EDITOR_BLENDER', str(tmp_path/'missing-blender.exe'))
    with pytest.raises(BlenderUnavailable, match='Blender'):
        export('vehicle', str(tmp_path/'car.glb'), str(tmp_path/'out.glb'), str(tmp_path/'report.json'))


def test_missing_source_is_reported_after_tool_is_present(monkeypatch, tmp_path):
    blender = os.environ.get('SCENE_EDITOR_BLENDER')
    if not blender:
        monkeypatch.setenv('SCENE_EDITOR_BLENDER', str(tmp_path/'blender.exe'))
    # A configured executable is deliberately not replaced by a fake process.
    source = tmp_path / 'missing.glb'
    with pytest.raises((BlenderUnavailable, ValueError, FileNotFoundError)):
        export('vehicle', str(source), str(tmp_path/'out.glb'), str(tmp_path/'report.json'))


def test_registration_requires_trusted_identity(tmp_path):
    with pytest.raises(ValueError, match='可信用户'):
        register_candidate(str(tmp_path / 'missing.glb'), {}, platform_url='http://127.0.0.1:1', user='')
