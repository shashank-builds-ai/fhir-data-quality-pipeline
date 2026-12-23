# fhir-data-quality-pipeline

A FHIR R4 clinical data pipeline with quality gates, built from scratch in
pure Python (standard library only, zero runtime dependencies). It validates
Patient, Observation, Encounter, Condition, and MedicationRequest resources
against simplified profiles, runs cross-resource data-quality checks,
de-identifies bundles Safe-Harbor-style, and builds analysis-ready cohorts.

**Synthetic patients only — there is no real PHI anywhere in this repo.**
Names come from small fixed lists, MRNs are prefixed `SYN-`, emails are on
`example.invalid`, and phone numbers are 555 numbers.

## Measured numbers (synthetic data, this machine)

Measured live by `fhir-demo` / `run_benchmark()` on a shared 1.5-CPU VM —
nothing below is hard-coded:

| Metric | Result |
| --- | --- |
| Validation throughput | **4,600–26,700 resources/sec** across runs (median of 3 per run; 1,000-patient / 7,936-resource synthetic bundle, profile + duplicate + referential-integrity checks; wide range reflects shared-CPU noise) |
| Defect detection | **200/200 injected defects caught (100%)** — 40 each of missing field, bad code, duplicate, orphan reference, invalid enum, verified against the injection manifest |
| False positives | **0 issues** on the clean synthetic bundle (200 patients / 1,582 resources in the demo) |
| Tests | **67 passing** (`python -m pytest`) |

## Why

Clinical feeds fail quietly: a glucose arrives in mmol/L and slips under a
mg/dL threshold, a Condition points at a patient who was never sent, a
LOINC code is truncated by an interface engine, the same lab is delivered
twice. This pipeline is the ingest gate that catches those before they reach
an analysis dataset — and then removes the identifiers before anyone
analyses it.

## Pipeline

```mermaid
flowchart LR
    A[Synthetic FHIR Bundle] --> B[Profile validation<br/>required fields, types,<br/>cardinality, value sets,<br/>reference + code format]
    B --> C[Cross-resource gates<br/>duplicates,<br/>referential integrity]
    C --> D[Quality report<br/>completeness / validity /<br/>conformance per type]
    C --> E[De-identification<br/>Safe-Harbor-style]
    C --> F[Cohort builder<br/>condition + lab threshold<br/>after unit normalization]
    F --> G[Analysis-ready rows / CSV]
```

## Features

- **Profile validation** (`validation.py`) — per-resource-type profiles with
  required fields, JSON types, cardinality (list vs scalar, min items),
  value-set checks (gender, Observation/Encounter/MedicationRequest status,
  intent, Condition clinical status), `ResourceType/id` reference format,
  FHIR id pattern, and date/dateTime shape. Every finding is a structured
  `Issue` (severity, machine-readable category, resource, path, message).
- **Code-system format checks** (`codes.py`) — LOINC (`2345-7`), SNOMED CT
  (numeric SCTID), and ICD-10-CM (`E11.9`) shapes, dispatched by coding
  system URI. Format only: no terminology-server lookups.
- **Unit normalization** (`units.py`) — glucose mg/dL ↔ mmol/L, temperature
  °F ↔ °C, weight lb ↔ kg, keyed by LOINC code, so thresholds compare like
  with like.
- **Cross-resource quality gates** (`quality.py`) — duplicate Observations
  (same patient + code + timestamp), duplicate `(resourceType, id)` pairs,
  and orphan references (`subject`/`encounter` pointing at resources that
  are not in the bundle).
- **Quality report** — completeness (present required fields / required
  slots), validity (resources with no error / resources), and conformance
  (1 − value-set/format issues / gated elements), per resource type and
  overall.
- **De-identification** (`deidentify.py`) — see below.
- **Cohort builder** (`cohort.py`) — patients with a given condition code
  and a lab value clearing a threshold *after* unit normalization; one
  analysis-ready row per patient (most extreme qualifying lab), exportable
  as CSV. Condition matching is exact-code: query ICD-10 `E11.9` and
  SNOMED `44054006` separately if a feed mixes terminologies.
- **Synthetic generator with defect injection** (`synthetic.py`) — seeded,
  deterministic bundles (mixed units, mixed ICD-10/SNOMED condition coding,
  a few patients over 89) plus injectable defects with a ground-truth
  manifest, so detection rate is measured, not asserted.

## De-identification approach

Safe-Harbor-style (HIPAA 45 CFR 164.514(b)(2) inspired), applied to a deep
copy — the input bundle is never mutated:

| Identifier | Treatment |
| --- | --- |
| Names, telecom (phone/email), identifiers/MRN, contacts, photos | Removed |
| Street address, city | Removed (state kept) |
| ZIP code | Truncated to first 3 digits |
| Birth date | Year only; removed entirely with `ageGroup: "90+"` when age > 89 at the reference date |
| Event dates/dateTimes | Shifted by a per-patient consistent offset (±1–180 days, keyed hash) so intervals between a patient's events are preserved — or generalized to year with `date_mode="year"` |
| Resource ids | Replaced with keyed-hash pseudonyms; references rewritten so the bundle stays internally linked |
| Dosage free text | Removed |

The default secret is a demo value; pass your own `secret=` and keep it out
of the output dataset, or pseudonyms and shifts become reversible by
dictionary attack.

## Quickstart

```bash
pip install -e ".[dev]"
fhir-demo            # end-to-end demo + benchmark (synthetic data)
python -m pytest     # 67 tests
python examples/quickstart.py
```

```python
from datetime import date
from fhir_data_quality import (
    build_cohort, deidentify_bundle, generate_bundle, quality_report,
)
from fhir_data_quality.units import GLUCOSE_LOINC

bundle, manifest = generate_bundle(
    n_patients=200, seed=42,
    defects={"missing_field": 8, "bad_code": 8, "duplicate": 8,
             "orphan_reference": 8, "invalid_enum": 8})
print(quality_report(bundle)["overall"])

clean, _ = generate_bundle(n_patients=200, seed=42)
deidentified = deidentify_bundle(clean, reference_date=date(2026, 12, 17))
rows = build_cohort(clean, condition_code="E11.9",
                    lab_code=GLUCOSE_LOINC, lab_threshold=126.0)
```

## Project layout

```
src/fhir_data_quality/
  validation.py   simplified R4 profiles + single-resource validation
  codes.py        LOINC / SNOMED CT / ICD-10-CM format checks
  units.py        glucose / temperature / weight normalization
  quality.py      duplicates, referential integrity, quality report
  deidentify.py   Safe-Harbor-style de-identification
  cohort.py       condition + lab-threshold cohort builder, CSV export
  synthetic.py    seeded synthetic generator + defect injection
  benchmark.py    throughput + defect-detection measurement
  cli.py          fhir-demo
tests/            67 tests across validation, codes/units, quality,
                  de-identification, and cohort building
```

## Quality snapshots, diffs, and ingest gates (`snapshot.py`)

A quality report says how good a feed is now; snapshots answer whether
last night's interface change made it *worse*. Capture a labelled
snapshot per run (aggregate counts/scores only, JSON-serialisable), diff
two snapshots for score/resource/issue-category deltas with an
improved/regressed/mixed/unchanged verdict, and gate the batch on it:

```python
from fhir_data_quality import generate_bundle
from fhir_data_quality.snapshot import (
    capture_snapshot, diff_snapshots, format_diff, quality_gate)

before = capture_snapshot(generate_bundle(20, seed=1), label="feed-v1")
after = capture_snapshot(generate_bundle(20, seed=1), label="feed-v2")
diff = diff_snapshots(before, after)
print(diff.verdict, quality_gate(diff).passed)   # unchanged True
print(format_diff(diff))                          # Markdown table
before.save("feed-v1.json")                       # reload: QualitySnapshot.load(...)
```

`quality_gate(diff, max_score_drop=0.01, max_new_errors=0)` fails with
named reasons when a headline score drops beyond tolerance or new
error-severity issues appear -- suitable for failing a CI job or ingest
batch. Snapshots never store resource payloads.

## Limitations

- **Simplified profiles, not a certified FHIR validator.** No
  StructureDefinition resolution, FHIRPath invariants, slicing, or
  terminology-server validation; code checks verify format, not existence
  in a terminology release. Five resource types only.
- **De-identification is educational.** It covers the identifier types that
  exist in this synthetic data; real Safe Harbor also covers certificate/
  license numbers, device identifiers, URLs, IP addresses, biometric
  identifiers, and full-face photos, and real deployments need expert
  review of residual re-identification risk. Date shifting preserves
  intervals, which is a deliberate utility/privacy trade-off beyond strict
  Safe Harbor (`date_mode="year"` is the stricter option).
- **Synthetic data only.** Distributions (diabetes prevalence, glucose
  ranges, mixed units) are invented for demonstration and say nothing about
  any real population.
- In-memory, single-bundle processing; no streaming, persistence, or FHIR
  REST API.

## License

MIT — see [LICENSE](LICENSE). Author: Shashank Narayandas
(github.com/shashank-builds-ai).
