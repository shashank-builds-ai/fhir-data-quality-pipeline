"""Cohort builder: patients by condition code + lab threshold.

Lab values are compared *after* unit normalization, so a glucose recorded
as 7.4 mmol/L correctly clears a 126 mg/dL threshold. Output is
analysis-ready rows (list of dicts) plus a CSV rendering.
"""

from __future__ import annotations

import csv
import io
import operator

from .units import normalized_value, observation_code
from .validation import bundle_resources, parse_reference

_COMPARATORS = {">=": operator.ge, ">": operator.gt, "<=": operator.le,
                "<": operator.lt, "==": operator.eq}

COHORT_COLUMNS = ["patient_id", "gender", "birth_year", "condition_code",
                  "lab_code", "lab_value", "lab_unit", "lab_date"]


def _codings(resource: dict, field_name: str = "code") -> list[dict]:
    element = resource.get(field_name)
    if isinstance(element, dict):
        return [c for c in element.get("coding") or [] if isinstance(c, dict)]
    return []


def _subject_id(resource: dict) -> str | None:
    ref = resource.get("subject")
    if isinstance(ref, dict):
        parsed = parse_reference(ref.get("reference"))
        if parsed and parsed[0] == "Patient":
            return parsed[1]
    return None


def build_cohort(bundle, *, condition_code: str, lab_code: str,
                 lab_threshold: float, comparator: str = ">=",
                 condition_system: str | None = None) -> list[dict]:
    """One row per patient with the condition and a qualifying lab.

    The reported lab is the most extreme qualifying value (max for
    ``>=``/``>``, min for ``<=``/``<``) in canonical units. Rows are sorted
    by patient_id for deterministic exports.
    """
    if comparator not in _COMPARATORS:
        raise ValueError(f"comparator must be one of {sorted(_COMPARATORS)}")
    compare = _COMPARATORS[comparator]
    resources = bundle_resources(bundle)
    patients = {r["id"]: r for r in resources
                if r.get("resourceType") == "Patient" and isinstance(r.get("id"), str)}

    with_condition: set[str] = set()
    for resource in resources:
        if resource.get("resourceType") != "Condition":
            continue
        for coding in _codings(resource):
            if coding.get("code") == condition_code and (
                    condition_system is None
                    or condition_system.lower() in str(coding.get("system", "")).lower()):
                pid = _subject_id(resource)
                if pid in patients:
                    with_condition.add(pid)

    best: dict[str, tuple[float, str, str]] = {}
    for resource in resources:
        if resource.get("resourceType") != "Observation":
            continue
        if observation_code(resource) != lab_code:
            continue
        pid = _subject_id(resource)
        if pid not in with_condition:
            continue
        normalized = normalized_value(resource)
        if normalized is None:
            continue
        value, unit = normalized
        if not compare(value, lab_threshold):
            continue
        when = str(resource.get("effectiveDateTime") or "")
        current = best.get(pid)
        if current is None or (value > current[0] if comparator in (">=", ">", "==")
                               else value < current[0]):
            best[pid] = (value, unit, when)

    rows = []
    for pid in sorted(best):
        patient = patients[pid]
        birth = str(patient.get("birthDate") or "")
        value, unit, when = best[pid]
        rows.append({
            "patient_id": pid,
            "gender": patient.get("gender"),
            "birth_year": birth[:4] if birth[:4].isdigit() else None,
            "condition_code": condition_code,
            "lab_code": lab_code,
            "lab_value": round(value, 3),
            "lab_unit": unit,
            "lab_date": when,
        })
    return rows


def cohort_to_csv(rows: list[dict]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=COHORT_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({col: row.get(col, "") for col in COHORT_COLUMNS})
    return buffer.getvalue()
