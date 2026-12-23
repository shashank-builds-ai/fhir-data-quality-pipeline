"""Minimal end-to-end use: generate, gate, de-identify, cohort."""
from datetime import date

from fhir_data_quality import (
    build_cohort, deidentify_bundle, generate_bundle, quality_report,
)
from fhir_data_quality.units import GLUCOSE_LOINC

bundle, manifest = generate_bundle(
    n_patients=100, seed=7,
    defects={"missing_field": 3, "bad_code": 3, "duplicate": 3,
             "orphan_reference": 3, "invalid_enum": 3})
print("injected defects:", len(manifest))
print("quality:", quality_report(bundle)["overall"])

clean, _ = generate_bundle(n_patients=100, seed=7)
deidentified = deidentify_bundle(clean, reference_date=date(2026, 12, 17))
print("de-identified resources:", len(deidentified["entry"]))

rows = build_cohort(clean, condition_code="E11.9", lab_code=GLUCOSE_LOINC,
                    lab_threshold=126.0)
print("diabetes + glucose>=126 cohort size:", len(rows))
