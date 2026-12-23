"""Cross-resource data-quality gates and the quality report.

Single-resource profile checks live in :mod:`.validation`; this module adds
the checks that need the whole bundle in view:

* duplicate detection -- same patient + code + timestamp Observations, and
  repeated (resourceType, id) pairs;
* referential integrity -- every ``subject``/``encounter`` reference must
  resolve to a resource present in the bundle;
* a per-resource-type quality report with completeness / validity /
  conformance scores.
"""

from __future__ import annotations

from collections import Counter, defaultdict

from .units import observation_code
from .validation import PROFILES, Issue, bundle_resources, parse_reference, validate_resource

# Issue categories that count against *conformance* (value-set / format
# agreement) as opposed to plain validity.
CONFORMANCE_CATEGORIES = {
    "invalid_enum", "invalid_code_format", "invalid_reference",
    "invalid_date", "invalid_datetime", "invalid_id", "invalid_postal_code",
}
REFERENCE_FIELDS = ("subject", "encounter", "patient")


def find_duplicates(resources: list[dict]) -> list[Issue]:
    issues: list[Issue] = []
    seen_ids: dict[tuple[str, str], int] = {}
    seen_obs: dict[tuple[str, str, str], str] = {}
    for resource in resources:
        rtype, rid = resource.get("resourceType"), resource.get("id")
        if isinstance(rtype, str) and isinstance(rid, str):
            key = (rtype, rid)
            if key in seen_ids:
                issues.append(Issue("error", "duplicate_resource", rtype, rid,
                                    f"{rtype}.id",
                                    f"duplicate {rtype}/{rid} in bundle"))
            seen_ids[key] = seen_ids.get(key, 0) + 1
        if rtype == "Observation":
            subject = (resource.get("subject") or {}).get("reference")
            code = observation_code(resource)
            when = resource.get("effectiveDateTime")
            if subject and code and when:
                key = (str(subject), code, str(when))
                if key in seen_obs and seen_obs[key] != rid:
                    issues.append(Issue(
                        "error", "duplicate_observation", rtype,
                        rid if isinstance(rid, str) else None,
                        "Observation.effectiveDateTime",
                        f"duplicate observation for {subject} code {code} at {when} "
                        f"(first seen as Observation/{seen_obs[key]})"))
                else:
                    seen_obs.setdefault(key, str(rid))
    return issues


def check_referential_integrity(resources: list[dict]) -> list[Issue]:
    present = {
        (r.get("resourceType"), r.get("id"))
        for r in resources
        if isinstance(r.get("resourceType"), str) and isinstance(r.get("id"), str)
    }
    issues: list[Issue] = []
    for resource in resources:
        rtype = str(resource.get("resourceType"))
        rid = resource.get("id") if isinstance(resource.get("id"), str) else None
        for field_name in REFERENCE_FIELDS:
            ref_obj = resource.get(field_name)
            if not isinstance(ref_obj, dict):
                continue
            parsed = parse_reference(ref_obj.get("reference"))
            if parsed is None:
                continue  # malformed references are a validation issue already
            if parsed not in present:
                issues.append(Issue(
                    "error", "orphan_reference", rtype, rid,
                    f"{rtype}.{field_name}.reference",
                    f"reference {parsed[0]}/{parsed[1]} does not resolve "
                    "to any resource in the bundle"))
    return issues


def validate_bundle(bundle) -> list[Issue]:
    """All profile + cross-resource issues for a Bundle dict or resource list."""
    resources = bundle_resources(bundle)
    issues: list[Issue] = []
    for resource in resources:
        issues.extend(validate_resource(resource))
    issues.extend(find_duplicates(resources))
    issues.extend(check_referential_integrity(resources))
    return issues


def _conformance_checks(resource: dict) -> int:
    """How many conformance-gated elements a resource carries.

    Counts enum fields, codings, references, and date/datetime fields that
    are present -- the denominator of the conformance score.
    """
    profile = PROFILES.get(str(resource.get("resourceType")))
    if profile is None:
        return 0
    checks = 0
    for spec in profile.fields:
        value = resource.get(spec.name)
        if value is None:
            continue
        if spec.enum is not None or spec.kind in ("reference", "date", "datetime"):
            checks += 1
        elif spec.kind == "codeable" and isinstance(value, dict):
            checks += max(1, len(value.get("coding") or []))
    if resource.get("resourceType") == "Condition" and "clinicalStatus" in resource:
        checks += 1
    return checks


def quality_report(bundle) -> dict:
    """Completeness / validity / conformance scores per resource type.

    * completeness -- present required fields / required field slots;
    * validity     -- resources with no error-severity issue / resources;
    * conformance  -- 1 - conformance issues / conformance-gated elements.
    Scores are fractions in [0, 1]; an empty type scores 1.0.
    """
    resources = bundle_resources(bundle)
    issues = validate_bundle(resources)
    by_type: dict[str, list[dict]] = defaultdict(list)
    for resource in resources:
        by_type[str(resource.get("resourceType"))].append(resource)
    error_ids: dict[str, set] = defaultdict(set)
    conformance_issues: Counter = Counter()
    category_counts: Counter = Counter()
    for issue in issues:
        category_counts[issue.category] += 1
        if issue.severity == "error":
            error_ids[issue.resource_type].add(issue.resource_id)
        if issue.category in CONFORMANCE_CATEGORIES:
            conformance_issues[issue.resource_type] += 1

    per_type = {}
    for rtype, items in sorted(by_type.items()):
        profile = PROFILES.get(rtype)
        required = profile.required_fields if profile else ()
        slots = len(required) * len(items)
        present = sum(1 for r in items for f in required if r.get(f) is not None)
        invalid = sum(1 for r in items if r.get("id") in error_ids.get(rtype, set()))
        checks = sum(_conformance_checks(r) for r in items)
        per_type[rtype] = {
            "count": len(items),
            "completeness": present / slots if slots else 1.0,
            "validity": (len(items) - invalid) / len(items) if items else 1.0,
            "conformance": 1.0 - (conformance_issues[rtype] / checks) if checks else 1.0,
        }
    total = len(resources)
    overall = {
        "resources": total,
        "issues": len(issues),
        "errors": sum(1 for i in issues if i.severity == "error"),
        "warnings": sum(1 for i in issues if i.severity == "warning"),
        "issue_categories": dict(sorted(category_counts.items())),
        "completeness": _weighted(per_type, "completeness"),
        "validity": _weighted(per_type, "validity"),
        "conformance": _weighted(per_type, "conformance"),
    }
    return {"overall": overall, "by_resource_type": per_type}


def _weighted(per_type: dict, key: str) -> float:
    total = sum(v["count"] for v in per_type.values())
    if not total:
        return 1.0
    return sum(v[key] * v["count"] for v in per_type.values()) / total


def format_report(report: dict) -> str:
    lines = [
        f"{'Resource':<20}{'Count':>7}{'Complete':>10}{'Valid':>8}{'Conform':>9}",
        "-" * 54,
    ]
    for rtype, scores in report["by_resource_type"].items():
        lines.append(
            f"{rtype:<20}{scores['count']:>7}{scores['completeness']:>10.3f}"
            f"{scores['validity']:>8.3f}{scores['conformance']:>9.3f}")
    overall = report["overall"]
    lines.append("-" * 54)
    lines.append(
        f"{'OVERALL':<20}{overall['resources']:>7}{overall['completeness']:>10.3f}"
        f"{overall['validity']:>8.3f}{overall['conformance']:>9.3f}")
    lines.append(f"issues: {overall['issues']} "
                 f"({overall['errors']} errors, {overall['warnings']} warnings) "
                 f"{overall['issue_categories']}")
    return "\n".join(lines)
