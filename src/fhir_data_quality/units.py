"""Unit normalization for the measurements this pipeline understands.

Canonical units: glucose mg/dL, temperature degC, weight kg. Observations
arriving in the alternate unit are converted so cohort thresholds compare
like with like -- a glucose of 7.0 mmol/L must not slip under a
126 mg/dL diabetes threshold just because the number is small.
"""

from __future__ import annotations

# LOINC codes for the measurements we can normalize.
GLUCOSE_LOINC = "2345-7"      # Glucose [Mass/volume] in Serum or Plasma
TEMPERATURE_LOINC = "8310-5"  # Body temperature
WEIGHT_LOINC = "29463-7"      # Body weight

GLUCOSE_MGDL_PER_MMOLL = 18.01559
KG_PER_LB = 0.45359237

CANONICAL_UNITS = {
    GLUCOSE_LOINC: "mg/dL",
    TEMPERATURE_LOINC: "Cel",
    WEIGHT_LOINC: "kg",
}


def convert_glucose(value: float, from_unit: str, to_unit: str = "mg/dL") -> float:
    units = {"mg/dl": "mg/dL", "mmol/l": "mmol/L"}
    src, dst = units.get(from_unit.lower()), units.get(to_unit.lower())
    if src is None or dst is None:
        raise ValueError(f"unsupported glucose unit conversion {from_unit!r} -> {to_unit!r}")
    if src == dst:
        return float(value)
    if src == "mmol/L":
        return float(value) * GLUCOSE_MGDL_PER_MMOLL
    return float(value) / GLUCOSE_MGDL_PER_MMOLL


def convert_temperature(value: float, from_unit: str, to_unit: str = "Cel") -> float:
    units = {"cel": "Cel", "c": "Cel", "°c": "Cel", "[degf]": "F", "f": "F", "°f": "F"}
    src, dst = units.get(from_unit.lower()), units.get(to_unit.lower())
    if src is None or dst is None:
        raise ValueError(f"unsupported temperature unit conversion {from_unit!r} -> {to_unit!r}")
    if src == dst:
        return float(value)
    if src == "F":
        return (float(value) - 32.0) * 5.0 / 9.0
    return float(value) * 9.0 / 5.0 + 32.0


def convert_weight(value: float, from_unit: str, to_unit: str = "kg") -> float:
    units = {"kg": "kg", "[lb_av]": "lb", "lb": "lb", "lbs": "lb"}
    src, dst = units.get(from_unit.lower()), units.get(to_unit.lower())
    if src is None or dst is None:
        raise ValueError(f"unsupported weight unit conversion {from_unit!r} -> {to_unit!r}")
    if src == dst:
        return float(value)
    if src == "lb":
        return float(value) * KG_PER_LB
    return float(value) / KG_PER_LB


_CONVERTERS = {
    GLUCOSE_LOINC: convert_glucose,
    TEMPERATURE_LOINC: convert_temperature,
    WEIGHT_LOINC: convert_weight,
}


def observation_code(resource: dict) -> str | None:
    """First coding code of an Observation/Condition-style ``code`` element."""
    code = resource.get("code")
    if isinstance(code, dict):
        for coding in code.get("coding") or []:
            if isinstance(coding, dict) and isinstance(coding.get("code"), str):
                return coding["code"]
    return None


def normalized_value(resource: dict) -> tuple[float, str] | None:
    """(value, canonical_unit) for an Observation, or None if not numeric.

    Observations whose LOINC code has no converter are returned unchanged
    with their stated unit, so callers can still threshold on them.
    """
    quantity = resource.get("valueQuantity")
    if not isinstance(quantity, dict):
        return None
    value = quantity.get("value")
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    unit = quantity.get("code") or quantity.get("unit") or ""
    code = observation_code(resource)
    converter = _CONVERTERS.get(code or "")
    if converter is None:
        return float(value), str(unit)
    try:
        return converter(float(value), str(unit)), CANONICAL_UNITS[code]  # type: ignore[index]
    except ValueError:
        return float(value), str(unit)
