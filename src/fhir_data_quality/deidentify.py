"""Safe-Harbor-style de-identification (HIPAA 45 CFR 164.514(b)(2) inspired).

Implemented generalizations/removals, applied to a deep copy (the input is
never mutated):

* names, telecom (phone/email), identifiers (MRN etc.), address lines and
  city, contacts, photos, and free-text ``text`` on Patient are removed;
* ZIP codes are truncated to their first 3 digits;
* ``birthDate`` is generalized to year only, and removed entirely (replaced
  by ``ageGroup: "90+"``) when the patient is over 89 at the reference date;
* every other date/dateTime is shifted by a per-patient consistent offset
  (same offset for all of a patient's resources, so intervals between events
  are preserved) -- or, with ``date_mode="year"``, generalized to year;
* resource ids are replaced with keyed-hash pseudonyms and references are
  rewritten to match, so the de-identified bundle stays internally linked.

This is an educational implementation over synthetic data, not a certified
de-identification product: real Safe Harbor also covers certificate numbers,
device ids, URLs, IP addresses, biometric identifiers, full-face photos, and
an expert/statistical review of residual risk, none of which exist here.
"""

from __future__ import annotations

import copy
import hashlib
from datetime import date, datetime, timedelta

from .validation import bundle_resources, parse_reference

# Keys stripped wherever they appear on a Patient (and identifier/telecom
# wherever they appear at all).
_PATIENT_STRIP = {"name", "telecom", "identifier", "contact", "photo",
                  "communication", "maritalStatus", "text"}
_ANYWHERE_STRIP = {"identifier", "telecom"}
_DATE_FIELDS = {"effectiveDateTime", "onsetDateTime", "recordedDate",
                "authoredOn", "start", "end", "date", "issued"}


def _pseudonym(secret: str, rtype: str, rid: str) -> str:
    digest = hashlib.sha256(f"{secret}:{rtype}/{rid}".encode()).hexdigest()[:12]
    return f"{rtype.lower()[:3]}-{digest}"


def patient_shift_days(secret: str, patient_id: str) -> int:
    """Deterministic per-patient date shift in [-180, -1] U [1, 180] days."""
    digest = hashlib.sha256(f"{secret}:shift:{patient_id}".encode()).digest()
    magnitude = int.from_bytes(digest[:4], "big") % 180 + 1
    return magnitude if digest[4] % 2 == 0 else -magnitude


def _shift_datetime(value: str, days: int) -> str:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value[:4]  # unparseable: fall back to year-only
    shifted = parsed + timedelta(days=days)
    text = shifted.isoformat()
    return text.replace("+00:00", "Z") if value.endswith("Z") else text


def _generalize_dates(node, days: int, date_mode: str):
    if isinstance(node, dict):
        for key, value in list(node.items()):
            if key in _DATE_FIELDS and isinstance(value, str) and value:
                if date_mode == "year":
                    node[key] = value[:4]
                elif "T" in value:
                    node[key] = _shift_datetime(value, days)
                else:
                    try:
                        node[key] = (date.fromisoformat(value)
                                     + timedelta(days=days)).isoformat()
                    except ValueError:
                        node[key] = value[:4]
            else:
                _generalize_dates(value, days, date_mode)
    elif isinstance(node, list):
        for item in node:
            _generalize_dates(item, days, date_mode)


def _strip_anywhere(node):
    if isinstance(node, dict):
        for key in list(node):
            if key in _ANYWHERE_STRIP:
                del node[key]
            else:
                _strip_anywhere(node[key])
    elif isinstance(node, list):
        for item in node:
            _strip_anywhere(item)


def _age_on(birth: date, reference: date) -> int:
    years = reference.year - birth.year
    if (reference.month, reference.day) < (birth.month, birth.day):
        years -= 1
    return years


def deidentify_patient(patient: dict, *, secret: str = "synthetic-demo-secret",
                       reference_date: date | None = None) -> dict:
    """De-identified copy of a single Patient resource."""
    reference_date = reference_date or date.today()
    out = copy.deepcopy(patient)
    for key in _PATIENT_STRIP:
        out.pop(key, None)
    for address in out.get("address") or []:
        if isinstance(address, dict):
            address.pop("line", None)
            address.pop("city", None)
            address.pop("text", None)
            postal = address.get("postalCode")
            if isinstance(postal, str) and len(postal) >= 3:
                address["postalCode"] = postal[:3]
            elif "postalCode" in address:
                del address["postalCode"]
    birth_raw = out.pop("birthDate", None)
    if isinstance(birth_raw, str):
        try:
            birth = date.fromisoformat(birth_raw)
        except ValueError:
            birth = None
        if birth is not None:
            if _age_on(birth, reference_date) > 89:
                out["ageGroup"] = "90+"
            else:
                out["birthDate"] = str(birth.year)
    if isinstance(out.get("id"), str):
        out["id"] = _pseudonym(secret, "Patient", out["id"])
    _strip_anywhere(out)
    return out


def deidentify_bundle(bundle, *, secret: str = "synthetic-demo-secret",
                      reference_date: date | None = None,
                      date_mode: str = "shift") -> dict:
    """De-identified Bundle dict; input is not mutated.

    ``date_mode="shift"`` keeps day-level intervals via a consistent
    per-patient shift; ``date_mode="year"`` generalizes every event date to
    its year (strict Safe Harbor for dates).
    """
    if date_mode not in ("shift", "year"):
        raise ValueError("date_mode must be 'shift' or 'year'")
    resources = copy.deepcopy(bundle_resources(bundle))
    id_map: dict[tuple[str, str], str] = {}
    for resource in resources:
        rtype, rid = resource.get("resourceType"), resource.get("id")
        if isinstance(rtype, str) and isinstance(rid, str):
            id_map[(rtype, rid)] = _pseudonym(secret, rtype, rid)

    def owner_patient_id(resource: dict) -> str | None:
        if resource.get("resourceType") == "Patient":
            return resource.get("id") if isinstance(resource.get("id"), str) else None
        for field_name in ("subject", "patient"):
            ref = resource.get(field_name)
            if isinstance(ref, dict):
                parsed = parse_reference(ref.get("reference"))
                if parsed and parsed[0] == "Patient":
                    return parsed[1]
        return None

    out_resources = []
    for resource in resources:
        pid = owner_patient_id(resource)
        days = patient_shift_days(secret, pid) if pid else 0
        if resource.get("resourceType") == "Patient":
            cleaned = deidentify_patient(resource, secret=secret,
                                         reference_date=reference_date)
        else:
            cleaned = resource
            _strip_anywhere(cleaned)
            _generalize_dates(cleaned, days, date_mode)
            # Dosage free text can carry identifying notes in real feeds.
            for dosage in cleaned.get("dosageInstruction") or []:
                if isinstance(dosage, dict):
                    dosage.pop("text", None)
        # Rewrite id + references through the pseudonym map.
        rtype, rid = cleaned.get("resourceType"), cleaned.get("id")
        original_id = resource.get("id")
        if isinstance(rtype, str) and isinstance(original_id, str) \
                and (rtype, original_id) in id_map:
            cleaned["id"] = id_map[(rtype, original_id)]
        for field_name in ("subject", "encounter", "patient"):
            ref = cleaned.get(field_name)
            if isinstance(ref, dict):
                parsed = parse_reference(ref.get("reference"))
                if parsed and parsed in id_map:
                    ref["reference"] = f"{parsed[0]}/{id_map[parsed]}"
                ref.pop("display", None)
        out_resources.append(cleaned)
    return {"resourceType": "Bundle", "type": "collection",
            "entry": [{"resource": r} for r in out_resources]}
