from fhir_data_quality import validate_resource
from conftest import make_condition, make_observation, make_patient


def categories(resource):
    return [i.category for i in validate_resource(resource)]


def test_valid_resources_have_no_issues(patient, observation, condition):
    assert validate_resource(patient) == []
    assert validate_resource(observation) == []
    assert validate_resource(condition) == []


def test_missing_required_field():
    patient = make_patient()
    del patient["gender"]
    issues = validate_resource(patient)
    assert [i.category for i in issues] == ["missing_required"]
    assert issues[0].path == "Patient.gender"


def test_invalid_gender_enum():
    assert "invalid_enum" in categories(make_patient(gender="F"))


def test_invalid_observation_status_enum():
    assert "invalid_enum" in categories(make_observation(status="done"))


def test_wrong_scalar_type():
    assert "invalid_type" in categories(make_patient(active="yes"))
    assert "invalid_type" in categories(make_patient(gender=3))


def test_name_cardinality():
    assert "invalid_cardinality" in categories(make_patient(name={"family": "X"}))
    assert "invalid_cardinality" in categories(make_patient(name=[]))


def test_name_requires_family():
    assert "missing_required" in categories(make_patient(name=[{"given": ["Sam"]}]))


def test_invalid_birth_date():
    assert "invalid_date" in categories(make_patient(birthDate="04/12/1985"))
    assert "invalid_date" in categories(make_patient(birthDate="1985-13-01"))


def test_invalid_id_pattern():
    assert "invalid_id" in categories(make_patient(id="pat 1!"))


def test_bad_postal_code_is_warning():
    issues = validate_resource(make_patient(
        address=[{"state": "NJ", "postalCode": "0709"}]))
    assert [(i.severity, i.category) for i in issues] == [("warning", "invalid_postal_code")]


def test_reference_format_enforced():
    for bad in ["pat-1", "Patient", "patient/pat-1", "/pat-1", "Patient/"]:
        obs = make_observation(subject={"reference": bad})
        assert "invalid_reference" in categories(obs), bad


def test_bad_loinc_code_in_observation():
    obs = make_observation(code={"coding": [{"system": "http://loinc.org",
                                             "code": "GLUCOSE"}]})
    assert "invalid_code_format" in categories(obs)


def test_bad_icd10_code_in_condition():
    cond = make_condition(code={"coding": [{
        "system": "http://hl7.org/fhir/sid/icd-10-cm", "code": "diabetes"}]})
    assert "invalid_code_format" in categories(cond)


def test_snomed_condition_code_accepted_and_gated():
    good = make_condition(code={"coding": [{"system": "http://snomed.info/sct",
                                            "code": "44054006"}]})
    assert validate_resource(good) == []
    bad = make_condition(code={"coding": [{"system": "http://snomed.info/sct",
                                           "code": "DM2"}]})
    assert "invalid_code_format" in categories(bad)


def test_codeable_concept_needs_coding():
    assert "missing_required" in categories(make_observation(code={"text": "glucose"}))


def test_clinical_status_value_set():
    cond = make_condition(clinicalStatus={"coding": [{
        "system": "http://terminology.hl7.org/CodeSystem/condition-clinical",
        "code": "cured"}]})
    assert "invalid_enum" in categories(cond)


def test_quantity_needs_numeric_value_and_unit():
    assert "invalid_type" in categories(
        make_observation(valueQuantity={"value": "high", "unit": "mg/dL"}))
    assert "missing_required" in categories(
        make_observation(valueQuantity={"value": 140.0}))


def test_invalid_datetime():
    assert "invalid_datetime" in categories(
        make_observation(effectiveDateTime="2026-03-01"))  # date, not dateTime
    assert "invalid_datetime" in categories(
        make_observation(effectiveDateTime="yesterday"))


def test_encounter_period_order_and_class():
    encounter = {
        "resourceType": "Encounter", "id": "enc-1", "status": "finished",
        "class": {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode",
                  "code": "AMB"},
        "subject": {"reference": "Patient/pat-1"},
        "period": {"start": "2026-03-01T10:00:00Z", "end": "2026-03-01T09:00:00Z"},
    }
    assert "invalid_period" in categories(encounter)
    encounter["period"]["end"] = "2026-03-01T11:00:00Z"
    encounter["class"] = {"system": "x"}
    assert "missing_required" in categories(encounter)


def test_medication_request_profile():
    med = {
        "resourceType": "MedicationRequest", "id": "med-1", "status": "active",
        "intent": "order",
        "medicationCodeableConcept": {"coding": [{
            "system": "http://www.nlm.nih.gov/research/umls/rxnorm", "code": "6809"}]},
        "subject": {"reference": "Patient/pat-1"},
        "authoredOn": "2026-03-01T09:15:00Z",
    }
    assert validate_resource(med) == []
    med["intent"] = "whenever"
    assert "invalid_enum" in categories(med)


def test_unsupported_and_non_dict_resources():
    assert categories({"resourceType": "ImagingStudy", "id": "x"}) == \
        ["unsupported_resource_type"]
    assert categories("not a resource") == ["invalid_type"]
    assert categories({}) == ["unsupported_resource_type"]
