import copy

import pytest


def make_patient(**overrides):
    patient = {
        "resourceType": "Patient", "id": "pat-1", "active": True,
        "identifier": [{"system": "http://synthetic.example/mrn", "value": "SYN-1"}],
        "name": [{"family": "Synthetic", "given": ["Sam"]}],
        "telecom": [{"system": "email", "value": "sam@example.invalid"}],
        "gender": "female", "birthDate": "1985-04-12",
        "address": [{"line": ["1 Synthetic Way"], "city": "Secaucus",
                     "state": "NJ", "postalCode": "07094", "country": "US"}],
    }
    patient.update(overrides)
    return patient


def make_observation(**overrides):
    obs = {
        "resourceType": "Observation", "id": "obs-1", "status": "final",
        "code": {"coding": [{"system": "http://loinc.org", "code": "2345-7",
                             "display": "Glucose"}]},
        "subject": {"reference": "Patient/pat-1"},
        "effectiveDateTime": "2026-03-01T09:15:00Z",
        "valueQuantity": {"value": 140.0, "unit": "mg/dL",
                          "system": "http://unitsofmeasure.org", "code": "mg/dL"},
    }
    obs.update(overrides)
    return obs


def make_condition(**overrides):
    condition = {
        "resourceType": "Condition", "id": "cond-1",
        "clinicalStatus": {"coding": [{
            "system": "http://terminology.hl7.org/CodeSystem/condition-clinical",
            "code": "active"}]},
        "code": {"coding": [{"system": "http://hl7.org/fhir/sid/icd-10-cm",
                             "code": "E11.9", "display": "Type 2 diabetes"}]},
        "subject": {"reference": "Patient/pat-1"},
        "onsetDateTime": "2025-01-01T08:00:00Z",
        "recordedDate": "2026-03-01T09:15:00Z",
    }
    condition.update(overrides)
    return condition


@pytest.fixture
def patient():
    return make_patient()


@pytest.fixture
def observation():
    return make_observation()


@pytest.fixture
def condition():
    return make_condition()


@pytest.fixture
def bundle(patient, observation, condition):
    return {"resourceType": "Bundle", "type": "collection",
            "entry": [{"resource": copy.deepcopy(r)}
                      for r in (patient, observation, condition)]}
