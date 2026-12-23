import copy
import json
from datetime import date, datetime

import pytest

from fhir_data_quality import (
    build_cohort, cohort_to_csv, deidentify_bundle, deidentify_patient,
    generate_bundle, patient_shift_days,
)
from fhir_data_quality.units import GLUCOSE_LOINC
from fhir_data_quality.validation import bundle_resources
from conftest import make_condition, make_observation, make_patient

REF = date(2026, 12, 17)


def test_deidentify_patient_removes_direct_identifiers(patient):
    out = deidentify_patient(patient, reference_date=REF)
    for key in ("name", "telecom", "identifier"):
        assert key not in out
    address = out["address"][0]
    assert "line" not in address and "city" not in address
    assert address["postalCode"] == "070"
    assert address["state"] == "NJ"
    assert out["birthDate"] == "1985"
    assert out["id"] != patient["id"]
    serialized = json.dumps(out)
    assert "Synthetic" not in serialized and "SYN-1" not in serialized
    assert "07094" not in serialized and "1985-04-12" not in serialized


def test_age_over_89_generalized_to_90_plus():
    old = make_patient(birthDate="1930-06-01")  # 96 at REF
    out = deidentify_patient(old, reference_date=REF)
    assert "birthDate" not in out
    assert out["ageGroup"] == "90+"


def test_age_89_keeps_birth_year():
    patient = make_patient(birthDate="1937-12-17")  # exactly 89 at REF
    out = deidentify_patient(patient, reference_date=REF)
    assert out["birthDate"] == "1937"
    assert "ageGroup" not in out


def test_pseudonyms_stable_per_secret_and_differ_across_secrets(patient):
    a = deidentify_patient(patient, secret="s1", reference_date=REF)["id"]
    b = deidentify_patient(patient, secret="s1", reference_date=REF)["id"]
    c = deidentify_patient(patient, secret="s2", reference_date=REF)["id"]
    assert a == b != c


def test_shift_is_nonzero_bounded_and_patient_specific():
    shifts = {patient_shift_days("secret", f"pat-{i}") for i in range(50)}
    assert all(1 <= abs(s) <= 180 for s in shifts)
    assert len(shifts) > 20  # not one global offset


def test_bundle_deidentification_preserves_intervals_and_links(bundle):
    resources = bundle_resources(bundle)
    encounter = {
        "resourceType": "Encounter", "id": "enc-1", "status": "finished",
        "class": {"code": "AMB"}, "subject": {"reference": "Patient/pat-1"},
        "period": {"start": "2026-03-01T09:00:00Z", "end": "2026-03-01T09:45:00Z"},
    }
    resources.append(encounter)
    original = copy.deepcopy(resources)
    out = bundle_resources(deidentify_bundle(resources, reference_date=REF))
    assert resources == original  # input untouched

    by_type = {r["resourceType"]: r for r in out}
    patient_id = by_type["Patient"]["id"]
    # References rewritten to the pseudonym and still resolve.
    assert by_type["Observation"]["subject"]["reference"] == f"Patient/{patient_id}"
    assert by_type["Condition"]["subject"]["reference"] == f"Patient/{patient_id}"
    # Event dates moved, but the encounter->observation interval is intact.
    obs_time = datetime.fromisoformat(
        by_type["Observation"]["effectiveDateTime"].replace("Z", "+00:00"))
    enc_start = datetime.fromisoformat(
        by_type["Encounter"]["period"]["start"].replace("Z", "+00:00"))
    assert (obs_time - enc_start).total_seconds() == 15 * 60
    assert by_type["Observation"]["effectiveDateTime"] != "2026-03-01T09:15:00Z"
    # No identifiers anywhere in the output.
    serialized = json.dumps(out)
    for leak in ("Synthetic", "SYN-1", "example.invalid", "07094", "1985-04-12"):
        assert leak not in serialized


def test_year_mode_generalizes_event_dates(bundle):
    out = bundle_resources(deidentify_bundle(bundle, reference_date=REF,
                                             date_mode="year"))
    obs = next(r for r in out if r["resourceType"] == "Observation")
    assert obs["effectiveDateTime"] == "2026"
    with pytest.raises(ValueError):
        deidentify_bundle(bundle, date_mode="shuffle")


def test_deidentified_synthetic_bundle_has_no_mrn_or_names():
    bundle, _ = generate_bundle(n_patients=40, seed=21)
    out = deidentify_bundle(bundle, reference_date=REF)
    serialized = json.dumps(out)
    assert "SYN-" not in serialized
    assert "example.invalid" not in serialized
    assert "Synthetic Way" not in serialized
    for resource in bundle_resources(out):
        assert "identifier" not in resource and "telecom" not in resource
        if resource["resourceType"] == "Patient":
            assert "name" not in resource
            birth = resource.get("birthDate")
            assert birth is None or len(birth) == 4


def _cohort_bundle():
    resources = [
        make_patient(id="pat-a"),                       # diabetic, mmol/L lab
        make_condition(id="cond-a", subject={"reference": "Patient/pat-a"}),
        make_observation(id="obs-a", subject={"reference": "Patient/pat-a"},
                         valueQuantity={"value": 7.4, "unit": "mmol/L",
                                        "code": "mmol/L"}),
        make_patient(id="pat-b"),                       # diabetic, low glucose
        make_condition(id="cond-b", subject={"reference": "Patient/pat-b"}),
        make_observation(id="obs-b", subject={"reference": "Patient/pat-b"},
                         valueQuantity={"value": 110.0, "unit": "mg/dL",
                                        "code": "mg/dL"}),
        make_patient(id="pat-c"),                       # high glucose, no diabetes
        make_observation(id="obs-c", subject={"reference": "Patient/pat-c"},
                         valueQuantity={"value": 300.0, "unit": "mg/dL",
                                        "code": "mg/dL"}),
    ]
    return resources


def test_cohort_normalizes_units_before_thresholding():
    rows = build_cohort(_cohort_bundle(), condition_code="E11.9",
                        lab_code=GLUCOSE_LOINC, lab_threshold=126.0)
    # 7.4 mmol/L = ~133 mg/dL qualifies; 110 mg/dL and the non-diabetic do not.
    assert [r["patient_id"] for r in rows] == ["pat-a"]
    assert rows[0]["lab_value"] == pytest.approx(133.3, abs=0.1)
    assert rows[0]["lab_unit"] == "mg/dL"
    assert rows[0]["birth_year"] == "1985"


def test_cohort_comparators_and_extreme_value():
    resources = _cohort_bundle() + [
        make_observation(id="obs-a2", subject={"reference": "Patient/pat-a"},
                         effectiveDateTime="2026-04-01T09:15:00Z",
                         valueQuantity={"value": 200.0, "unit": "mg/dL",
                                        "code": "mg/dL"}),
    ]
    rows = build_cohort(resources, condition_code="E11.9",
                        lab_code=GLUCOSE_LOINC, lab_threshold=126.0)
    assert rows[0]["lab_value"] == 200.0  # most extreme qualifying value
    low = build_cohort(resources, condition_code="E11.9", lab_code=GLUCOSE_LOINC,
                       lab_threshold=126.0, comparator="<")
    assert [r["patient_id"] for r in low] == ["pat-b"]
    with pytest.raises(ValueError):
        build_cohort(resources, condition_code="E11.9", lab_code=GLUCOSE_LOINC,
                     lab_threshold=1, comparator="!=")


def test_cohort_on_synthetic_bundle_and_csv():
    bundle, _ = generate_bundle(n_patients=200, seed=42)
    rows = build_cohort(bundle, condition_code="E11.9", lab_code=GLUCOSE_LOINC,
                        lab_threshold=126.0)
    assert rows  # diabetes is common in the synthetic population
    assert all(r["lab_value"] >= 126.0 for r in rows)
    assert [r["patient_id"] for r in rows] == sorted(r["patient_id"] for r in rows)
    csv_text = cohort_to_csv(rows)
    lines = csv_text.splitlines()
    assert lines[0] == ("patient_id,gender,birth_year,condition_code,"
                        "lab_code,lab_value,lab_unit,lab_date")
    assert len(lines) == len(rows) + 1
