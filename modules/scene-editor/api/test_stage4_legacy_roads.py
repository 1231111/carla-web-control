"""Legacy validation URLs cannot become a weaker road admission path."""
from hashlib import sha256
from app.pipeline import validate_xodr
from app.road_templates import generate_road
from test_road_routes import RAW
import pytest


@pytest.mark.parametrize("raw", [RAW.replace(b'length="120"', b'length="NaN"', 1),
    RAW.replace(b'<lane id="1" type="driving">', b'<lane id="1" type="driving"><border sOffset="0" a="3.5" b="0" c="0" d="0"/>'),
    RAW.replace(b'<header revMajor="1" revMinor="6"', b'<header revMajor="1" revMinor="8"')])
def test_old_url_rejects_nonfinite_outside_subset_and_unknown_standard(raw):
    result = validate_xodr(raw)
    assert result["passed"] is False and result["standardValidation"]["passed"] is False and result["engineVerified"] is False
    assert result["validationLevel"] == "xsd-and-semantic"


def test_old_validation_uses_full_schema_on_an_independent_valid_external_file():
    result = validate_xodr(RAW)
    assert result["passed"] and result["xsdPassed"] and result["structuralPassed"]
    assert result["sha256"] == sha256(RAW).hexdigest()


def test_legacy_artifact_bytes_stay_fixed_and_cannot_claim_standard_success():
    result = generate_road("cross", {})
    assert result["sha256"] == "66c0724380ce07cd3ea5dc331dc95f9adf19c87dbf41c60e4736af252b827617"
    assert result["connections"] == 8 and result["validation"]["passed"]
    assert result["validationLevel"] == "legacy-structural"
    assert result["standardValidation"]["passed"] is False
