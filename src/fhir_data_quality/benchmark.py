"""Measured benchmark: validation throughput + defect detection rate.

Both numbers are computed live on synthetic data; nothing is hard-coded.
"""

from __future__ import annotations

import statistics
import time
from dataclasses import dataclass

from .quality import validate_bundle
from .synthetic import generate_bundle
from .validation import bundle_resources


@dataclass(frozen=True)
class BenchmarkResult:
    patients: int
    resources: int
    resources_per_second: float
    defects_injected: int
    defects_detected: int

    @property
    def detection_rate(self) -> float:
        return self.defects_detected / self.defects_injected if self.defects_injected else 1.0


def run_benchmark(n_patients: int = 1000, seed: int = 42,
                  defects_per_kind: int = 40, repeats: int = 3) -> BenchmarkResult:
    clean, _ = generate_bundle(n_patients=n_patients, seed=seed)
    n_resources = len(bundle_resources(clean))
    timings = []
    for _ in range(repeats):
        start = time.perf_counter()
        validate_bundle(clean)
        timings.append(time.perf_counter() - start)
    per_second = n_resources / statistics.median(timings)

    defect_counts = {kind: defects_per_kind for kind in
                     ("missing_field", "bad_code", "duplicate",
                      "orphan_reference", "invalid_enum")}
    dirty, manifest = generate_bundle(n_patients=n_patients, seed=seed,
                                      defects=defect_counts)
    issues = validate_bundle(dirty)
    found = {(issue.category, issue.resource_id) for issue in issues}
    detected = sum(1 for d in manifest
                   if (d.expected_category, d.resource_id) in found)
    return BenchmarkResult(n_patients, n_resources, per_second,
                           len(manifest), detected)


def format_benchmark(result: BenchmarkResult) -> str:
    return "\n".join([
        f"synthetic bundle: {result.patients:,} patients, "
        f"{result.resources:,} resources",
        f"validation throughput: {result.resources_per_second:,.0f} resources/sec "
        "(median of 3 runs, profile + duplicate + referential checks)",
        f"defect detection: {result.defects_detected}/{result.defects_injected} "
        f"injected defects caught ({result.detection_rate:.1%})",
    ])
