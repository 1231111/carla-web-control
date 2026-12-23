"""Real HTTP compilation with isolated authority/runner fixtures, never CARLA.

The runner below is the existing controlled software fixture. These tests prove
byte/hash identity across HTTP routes, not actual esmini readiness or execution.
"""
from datetime import datetime
from io import BytesIO
import json
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from app import xosc_export
from app.export_contract import ExportError, digest_bytes
from app.authoritative_export import version_generated_at
from test_authoritative_export import REFERENCE, VERSION_PATH, Platform
from test_tool_job_routes import ControlledRunner, HEADERS, SUBMIT, await_terminal, running_api


@pytest.mark.parametrize("stamp,expected", [
    ("2026-12-22T12:00:00.123456+00:00", "2026-12-22T12:00:00.123456+00:00"),
    ("2026-12-22T20:00:00.123456+08:00", "2026-12-22T12:00:00.123456+00:00"),
    ("2026-12-22T06:30:00.123456-05:30", "2026-12-22T12:00:00.123456+00:00"),
    ("2026-12-22T12:00:00Z", "2026-12-22T12:00:00.000000+00:00"),
    ("2024-02-29T00:00:00.1+00:00", "2024-02-29T00:00:00.100000+00:00"),
])
def test_authority_timestamp_is_explicit_timezone_and_canonical_utc(stamp, expected):
    assert version_generated_at(stamp) == expected


@pytest.mark.parametrize("stamp", [
    None, "", True, 0, [], {}, "2026-12-22T12:00:00", "2026-12-22", "not-a-date",
    "2023-02-29T12:00:00Z", "2026-13-22T12:00:00Z", "2026-12-22T24:00:00Z",
    "2026-12-22T12:60:00Z", "2026-12-22T12:00:00+24:00", "2026-12-22T12:00:00+08:60",
    "2026-12-22T12:00:00-08:99", "2026-12-22T12:00:00.1234567Z",
    "2026-12-22 12:00:00Z", "2026-12-22T12:00:00Z ", "0001-01-01T00:00:00+01:00",
])
def test_missing_or_invalid_version_timestamp_is_not_replaced_with_a_guess(stamp):
    with pytest.raises(ExportError) as error:
        version_generated_at(stamp)
    assert error.value.code == "invalid_version_created_at"
    assert error.value.path == "version.createdAt" and error.value.status == 409


@pytest.mark.parametrize("mode", ["missing", "null", "naive", "calendar", "offset", "offset-minutes"])
@pytest.mark.parametrize("route", ["/api/v1/scene-export/validate", "/api/v1/scene-export/bundle",
                                   "/api/v1/scene-export/esmini", "/api/v1/scene-pipeline/export-xosc"])
def test_all_authority_http_paths_reject_bad_created_at_before_asset_or_job_admission(monkeypatch, mode, route):
    runner = ControlledRunner()
    with running_api(monkeypatch, runner) as (client, platform, _):
        if mode == "missing":
            del platform.version["createdAt"]
        else:
            platform.version["createdAt"] = {"null": None, "naive": "2026-12-22T12:00:00",
                                            "calendar": "2023-02-29T12:00:00Z",
                                            "offset": "2026-12-22T12:00:00+24:00",
                                            "offset-minutes": "2026-12-22T12:00:00+08:60"}[mode]
        result = client.post(route, json=REFERENCE, headers=HEADERS)
        assert result.status_code == 409, result.text
        assert result.json()["code"] == "invalid_version_created_at"
        assert result.json()["documentPath"] == "version.createdAt"
        assert [request.url.path for request in platform.calls] == [VERSION_PATH]
        assert runner.calls == [] and client.app.state.scene_tool_jobs._active is None


def test_resolver_keeps_created_at_distinct_from_scene_environment_time(monkeypatch):
    from app import roadgen_validate
    monkeypatch.setattr(roadgen_validate, "inspect_xodr", lambda *_args: None)
    platform = Platform()
    platform.version["createdAt"] = "2026-12-22T20:00:00.123456+08:00"
    resolved = platform.resolve()
    assert resolved["generatedAt"] == "2026-12-22T12:00:00.123456+00:00"
    assert resolved["document"]["environment"]["clockTime"] == "12:00"
    # Missing time is rejected even though the scene has another date/time.
    del platform.version["createdAt"]
    with pytest.raises(ExportError, match="创建时间"):
        platform.resolve()


def test_validate_bundle_esmini_and_compatibility_url_share_actual_compiled_xosc_bytes(monkeypatch):
    class NoWallClock(datetime):
        @classmethod
        def now(cls, tz=None):
            raise AssertionError("HTTP authority compilation must never invent its current generation time")

    monkeypatch.setattr(xosc_export, "datetime", NoWallClock)
    runner = ControlledRunner()
    with running_api(monkeypatch, runner) as (client, platform, _):
        platform.version["createdAt"] = "2026-12-22T20:00:00.123456+08:00"
        expected_time = "2026-12-22T12:00:00.123456+00:00"
        checked = client.post("/api/v1/scene-export/validate", json=REFERENCE, headers=HEADERS)
        assert checked.status_code == 200, checked.text
        sha = checked.json()["export"]["sha256"]
        assert checked.json()["validation"]["xsdPassed"] is True

        downloaded = client.post("/api/v1/scene-export/bundle", json=REFERENCE, headers=HEADERS)
        assert downloaded.status_code == 200, downloaded.text
        with ZipFile(BytesIO(downloaded.content)) as archive:
            raw = archive.read("scene.xosc")
            manifest = json.loads(archive.read("manifest.json"))
            assert archive.testzip() is None
        assert digest_bytes(raw) == sha == downloaded.headers["X-Scene-Xosc-Sha256"]
        assert manifest["members"]["scene.xosc"] == sha
        assert manifest["generator"]["generatedAt"] == expected_time
        assert ET.fromstring(raw).find("FileHeader").get("date") == expected_time

        legacy = client.post("/api/v1/scene-pipeline/export-xosc", json=REFERENCE, headers=HEADERS)
        assert legacy.status_code == 200 and legacy.content == raw
        checked_again = client.post("/api/v1/scene-export/validate", json=REFERENCE, headers=HEADERS)
        assert checked_again.status_code == 200 and checked_again.json()["export"]["sha256"] == sha

        accepted = client.post(SUBMIT, json=REFERENCE, headers=HEADERS)
        assert accepted.status_code == 202, accepted.text
        job = accepted.json()
        assert job["inputSha256"] == sha and runner.started.wait(1)
        assert runner.calls[0][0] == raw
        cancel = client.post(job["cancelUrl"], headers=HEADERS)
        assert cancel.status_code == 200
        finished = await_terminal(client, job)
        assert finished["status"] == "CANCELLED" and finished["cleanupConfirmed"] is True
        assert finished["inputSha256"] == sha
        assert all(request.method == "GET" for request in platform.calls)


def test_distinct_immutable_version_timestamps_are_not_silently_merged(monkeypatch):
    runner = ControlledRunner()
    with running_api(monkeypatch, runner) as (client, platform, _):
        first = client.post("/api/v1/scene-export/bundle", json=REFERENCE, headers=HEADERS)
        assert first.status_code == 200
        platform.version["createdAt"] = "2026-12-22T12:00:01.123456+00:00"
        second = client.post("/api/v1/scene-export/bundle", json=REFERENCE, headers=HEADERS)
        assert second.status_code == 200
        assert second.headers["X-Scene-Xosc-Sha256"] != first.headers["X-Scene-Xosc-Sha256"]
