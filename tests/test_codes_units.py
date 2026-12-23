import pytest

from fhir_data_quality.codes import check_coding, is_valid_icd10, is_valid_loinc, is_valid_snomed
from fhir_data_quality.units import (
    convert_glucose, convert_temperature, convert_weight, normalized_value,
)
from conftest import make_observation


def test_loinc_format():
    for code in ["2345-7", "15074-8", "8310-5", "29463-7"]:
        assert is_valid_loinc(code), code
    for code in ["23457", "2345-77", "ABC-1", "", None, 2345]:
        assert not is_valid_loinc(code), code


def test_snomed_format():
    for code, ok in [("44054006", True), ("38341003", True), ("12345", False),
                     ("4405400A", False), ("", False)]:
        assert is_valid_snomed(code) is ok, code


def test_icd10_format():
    for code, ok in [("E11.9", True), ("I10", True), ("J45.909", True),
                     ("M1A.9XX0", True), ("11.9", False), ("E1", False),
                     ("e11.9", False), ("E11.", False)]:
        assert is_valid_icd10(code) is ok, code


def test_check_coding_dispatches_by_system():
    assert check_coding("http://loinc.org", "2345-7") is None
    assert "LOINC" in check_coding("http://loinc.org", "nope")
    assert "SNOMED" in check_coding("http://snomed.info/sct", "abc")
    assert "ICD-10" in check_coding("http://hl7.org/fhir/sid/icd-10-cm", "xyz")


def test_check_coding_unknown_system_not_gated():
    assert check_coding("http://www.nlm.nih.gov/research/umls/rxnorm", "6809") is None


def test_check_coding_missing_parts():
    assert check_coding(None, "2345-7")
    assert check_coding("http://loinc.org", None)


def test_glucose_conversion_both_ways():
    assert convert_glucose(7.0, "mmol/L") == pytest.approx(126.11, abs=0.01)
    assert convert_glucose(126.11, "mg/dL", "mmol/L") == pytest.approx(7.0, abs=0.01)
    assert convert_glucose(100, "mg/dL") == 100.0


def test_temperature_conversion():
    assert convert_temperature(98.6, "[degF]") == pytest.approx(37.0)
    assert convert_temperature(37.0, "Cel", "[degF]") == pytest.approx(98.6)
    assert convert_temperature(37.0, "Cel") == 37.0


def test_weight_conversion():
    assert convert_weight(154, "[lb_av]") == pytest.approx(69.85, abs=0.01)
    assert convert_weight(69.85, "kg", "lb") == pytest.approx(154.0, abs=0.1)


def test_unknown_unit_raises():
    for fn in (convert_glucose, convert_temperature, convert_weight):
        with pytest.raises(ValueError):
            fn(1.0, "furlongs")


def test_normalized_value_converts_mmol_glucose():
    obs = make_observation(valueQuantity={"value": 7.4, "unit": "mmol/L", "code": "mmol/L"})
    value, unit = normalized_value(obs)
    assert unit == "mg/dL"
    assert value == pytest.approx(133.3, abs=0.1)


def test_normalized_value_converts_fahrenheit_and_pounds():
    temp = make_observation(
        code={"coding": [{"system": "http://loinc.org", "code": "8310-5"}]},
        valueQuantity={"value": 101.3, "unit": "[degF]", "code": "[degF]"})
    assert normalized_value(temp) == (pytest.approx(38.5), "Cel")
    weight = make_observation(
        code={"coding": [{"system": "http://loinc.org", "code": "29463-7"}]},
        valueQuantity={"value": 200, "unit": "[lb_av]", "code": "[lb_av]"})
    assert normalized_value(weight)[0] == pytest.approx(90.72, abs=0.01)


def test_normalized_value_passthrough_and_non_numeric():
    other = make_observation(
        code={"coding": [{"system": "http://loinc.org", "code": "718-7"}]},
        valueQuantity={"value": 13.5, "unit": "g/dL", "code": "g/dL"})
    assert normalized_value(other) == (13.5, "g/dL")
    assert normalized_value(make_observation(valueQuantity={"value": "high"})) is None
    assert normalized_value({"resourceType": "Observation"}) is None
