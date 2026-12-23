"""End-to-end demo: generate -> validate -> report -> de-identify -> cohort."""

from __future__ import annotations

import json
from datetime import date

from .benchmark import format_benchmark, run_benchmark
from .cohort import build_cohort, cohort_to_csv
from .deidentify import deidentify_bundle
from .quality import format_report, quality_report
from .synthetic import generate_bundle
from .units import GLUCOSE_LOINC
from .validation import bundle_resources


def main() -> None:
    print("FHIR data-quality pipeline demo (synthetic patients only, no PHI)\n")

    clean, _ = generate_bundle(n_patients=200, seed=42)
    print(f"1) Clean bundle: {len(bundle_resources(clean))} resources")
    print(format_report(quality_report(clean)))

    defects = {"missing_field": 8, "bad_code": 8, "duplicate": 8,
               "orphan_reference": 8, "invalid_enum": 8}
    dirty, manifest = generate_bundle(n_patients=200, seed=42, defects=defects)
    print(f"\n2) Same bundle with {len(manifest)} injected defects")
    print(format_report(quality_report(dirty)))

    deidentified = deidentify_bundle(clean, reference_date=date(2026, 12, 17))
    sample_patient = next(r for r in bundle_resources(deidentified)
                          if r["resourceType"] == "Patient")
    print("\n3) De-identified Patient sample (names/MRN/ZIP/dates generalized):")
    print(json.dumps(sample_patient, indent=2))

    rows = build_cohort(clean, condition_code="E11.9", lab_code=GLUCOSE_LOINC,
                        lab_threshold=126.0)
    print(f"\n4) Cohort: ICD-10 E11.9 + glucose >= 126 mg/dL (unit-normalized) "
          f"-> {len(rows)} patients; first rows:")
    print("\n".join(cohort_to_csv(rows).splitlines()[:6]))

    print("\n5) Benchmark")
    print(format_benchmark(run_benchmark()))


if __name__ == "__main__":
    main()
