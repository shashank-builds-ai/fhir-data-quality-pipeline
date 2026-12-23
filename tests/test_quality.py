import copy

import pytest

from fhir_data_quality import generate_bundle, quality_report, validate_bundle
from fhir_data_quality.quality import check_referential_integrity, find_duplicates
from fhir_data_quality.validation import bundle_resources
from conftest import make_observation, make_patient


def test_clean_synthetic_bundle_has_zero_issues():
    bundle, manifest = generate_bundle(n_patients=60, seed=123)
    assert manifest == []
    assert validate_bundle(bundle) == []


def test_generator_is_deterministic_per_seed():
    first, _ = generate_bundle(n_patients=10, seed=9)
    second, _ = generate_bundle(n_patients=10, seed=9)
    third, _ = generate_bundle(n_patients=10, seed=10)
    assert first == second
    assert first != third


def test_generator_covers_all_resource_types():
    bundle, _ = generate_bundle(n_patients=30, seed=3)
    types = {r["resourceType"] for r in bundle_resources(bundle)}
    assert types == {"Patient", "Observation", "Encounter",
                     "Condition", "MedicationRequest"}


def test_each_defect_kind_is_detected():
    expected = {"missing_field": "missing_required",
                "bad_code": "invalid_code_format",
                "duplicate": "duplicate_observation",
                "orphan_reference": "orphan_reference",
                "invalid_enum": "invalid_enum"}
    for kind, category in expected.items():
        bundle, manifest = generate_bundle(n_patients=40, seed=5, defects={kind: 6})
        assert len(manifest) == 6
        found = {(i.category, i.resource_id) for i in validate_bundle(bundle)}
        for defect in manifest:
            assert defect.expected_category == category
            assert (category, defect.resource_id) in found


def test_all_defects_together_fully_detected():
    defects = {kind: 10 for kind in
               ("missing_field", "bad_code", "duplicate",
                "orphan_reference", "invalid_enum")}
    bundle, manifest = generate_bundle(n_patients=100, seed=42, defects=defects)
    issues = validate_bundle(bundle)
    found = {(i.category, i.resource_id) for i in issues}
    assert all((d.expected_category, d.resource_id) in found for d in manifest)
    assert len(issues) == len(manifest)  # no false positives on top


def test_unknown_or_excessive_defects_raise():
    with pytest.raises(ValueError):
        generate_bundle(n_patients=5, defects={"typo_kind": 1})
    with pytest.raises(ValueError):
        generate_bundle(n_patients=2, defects={"duplicate": 500})
    with pytest.raises(ValueError):
        generate_bundle(n_patients=0)


def test_duplicate_resource_id_detected():
    resources = [make_patient(), make_patient()]
    issues = find_duplicates(resources)
    assert [i.category for i in issues] == ["duplicate_resource"]


def test_duplicate_observation_same_patient_code_time():
    first, second = make_observation(), make_observation(id="obs-2")
    issues = find_duplicates([first, second])
    assert [i.category for i in issues] == ["duplicate_observation"]
    # Different timestamp -> not a duplicate.
    second["effectiveDateTime"] = "2026-03-02T09:15:00Z"
    assert find_duplicates([first, second]) == []


def test_orphan_reference_detected_and_resolved():
    obs = make_observation()
    assert [i.category for i in check_referential_integrity([obs])] == ["orphan_reference"]
    assert check_referential_integrity([make_patient(), obs]) == []


def test_quality_report_clean_scores_are_one():
    bundle, _ = generate_bundle(n_patients=25, seed=11)
    report = quality_report(bundle)
    assert report["overall"]["issues"] == 0
    for scores in report["by_resource_type"].values():
        assert scores["completeness"] == scores["validity"] == scores["conformance"] == 1.0


def test_quality_report_dirty_scores_drop():
    bundle, _ = generate_bundle(
        n_patients=50, seed=11,
        defects={"missing_field": 10, "bad_code": 10, "invalid_enum": 10})
    report = quality_report(bundle)
    overall = report["overall"]
    assert overall["errors"] == 30
    assert overall["completeness"] < 1.0
    assert overall["validity"] < 1.0
    assert overall["conformance"] < 1.0
    assert overall["issue_categories"]["invalid_code_format"] == 10


def test_completeness_is_required_field_coverage(bundle):
    resources = bundle_resources(bundle)
    patient = next(r for r in resources if r["resourceType"] == "Patient")
    del patient["gender"]  # 1 of 4 required Patient fields missing
    report = quality_report(resources)
    assert report["by_resource_type"]["Patient"]["completeness"] == pytest.approx(0.75)
    assert report["by_resource_type"]["Patient"]["validity"] == 0.0
    assert report["by_resource_type"]["Observation"]["validity"] == 1.0


def test_validate_bundle_accepts_list_and_bundle(bundle):
    assert validate_bundle(bundle) == validate_bundle(bundle_resources(bundle)) == []
    dirty = copy.deepcopy(bundle)
    dirty["entry"][1]["resource"]["subject"] = {"reference": "Patient/ghost-1"}
    assert [i.category for i in validate_bundle(dirty)] == ["orphan_reference"]
