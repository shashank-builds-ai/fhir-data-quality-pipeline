"""Code-system format checks for the terminologies used in this pipeline.

These are *format* checks only: they verify that a code is shaped like a
LOINC / SNOMED CT / ICD-10-CM code, not that it exists in the real
terminology release. That distinction is deliberate -- a format gate catches
truncated, swapped, or free-text codes at ingest without needing a licensed
terminology server.
"""

from __future__ import annotations

import re

LOINC_SYSTEM = "http://loinc.org"
SNOMED_SYSTEM = "http://snomed.info/sct"
ICD10_SYSTEM = "http://hl7.org/fhir/sid/icd-10-cm"
UCUM_SYSTEM = "http://unitsofmeasure.org"

# LOINC: 1-5 digits, hyphen, single check digit, e.g. 2345-7, 15074-8.
_LOINC_RE = re.compile(r"^\d{1,5}-\d$")
# SNOMED CT concept ids are numeric, 6-18 digits (SCTID).
_SNOMED_RE = re.compile(r"^\d{6,18}$")
# ICD-10-CM: letter, digit, digit-or-letter, optional . + up to 4 alphanumerics,
# e.g. E11.9, I10, M1A.9XX0.
_ICD10_RE = re.compile(r"^[A-Z][0-9][0-9A-Z](\.[0-9A-Z]{1,4})?$")


def is_valid_loinc(code: object) -> bool:
    return isinstance(code, str) and bool(_LOINC_RE.match(code))


def is_valid_snomed(code: object) -> bool:
    return isinstance(code, str) and bool(_SNOMED_RE.match(code))


def is_valid_icd10(code: object) -> bool:
    return isinstance(code, str) and bool(_ICD10_RE.match(code))


# Maps a (lower-cased) system URI fragment to (display name, checker).
_SYSTEM_CHECKERS = (
    ("loinc", "LOINC", is_valid_loinc),
    ("snomed", "SNOMED CT", is_valid_snomed),
    ("icd-10", "ICD-10-CM", is_valid_icd10),
    ("icd10", "ICD-10-CM", is_valid_icd10),
)


def check_coding(system: object, code: object) -> str | None:
    """Return an error message if (system, code) is malformed, else None.

    Unknown systems return None: this pipeline only gates the three
    terminologies it understands and does not reject codes from systems it
    has no profile for.
    """
    if not isinstance(system, str) or not system:
        return "coding.system is missing or not a string"
    if not isinstance(code, str) or not code:
        return "coding.code is missing or not a string"
    lowered = system.lower()
    for fragment, name, checker in _SYSTEM_CHECKERS:
        if fragment in lowered:
            if not checker(code):
                return f"code {code!r} is not a well-formed {name} code"
            return None
    return None


def known_system_name(system: object) -> str | None:
    """Human name of a recognised code system, or None if unrecognised."""
    if not isinstance(system, str):
        return None
    lowered = system.lower()
    for fragment, name, _ in _SYSTEM_CHECKERS:
        if fragment in lowered:
            return name
    return None
