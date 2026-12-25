import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from app.road_templates import generate_road, validate_road_xodr
from app import pipeline

def test_three_templates_generate_and_validate():
    for template, roads in (("straight", 1), ("curve", 1), ("cross", 12)):
        result = generate_road(template, {})
        assert result["roads"] == roads
        assert result["validation"]["passed"], result["validation"]
        assert b"<OpenDRIVE>" in result["xodr"]
        assert result["validationLevel"] == "legacy-structural"
        assert result["standardValidation"]["passed"] is False
        assert validate_road_xodr(result["xodr"])["standardValidation"]["passed"] is False
        assert pipeline.validate_xodr(result["xodr"])["standardValidation"]["passed"] is False

def test_road_mu_recorded_in_lane_material():
    result = generate_road("straight", {"roadMu": 0.3})
    assert b'friction="0.3"' in result["xodr"]
    assert result["roadMu"] == 0.3

def test_cross_junction_connections():
    result = generate_road("cross", {"approachLengthM": 60})
    assert result["junctions"] == 1 and result["connections"] == 8

def test_bad_params_rejected():
    for template, params in (("straight", {"lengthM": 5}),
                             ("curve", {"lengthM": 2000, "radiusM": 30}),
                             ("cross", {"roadMu": 2}),
                             ("roundabout", {})):
        try:
            generate_road(template, params)
        except ValueError:
            pass
        else:
            raise AssertionError(template)

def test_tampered_xodr_fails_validation():
    raw = generate_road("straight", {})["xodr"].replace(b'length="200.000"', b'length="999.000"', 1)
    assert not validate_road_xodr(raw)["passed"]
