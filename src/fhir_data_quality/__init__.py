"""FHIR R4 data-quality pipeline: validation, quality gates, Safe-Harbor-style
de-identification, and cohort building over synthetic patients only."""

from .benchmark import BenchmarkResult, run_benchmark
from .codes import is_valid_icd10, is_valid_loinc, is_valid_snomed
from .cohort import build_cohort, cohort_to_csv
from .deidentify import deidentify_bundle, deidentify_patient, patient_shift_days
from .snapshot import (GateResult, QualitySnapshot, SnapshotDiff,
                       capture_snapshot, diff_snapshots, format_diff,
                       quality_gate)
from .quality import (
    check_referential_integrity,
    find_duplicates,
    format_report,
    quality_report,
    validate_bundle,
)
from .synthetic import Defect, generate_bundle
from .units import (
    convert_glucose,
    convert_temperature,
    convert_weight,
    normalized_value,
)
from .validation import Issue, bundle_resources, validate_resource

__version__ = "0.1.0"

__all__ = [
    "GateResult", "QualitySnapshot", "SnapshotDiff", "capture_snapshot", "diff_snapshots", "format_diff", "quality_gate", 
    "BenchmarkResult", "Defect", "Issue",
    "build_cohort", "bundle_resources", "check_referential_integrity",
    "cohort_to_csv", "convert_glucose", "convert_temperature", "convert_weight",
    "deidentify_bundle", "deidentify_patient", "find_duplicates",
    "format_report", "generate_bundle", "is_valid_icd10", "is_valid_loinc",
    "is_valid_snomed", "normalized_value", "patient_shift_days",
    "quality_report", "run_benchmark", "validate_bundle", "validate_resource",
]
