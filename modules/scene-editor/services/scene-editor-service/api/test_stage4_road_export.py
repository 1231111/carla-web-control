"""Actual material intervals survive standard export and independent ZIP readback."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile
from xml.etree import ElementTree as ET

import pytest

from app.authoring_import import validate_import_bundle
from app.export_contract import ExportError
from app.road_friction import actual_surface, derive_surface
from app.roadgen_validate import inspect_xodr
from app.schemas import FrictionSegment, RoadReference
from app.xosc_export import export_bundle
from test_road_routes import RAW, ROAD
from test_xosc_export import payload, rehash


def bound(raw, reference):
    value = payload()
    road = reference.model_dump(mode="json", exclude_none=True)
    value.update(road=road, roadBytes=raw.hex())
    value["document"]["road"] = deepcopy(road)
    return rehash(value)


@pytest.mark.parametrize("intervals", [[], [(0, 120, .8)], [(10, 30, .3)], [(10, 30, .3), (30, 40, .5)]])
def test_declared_materials_export_byte_exactly_and_zip_recompile_checks_full_closure(intervals):
    requested = [FrictionSegment(roadId="0", startM=float(a), endM=float(b), roadMu=mu) for a, b, mu in intervals]
    raw, road, validation, _ = derive_surface(RAW, RoadReference.model_validate(ROAD), .8, requested)
    assert validation["passed"] and inspect_xodr(raw, road)[0]["passed"]
    value = bound(raw, road)
    bundle, manifest = export_bundle(value)
    assert manifest["validation"]["xsdPassed"] is True
    assert manifest["sceneDocument"]["road"]["segments"] == road.model_dump(mode="json")["segments"]
    assert manifest["frictionSemantics"]["nativeContactMaterialVerified"] is False
    with ZipFile(BytesIO(bundle)) as archive:
        assert archive.read("road.xodr") == raw
        xml = ET.fromstring(archive.read("scene.xosc"))
        assert float(xml.find(".//RoadCondition").get("frictionScaleFactor")) == 1.0
    admitted = validate_import_bundle(bundle)
    assert admitted["roadSha256"] == sha256(raw).hexdigest()
    assert admitted["authorityVerified"] is False and admitted["engineVerified"] is False


def test_uniform_material_loaded_as_explicit_intervals_is_still_exportable():
    road, _, _ = actual_surface(RAW)
    assert [(r.startM, r.endM, r.roadMu) for r in road.segments] == [(0, 120, .8)]
    bundle, _ = export_bundle(bound(RAW, road))
    assert validate_import_bundle(bundle)["roadSha256"] == sha256(RAW).hexdigest()


@pytest.mark.parametrize("mutate", ["missing-material", "lane-mismatch", "interval-mismatch", "missing-road", "empty-network"])
def test_recomputed_document_and_source_hashes_cannot_hide_material_conflict(mutate):
    raw, reference, _, _ = derive_surface(RAW, RoadReference.model_validate(ROAD), .8,
        [FrictionSegment(roadId="0", startM=10.0, endM=30.0, roadMu=.3)])
    road = reference.model_dump(mode="json", exclude_none=True)
    if mutate == "missing-material": raw = raw.replace(b'<material sOffset="10" friction="0.29999999999999999"/>', b'')
    elif mutate == "lane-mismatch": raw = raw.replace(b'friction="0.29999999999999999"', b'friction="0.4"', 1)
    elif mutate == "interval-mismatch": road["segments"][1]["roadMu"] = .4
    elif mutate == "missing-road": road["segments"][1]["roadId"] = "99"
    else: raw = b'<OpenDRIVE><header revMajor="1" revMinor="6"/></OpenDRIVE>'
    if mutate in {"missing-material", "lane-mismatch"}:
        assert raw != derive_surface(RAW, RoadReference.model_validate(ROAD), .8,
            [FrictionSegment(roadId="0", startM=10.0, endM=30.0, roadMu=.3)])[0]
    digest = sha256(raw).hexdigest(); road.update(fileSha256=digest, sourceFileId=digest)
    value = payload(); value.update(road=road, roadBytes=raw.hex()); value["document"]["road"] = deepcopy(road)
    with pytest.raises(ExportError) as rejected: export_bundle(rehash(value))
    assert rejected.value.code in {"road_material_mismatch", "invalid_document"}
