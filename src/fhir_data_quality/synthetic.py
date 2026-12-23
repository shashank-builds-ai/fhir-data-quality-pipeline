"""Seeded synthetic FHIR bundle generator with injectable defects.

Every person here is invented: names from small fixed lists, MRNs prefixed
``SYN-``, emails on ``example.invalid``, 555 phone numbers. No real PHI.

Defect injection is what makes the quality gates demonstrable: ask for N
defects of each kind and you get back a manifest of exactly what was broken,
so detection rate is measured against ground truth, not vibes.
"""

from __future__ import annotations

import copy
import random
from dataclasses import dataclass
from datetime import date, timedelta

from .codes import ICD10_SYSTEM, LOINC_SYSTEM, SNOMED_SYSTEM, UCUM_SYSTEM
from .units import GLUCOSE_LOINC, TEMPERATURE_LOINC, WEIGHT_LOINC, convert_glucose

RXNORM_SYSTEM = "http://www.nlm.nih.gov/research/umls/rxnorm"
CLINICAL_STATUS_SYSTEM = "http://terminology.hl7.org/CodeSystem/condition-clinical"

_FIRST = ["Ada", "Ben", "Cora", "Dev", "Elif", "Finn", "Gia", "Hugo",
          "Ines", "Jay", "Kira", "Liam", "Mira", "Noah", "Oona", "Piotr"]
_LAST = ["Alvarez", "Brown", "Chen", "Das", "Evans", "Farah", "Gomez",
         "Haddad", "Iversen", "Johnson", "Kaur", "Lopez", "Mensah", "Novak"]
_CONDITIONS = [
    # (icd10, snomed, display, probability, medication rxnorm, med display)
    ("E11.9", "44054006", "Type 2 diabetes mellitus", 0.45, "6809", "Metformin"),
    ("I10", "38341003", "Essential hypertension", 0.40, "29046", "Lisinopril"),
    ("E78.5", "55822004", "Hyperlipidemia", 0.30, "83367", "Atorvastatin"),
    ("J45.909", "195967001", "Asthma", 0.15, "435", "Albuterol"),
]
_ZIPS = ["07094", "10001", "60614", "90210", "02118", "30303", "73301", "98101"]
_CITIES = [("Secaucus", "NJ"), ("New York", "NY"), ("Chicago", "IL"),
           ("Beverly Hills", "CA"), ("Boston", "MA"), ("Atlanta", "GA"),
           ("Austin", "TX"), ("Seattle", "WA")]

DEFECT_KINDS = ("missing_field", "bad_code", "duplicate",
                "orphan_reference", "invalid_enum")
_EXPECTED_CATEGORY = {
    "missing_field": "missing_required",
    "bad_code": "invalid_code_format",
    "duplicate": "duplicate_observation",
    "orphan_reference": "orphan_reference",
    "invalid_enum": "invalid_enum",
}


@dataclass(frozen=True)
class Defect:
    kind: str
    expected_category: str
    resource_type: str
    resource_id: str
    detail: str


def _coding(system, code, display):
    return {"system": system, "code": code, "display": display}


def _observation(oid, pid, encounter_id, loinc, display, value, unit, when):
    return {
        "resourceType": "Observation", "id": oid, "status": "final",
        "code": {"coding": [_coding(LOINC_SYSTEM, loinc, display)]},
        "subject": {"reference": f"Patient/{pid}"},
        "encounter": {"reference": f"Encounter/{encounter_id}"},
        "effectiveDateTime": when,
        "valueQuantity": {"value": round(value, 2), "unit": unit,
                          "system": UCUM_SYSTEM, "code": unit},
    }


def generate_bundle(n_patients: int = 50, seed: int = 42,
                    defects: dict[str, int] | None = None
                    ) -> tuple[dict, list[Defect]]:
    """Return (Bundle dict, defect manifest). Clean unless defects requested."""
    if n_patients < 1:
        raise ValueError("n_patients must be >= 1")
    rng = random.Random(seed)
    resources: list[dict] = []
    base_day = date(2026, 1, 5)

    for i in range(1, n_patients + 1):
        pid = f"pat-{i:05d}"
        first, last = rng.choice(_FIRST), rng.choice(_LAST)
        # A few very old patients so the 90+ generalization has something to do.
        birth_year = rng.randint(1930, 1936) if rng.random() < 0.04 \
            else rng.randint(1945, 2005)
        birth = date(birth_year, rng.randint(1, 12), rng.randint(1, 28))
        city, state = rng.choice(_CITIES)
        resources.append({
            "resourceType": "Patient", "id": pid, "active": True,
            "identifier": [{"system": "http://synthetic.example/mrn",
                            "value": f"SYN-{100000 + i}"}],
            "name": [{"family": last, "given": [first]}],
            "telecom": [
                {"system": "email", "value": f"{first.lower()}.{last.lower()}{i}@example.invalid"},
                {"system": "phone", "value": f"555-01{i % 100:02d}"},
            ],
            "gender": rng.choice(["male", "female", "male", "female", "other"]),
            "birthDate": birth.isoformat(),
            "address": [{"line": [f"{rng.randint(1, 999)} Synthetic Way"],
                         "city": city, "state": state,
                         "postalCode": rng.choice(_ZIPS), "country": "US"}],
        })

        visit = base_day + timedelta(days=rng.randint(0, 300))
        encounter_id = f"enc-{i:05d}"
        resources.append({
            "resourceType": "Encounter", "id": encounter_id, "status": "finished",
            "class": _coding("http://terminology.hl7.org/CodeSystem/v3-ActCode",
                             "AMB", "ambulatory"),
            "subject": {"reference": f"Patient/{pid}"},
            "period": {"start": f"{visit.isoformat()}T09:00:00Z",
                       "end": f"{visit.isoformat()}T09:45:00Z"},
        })
        when = f"{visit.isoformat()}T09:15:00Z"

        chosen = [c for c in _CONDITIONS if rng.random() < c[3]] or [_CONDITIONS[1]]
        diabetic = any(c[0] == "E11.9" for c in chosen)
        for j, (icd10, snomed, display, _p, rxnorm, med) in enumerate(chosen):
            use_snomed = rng.random() < 0.3
            resources.append({
                "resourceType": "Condition", "id": f"cond-{i:05d}-{j}",
                "clinicalStatus": {"coding": [_coding(CLINICAL_STATUS_SYSTEM,
                                                      "active", "Active")]},
                "code": {"coding": [_coding(SNOMED_SYSTEM if use_snomed else ICD10_SYSTEM,
                                            snomed if use_snomed else icd10, display)]},
                "subject": {"reference": f"Patient/{pid}"},
                "encounter": {"reference": f"Encounter/{encounter_id}"},
                "onsetDateTime": f"{(visit - timedelta(days=rng.randint(30, 900))).isoformat()}T08:00:00Z",
                "recordedDate": when,
            })
            resources.append({
                "resourceType": "MedicationRequest", "id": f"med-{i:05d}-{j}",
                "status": "active", "intent": "order",
                "medicationCodeableConcept": {"coding": [_coding(RXNORM_SYSTEM, rxnorm, med)]},
                "subject": {"reference": f"Patient/{pid}"},
                "encounter": {"reference": f"Encounter/{encounter_id}"},
                "authoredOn": when,
                "dosageInstruction": [{"text": "Take as directed (synthetic)"}],
            })

        glucose_mgdl = rng.gauss(165, 35) if diabetic else rng.gauss(95, 12)
        glucose_mgdl = min(320.0, max(65.0, glucose_mgdl))
        if rng.random() < 0.35:  # some sites report mmol/L
            g_value, g_unit = convert_glucose(glucose_mgdl, "mg/dL", "mmol/L"), "mmol/L"
        else:
            g_value, g_unit = glucose_mgdl, "mg/dL"
        resources.append(_observation(f"obs-{i:05d}-glu", pid, encounter_id,
                                      GLUCOSE_LOINC, "Glucose [Mass/volume] in Serum or Plasma",
                                      g_value, g_unit, when))
        temp_c = min(39.5, max(36.0, rng.gauss(36.8, 0.4)))
        if rng.random() < 0.5:
            t_value, t_unit = temp_c * 9 / 5 + 32, "[degF]"
        else:
            t_value, t_unit = temp_c, "Cel"
        resources.append(_observation(f"obs-{i:05d}-tmp", pid, encounter_id,
                                      TEMPERATURE_LOINC, "Body temperature",
                                      t_value, t_unit, when))
        weight_kg = min(140.0, max(45.0, rng.gauss(78, 16)))
        if rng.random() < 0.5:
            w_value, w_unit = weight_kg / 0.45359237, "[lb_av]"
        else:
            w_value, w_unit = weight_kg, "kg"
        resources.append(_observation(f"obs-{i:05d}-wgt", pid, encounter_id,
                                      WEIGHT_LOINC, "Body weight",
                                      w_value, w_unit, when))

    manifest = _inject_defects(resources, defects or {}, rng)
    bundle = {"resourceType": "Bundle", "type": "collection",
              "entry": [{"resource": r} for r in resources]}
    return bundle, manifest


def _inject_defects(resources: list[dict], defects: dict[str, int],
                    rng: random.Random) -> list[Defect]:
    unknown = set(defects) - set(DEFECT_KINDS)
    if unknown:
        raise ValueError(f"unknown defect kinds: {sorted(unknown)}")
    manifest: list[Defect] = []
    used: set[str] = set()  # one mutation per resource keeps ground truth clean

    def candidates(predicate):
        pool = [r for r in resources if r["id"] not in used and predicate(r)]
        rng.shuffle(pool)
        return pool

    def take(kind, count, predicate):
        pool = candidates(predicate)
        if count > len(pool):
            raise ValueError(f"cannot inject {count} {kind} defects into "
                             f"{len(pool)} eligible resources")
        chosen = pool[:count]
        for resource in chosen:
            used.add(resource["id"])
        return chosen

    removable = {
        "Patient": ["gender", "birthDate", "name"],
        "Observation": ["status", "effectiveDateTime", "valueQuantity"],
        "Encounter": ["status", "period", "class"],
        "Condition": ["clinicalStatus", "code"],
        "MedicationRequest": ["status", "intent", "authoredOn"],
    }
    for resource in take("missing_field", defects.get("missing_field", 0),
                         lambda r: r["resourceType"] in removable):
        field_name = rng.choice(removable[resource["resourceType"]])
        del resource[field_name]
        manifest.append(Defect("missing_field", _EXPECTED_CATEGORY["missing_field"],
                               resource["resourceType"], resource["id"],
                               f"removed {field_name}"))

    for resource in take("bad_code", defects.get("bad_code", 0),
                         lambda r: r["resourceType"] in ("Observation", "Condition")):
        coding = resource["code"]["coding"][0]
        original = coding["code"]
        # Unique per resource so two corrupted codes on one patient cannot
        # also trip duplicate detection -- ground truth stays one defect each.
        coding["code"] = f"BAD!!{resource['id']}"
        manifest.append(Defect("bad_code", _EXPECTED_CATEGORY["bad_code"],
                               resource["resourceType"], resource["id"],
                               f"code {original} -> {coding['code']}"))

    for resource in take("orphan_reference", defects.get("orphan_reference", 0),
                         lambda r: "subject" in r):
        resource["subject"] = {"reference": f"Patient/ghost-{rng.randint(90000, 99999)}"}
        manifest.append(Defect("orphan_reference", _EXPECTED_CATEGORY["orphan_reference"],
                               resource["resourceType"], resource["id"],
                               "subject points at a nonexistent Patient"))

    enum_fields = {"Patient": "gender", "Observation": "status",
                   "Encounter": "status", "MedicationRequest": "status"}
    for resource in take("invalid_enum", defects.get("invalid_enum", 0),
                         lambda r: r["resourceType"] in enum_fields):
        field_name = enum_fields[resource["resourceType"]]
        resource[field_name] = "bogus-value"
        manifest.append(Defect("invalid_enum", _EXPECTED_CATEGORY["invalid_enum"],
                               resource["resourceType"], resource["id"],
                               f"{field_name} set outside its value set"))

    for n, resource in enumerate(take("duplicate", defects.get("duplicate", 0),
                                      lambda r: r["resourceType"] == "Observation")):
        clone = copy.deepcopy(resource)
        clone["id"] = f"{resource['id']}-dup{n}"
        resources.append(clone)
        manifest.append(Defect("duplicate", _EXPECTED_CATEGORY["duplicate"],
                               "Observation", clone["id"],
                               f"exact copy of Observation/{resource['id']}"))
    return manifest
