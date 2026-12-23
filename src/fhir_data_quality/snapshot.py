"""Quality snapshots: capture, diff, and gate bundle quality over time.

A single :func:`~fhir_data_quality.quality.quality_report` answers "how
good is this feed right now?". Ingest pipelines also need the longitudinal
question -- "did last night's interface-engine change make the feed
*worse*?" -- which is what this module adds:

* :func:`capture_snapshot` freezes a quality report under a label (a date,
  a feed version, a vendor build) as a JSON-serialisable
  :class:`QualitySnapshot` that can be stored next to the pipeline run.
* :func:`diff_snapshots` compares two snapshots: per-score deltas,
  resource-count deltas per type, issue-category deltas, and a plain
  verdict (``improved`` / ``regressed`` / ``mixed`` / ``unchanged``).
* :func:`quality_gate` turns a diff into a pass/fail decision with named
  reasons, suitable for failing a CI job or an ingest batch when
  completeness/validity/conformance drops beyond a tolerance or new
  error-severity issues appear.
* :func:`format_diff` renders the diff as a Markdown table for a run log
  or pull-request comment.

Snapshots contain only aggregate counts and scores -- never resource
payloads -- so they are safe to keep even though the bundles they describe
are (in this repo, synthetic) clinical data.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field

from .quality import quality_report

SCORE_KEYS = ("completeness", "validity", "conformance")


@dataclass(frozen=True)
class QualitySnapshot:
    """A labelled, frozen quality report for one bundle."""

    label: str
    report: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not str(self.label).strip():
            raise ValueError("snapshot label must be non-empty")
        if "overall" not in self.report or "by_resource_type" not in self.report:
            raise ValueError("report must come from quality_report()")

    @property
    def overall(self) -> dict:
        return self.report["overall"]

    @property
    def resource_counts(self) -> dict[str, int]:
        return {rtype: scores["count"]
                for rtype, scores in self.report["by_resource_type"].items()}

    @property
    def issue_categories(self) -> dict[str, int]:
        return dict(self.overall.get("issue_categories", {}))

    def to_dict(self) -> dict:
        return {"label": self.label, "report": copy.deepcopy(self.report)}

    @classmethod
    def from_dict(cls, payload: dict) -> "QualitySnapshot":
        if not isinstance(payload, dict) or "label" not in payload \
                or "report" not in payload:
            raise ValueError("snapshot payload needs 'label' and 'report'")
        return cls(label=str(payload["label"]), report=payload["report"])

    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, indent=2, sort_keys=True)

    @classmethod
    def load(cls, path: str) -> "QualitySnapshot":
        with open(path, encoding="utf-8") as fh:
            return cls.from_dict(json.load(fh))


def capture_snapshot(bundle, label: str) -> QualitySnapshot:
    """Run the quality report over ``bundle`` and freeze it as a snapshot."""
    return QualitySnapshot(label=label, report=quality_report(bundle))


@dataclass(frozen=True)
class SnapshotDiff:
    before_label: str
    after_label: str
    score_deltas: dict[str, float]          # after - before, per SCORE_KEYS
    resource_count_deltas: dict[str, int]   # per resource type (non-zero only)
    issue_category_deltas: dict[str, int]   # per category (non-zero only)
    error_delta: int
    warning_delta: int
    regressions: tuple[str, ...]
    improvements: tuple[str, ...]

    @property
    def verdict(self) -> str:
        if self.regressions and self.improvements:
            return "mixed"
        if self.regressions:
            return "regressed"
        if self.improvements:
            return "improved"
        return "unchanged"


def diff_snapshots(before: QualitySnapshot, after: QualitySnapshot,
                   tolerance: float = 0.0) -> SnapshotDiff:
    """Compare two snapshots; score moves within ``tolerance`` are noise."""
    if tolerance < 0:
        raise ValueError("tolerance must be >= 0")
    score_deltas = {
        key: round(after.overall[key] - before.overall[key], 6)
        for key in SCORE_KEYS
    }
    regressions: list[str] = []
    improvements: list[str] = []
    for key, delta in score_deltas.items():
        if delta < -tolerance:
            regressions.append(f"{key} dropped {abs(delta):.3f}")
        elif delta > tolerance:
            improvements.append(f"{key} rose {delta:.3f}")
    error_delta = after.overall["errors"] - before.overall["errors"]
    if error_delta > 0:
        regressions.append(f"{error_delta} new error-severity issue(s)")
    elif error_delta < 0:
        improvements.append(f"{abs(error_delta)} fewer error-severity issue(s)")

    def _deltas(old: dict, new: dict) -> dict:
        keys = sorted(set(old) | set(new))
        return {k: new.get(k, 0) - old.get(k, 0) for k in keys
                if new.get(k, 0) - old.get(k, 0) != 0}

    return SnapshotDiff(
        before_label=before.label,
        after_label=after.label,
        score_deltas=score_deltas,
        resource_count_deltas=_deltas(before.resource_counts,
                                      after.resource_counts),
        issue_category_deltas=_deltas(before.issue_categories,
                                      after.issue_categories),
        error_delta=error_delta,
        warning_delta=after.overall["warnings"] - before.overall["warnings"],
        regressions=tuple(regressions),
        improvements=tuple(improvements),
    )


@dataclass(frozen=True)
class GateResult:
    passed: bool
    reasons: tuple[str, ...]


def quality_gate(diff: SnapshotDiff, max_score_drop: float = 0.01,
                 max_new_errors: int = 0) -> GateResult:
    """Pass/fail an ingest batch from a snapshot diff.

    Fails when any headline score drops by more than ``max_score_drop``
    (a fraction, so 0.01 = one percentage point) or when more than
    ``max_new_errors`` new error-severity issues appeared.
    """
    if max_score_drop < 0:
        raise ValueError("max_score_drop must be >= 0")
    if max_new_errors < 0:
        raise ValueError("max_new_errors must be >= 0")
    reasons = [
        f"{key} dropped {abs(delta):.3f} (> {max_score_drop:.3f} allowed)"
        for key, delta in diff.score_deltas.items() if delta < -max_score_drop
    ]
    if diff.error_delta > max_new_errors:
        reasons.append(
            f"{diff.error_delta} new error(s) (> {max_new_errors} allowed)")
    return GateResult(passed=not reasons, reasons=tuple(reasons))


def format_diff(diff: SnapshotDiff) -> str:
    """Markdown rendering of a diff, for run logs / PR comments."""
    lines = [
        f"### Quality snapshot diff: {diff.before_label} -> {diff.after_label}",
        "",
        f"Verdict: **{diff.verdict}** "
        f"(errors {diff.error_delta:+d}, warnings {diff.warning_delta:+d})",
        "",
        "| Score | Delta |",
        "| --- | ---: |",
    ]
    lines += [f"| {key} | {delta:+.3f} |"
              for key, delta in diff.score_deltas.items()]
    if diff.resource_count_deltas:
        lines += ["", "Resource count changes: " + ", ".join(
            f"{rtype} {delta:+d}"
            for rtype, delta in diff.resource_count_deltas.items())]
    if diff.issue_category_deltas:
        lines += ["", "Issue category changes: " + ", ".join(
            f"{cat} {delta:+d}"
            for cat, delta in diff.issue_category_deltas.items())]
    if diff.regressions:
        lines += ["", "Regressions: " + "; ".join(diff.regressions)]
    if diff.improvements:
        lines += ["", "Improvements: " + "; ".join(diff.improvements)]
    return "\n".join(lines)
