"""Simplified FHIR R4 profile validation.

Each supported resource type has a profile: required fields, expected JSON
types, cardinality (list vs scalar, min/max items), value-set (enum) checks,
reference format (``ResourceType/id``), date/datetime shape, and code-system
format checks delegated to :mod:`.codes`.

This is intentionally *not* a certified FHIR validator: no StructureDefinition
resolution, no FHIRPath invariants, no terminology-server lookups. It is an
ingest quality gate shaped like the real thing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime

from .codes import check_coding

REFERENCE_RE = re.compile(r"^[A-Z][A-Za-z]+/[A-Za-z0-9\-\.]{1,64}$")
ID_RE = re.compile(r"^[A-Za-z0-9\-\.]{1,64}$")

# Value sets (FHIR R4 code systems, trimmed to the published codes).
GENDERS = {"male", "female", "other", "unknown"}
OBSERVATION_STATUSES = {
    "registered", "preliminary", "final", "amended", "corrected",
    "cancelled", "entered-in-error", "unknown",
}
ENCOUNTER_STATUSES = {
    "planned", "arrived", "triaged", "in-progress", "onleave", "finished",
    "cancelled", "entered-in-error", "unknown",
}
CONDITION_CLINICAL_STATUSES = {
    "active", "recurrence", "relapse", "inactive", "remission", "resolved",
}
MEDICATION_REQUEST_STATUSES = {
    "active", "on-hold", "cancelled", "completed", "entered-in-error",
    "stopped", "draft", "unknown",
}
MEDICATION_REQUEST_INTENTS = {
    "proposal", "plan", "order", "original-order", "reflex-order",
    "filler-order", "instance-order", "option",
}

SUPPORTED_TYPES = ("Patient", "Observation", "Encounter", "Condition", "MedicationRequest")


@dataclass(frozen=True)
class Issue:
    """One validation / quality finding."""

    severity: str            # "error" | "warning"
    category: str            # machine-readable, e.g. "missing_required"
    resource_type: str
    resource_id: str | None
    path: str                # e.g. "Observation.subject.reference"
    message: str

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        rid = self.resource_id or "?"
        return f"[{self.severity}] {self.resource_type}/{rid} {self.path}: {self.message}"


@dataclass(frozen=True)
class FieldSpec:
    name: str
    kind: str                # str|bool|number|dict|list|date|datetime|reference|codeable|quantity
    required: bool = False
    enum: frozenset | None = None
    min_items: int = 0
    max_items: int | None = None
    item_kind: str | None = None


@dataclass(frozen=True)
class Profile:
    resource_type: str
    fields: tuple[FieldSpec, ...]

    @property
    def required_fields(self) -> tuple[str, ...]:
        return tuple(f.name for f in self.fields if f.required)


def _f(name, kind, required=False, **kw):
    return FieldSpec(name, kind, required, **kw)


PROFILES: dict[str, Profile] = {
    "Patient": Profile("Patient", (
        _f("id", "str", True),
        _f("active", "bool"),
        _f("name", "list", True, min_items=1, item_kind="dict"),
        _f("gender", "str", True, enum=frozenset(GENDERS)),
        _f("birthDate", "date", True),
        _f("identifier", "list", item_kind="dict"),
        _f("address", "list", item_kind="dict"),
        _f("telecom", "list", item_kind="dict"),
    )),
    "Observation": Profile("Observation", (
        _f("id", "str", True),
        _f("status", "str", True, enum=frozenset(OBSERVATION_STATUSES)),
        _f("code", "codeable", True),
        _f("subject", "reference", True),
        _f("encounter", "reference"),
        _f("effectiveDateTime", "datetime", True),
        _f("valueQuantity", "quantity", True),
    )),
    "Encounter": Profile("Encounter", (
        _f("id", "str", True),
        _f("status", "str", True, enum=frozenset(ENCOUNTER_STATUSES)),
        _f("class", "dict", True),
        _f("subject", "reference", True),
        _f("period", "dict", True),
        _f("type", "list", item_kind="dict"),
    )),
    "Condition": Profile("Condition", (
        _f("id", "str", True),
        _f("clinicalStatus", "codeable", True),
        _f("code", "codeable", True),
        _f("subject", "reference", True),
        _f("encounter", "reference"),
        _f("onsetDateTime", "datetime"),
        _f("recordedDate", "datetime"),
    )),
    "MedicationRequest": Profile("MedicationRequest", (
        _f("id", "str", True),
        _f("status", "str", True, enum=frozenset(MEDICATION_REQUEST_STATUSES)),
        _f("intent", "str", True, enum=frozenset(MEDICATION_REQUEST_INTENTS)),
        _f("medicationCodeableConcept", "codeable", True),
        _f("subject", "reference", True),
        _f("encounter", "reference"),
        _f("authoredOn", "datetime", True),
        _f("dosageInstruction", "list", item_kind="dict"),
    )),
}


def parse_reference(reference: object) -> tuple[str, str] | None:
    """('Patient', 'p1') from 'Patient/p1', or None if malformed."""
    if isinstance(reference, str) and REFERENCE_RE.match(reference):
        rtype, rid = reference.split("/", 1)
        return rtype, rid
    return None


def _is_date(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        date.fromisoformat(value)
        return len(value) == 10
    except ValueError:
        return False


def _is_datetime(value: object) -> bool:
    if not isinstance(value, str):
        return False
    text = value.replace("Z", "+00:00")
    try:
        datetime.fromisoformat(text)
        return "T" in value
    except ValueError:
        return False


def _check_codeable(value, rtype, rid, path, issues):
    if not isinstance(value, dict):
        issues.append(Issue("error", "invalid_type", rtype, rid, path,
                            "expected a CodeableConcept object"))
        return
    codings = value.get("coding")
    if not isinstance(codings, list) or not codings:
        issues.append(Issue("error", "missing_required", rtype, rid, f"{path}.coding",
                            "CodeableConcept must carry at least one coding"))
        return
    for i, coding in enumerate(codings):
        cpath = f"{path}.coding[{i}]"
        if not isinstance(coding, dict):
            issues.append(Issue("error", "invalid_type", rtype, rid, cpath,
                                "coding must be an object"))
            continue
        problem = check_coding(coding.get("system"), coding.get("code"))
        if problem:
            category = "invalid_code_format" if coding.get("system") and coding.get("code") \
                else "missing_required"
            issues.append(Issue("error", category, rtype, rid, cpath, problem))


def _check_field(spec: FieldSpec, value, rtype, rid, issues):
    path = f"{rtype}.{spec.name}"
    kind = spec.kind
    if kind == "str":
        if not isinstance(value, str) or not value:
            issues.append(Issue("error", "invalid_type", rtype, rid, path,
                                "expected a non-empty string"))
            return
        if spec.name == "id" and not ID_RE.match(value):
            issues.append(Issue("error", "invalid_id", rtype, rid, path,
                                f"id {value!r} violates the FHIR id pattern"))
        if spec.enum is not None and value not in spec.enum:
            issues.append(Issue("error", "invalid_enum", rtype, rid, path,
                                f"{value!r} is not in the value set {sorted(spec.enum)}"))
    elif kind == "bool":
        if not isinstance(value, bool):
            issues.append(Issue("error", "invalid_type", rtype, rid, path,
                                "expected a boolean"))
    elif kind == "number":
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            issues.append(Issue("error", "invalid_type", rtype, rid, path,
                                "expected a number"))
    elif kind == "dict":
        if not isinstance(value, dict):
            issues.append(Issue("error", "invalid_type", rtype, rid, path,
                                "expected an object"))
    elif kind == "list":
        if not isinstance(value, list):
            issues.append(Issue("error", "invalid_cardinality", rtype, rid, path,
                                "expected a list (cardinality 0..*)"))
            return
        if len(value) < spec.min_items:
            issues.append(Issue("error", "invalid_cardinality", rtype, rid, path,
                                f"expected at least {spec.min_items} item(s), got {len(value)}"))
        if spec.max_items is not None and len(value) > spec.max_items:
            issues.append(Issue("error", "invalid_cardinality", rtype, rid, path,
                                f"expected at most {spec.max_items} item(s), got {len(value)}"))
        if spec.item_kind == "dict":
            for i, item in enumerate(value):
                if not isinstance(item, dict):
                    issues.append(Issue("error", "invalid_type", rtype, rid, f"{path}[{i}]",
                                        "list items must be objects"))
    elif kind == "date":
        if not _is_date(value):
            issues.append(Issue("error", "invalid_date", rtype, rid, path,
                                f"{value!r} is not a YYYY-MM-DD date"))
    elif kind == "datetime":
        if not _is_datetime(value):
            issues.append(Issue("error", "invalid_datetime", rtype, rid, path,
                                f"{value!r} is not an ISO-8601 dateTime"))
    elif kind == "reference":
        if not isinstance(value, dict) or parse_reference(value.get("reference")) is None:
            issues.append(Issue("error", "invalid_reference", rtype, rid, f"{path}.reference",
                                "reference must match 'ResourceType/id'"))
    elif kind == "codeable":
        _check_codeable(value, rtype, rid, path, issues)
    elif kind == "quantity":
        if not isinstance(value, dict):
            issues.append(Issue("error", "invalid_type", rtype, rid, path,
                                "expected a Quantity object"))
            return
        number = value.get("value")
        if not isinstance(number, (int, float)) or isinstance(number, bool):
            issues.append(Issue("error", "invalid_type", rtype, rid, f"{path}.value",
                                "Quantity.value must be a number"))
        if not (value.get("unit") or value.get("code")):
            issues.append(Issue("error", "missing_required", rtype, rid, f"{path}.unit",
                                "Quantity must state a unit/code"))


def validate_resource(resource: object) -> list[Issue]:
    """Validate one resource dict against its simplified profile."""
    if not isinstance(resource, dict):
        return [Issue("error", "invalid_type", "Unknown", None, "resource",
                      "resource must be a JSON object")]
    rtype = resource.get("resourceType")
    rid = resource.get("id") if isinstance(resource.get("id"), str) else None
    if rtype not in PROFILES:
        return [Issue("error", "unsupported_resource_type", str(rtype), rid,
                      "resourceType", f"no profile for resourceType {rtype!r}")]
    profile = PROFILES[rtype]
    issues: list[Issue] = []
    for spec in profile.fields:
        if spec.name not in resource or resource[spec.name] is None:
            if spec.required:
                issues.append(Issue("error", "missing_required", rtype, rid,
                                    f"{rtype}.{spec.name}",
                                    f"required field {spec.name!r} is missing"))
            continue
        _check_field(spec, resource[spec.name], rtype, rid, issues)

    # Cross-field / nested checks the flat profile cannot express.
    if rtype == "Patient":
        for i, name in enumerate(resource.get("name") or []):
            if isinstance(name, dict) and not name.get("family"):
                issues.append(Issue("error", "missing_required", rtype, rid,
                                    f"Patient.name[{i}].family", "family name is required"))
        for i, addr in enumerate(resource.get("address") or []):
            if isinstance(addr, dict) and "postalCode" in addr:
                pc = addr["postalCode"]
                if not isinstance(pc, str) or not re.match(r"^\d{5}(-\d{4})?$", pc):
                    issues.append(Issue("warning", "invalid_postal_code", rtype, rid,
                                        f"Patient.address[{i}].postalCode",
                                        f"postalCode {pc!r} is not a US ZIP/ZIP+4"))
    if rtype == "Condition":
        status = resource.get("clinicalStatus")
        if isinstance(status, dict):
            for coding in status.get("coding") or []:
                if isinstance(coding, dict) and coding.get("code") not in CONDITION_CLINICAL_STATUSES:
                    issues.append(Issue("error", "invalid_enum", rtype, rid,
                                        "Condition.clinicalStatus",
                                        f"{coding.get('code')!r} is not a clinical status"))
    if rtype == "Encounter":
        period = resource.get("period")
        if isinstance(period, dict):
            start, end = period.get("start"), period.get("end")
            if start is not None and not _is_datetime(start):
                issues.append(Issue("error", "invalid_datetime", rtype, rid,
                                    "Encounter.period.start", "period.start is not a dateTime"))
            if end is not None and not _is_datetime(end):
                issues.append(Issue("error", "invalid_datetime", rtype, rid,
                                    "Encounter.period.end", "period.end is not a dateTime"))
            if _is_datetime(start) and _is_datetime(end) and end < start:
                issues.append(Issue("error", "invalid_period", rtype, rid,
                                    "Encounter.period", "period.end precedes period.start"))
        klass = resource.get("class")
        if isinstance(klass, dict) and not klass.get("code"):
            issues.append(Issue("error", "missing_required", rtype, rid,
                                "Encounter.class.code", "encounter class code is required"))
    return issues


def bundle_resources(bundle: object) -> list[dict]:
    """Resources from a FHIR Bundle dict (or a bare list of resources)."""
    if isinstance(bundle, list):
        return [r for r in bundle if isinstance(r, dict)]
    if isinstance(bundle, dict) and isinstance(bundle.get("entry"), list):
        out = []
        for entry in bundle["entry"]:
            if isinstance(entry, dict) and isinstance(entry.get("resource"), dict):
                out.append(entry["resource"])
        return out
    if isinstance(bundle, dict) and "resourceType" in bundle:
        return [bundle]
    return []
