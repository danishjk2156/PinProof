"""Deterministic exact-rational unit normalizer for PinProof Z3 verification."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from fractions import Fraction


class UnitNormalizationError(ValueError):
    """Raised when a value or unit cannot be deterministically normalized."""


class MissingOrInvalidValueError(UnitNormalizationError):
    """Raised when a numeric value is missing, NOT_FOUND, or unparseable."""


class UnknownUnitError(UnitNormalizationError):
    """Raised when a unit string is missing or unrecognized."""


# Exact rational multipliers to SI base units (V, A, F, Ohm, C, C/W, %)
_UNIT_FACTORS: dict[str, tuple[str, Fraction]] = {
    # Voltage -> V
    "V": ("V", Fraction(1, 1)),
    "mV": ("V", Fraction(1, 1000)),
    "uV": ("V", Fraction(1, 1_000_000)),
    "µV": ("V", Fraction(1, 1_000_000)),
    "kV": ("V", Fraction(1000, 1)),
    # Current -> A
    "A": ("A", Fraction(1, 1)),
    "mA": ("A", Fraction(1, 1000)),
    "uA": ("A", Fraction(1, 1_000_000)),
    "µA": ("A", Fraction(1, 1_000_000)),
    "nA": ("A", Fraction(1, 1_000_000_000)),
    # Capacitance -> F
    "F": ("F", Fraction(1, 1)),
    "mF": ("F", Fraction(1, 1000)),
    "uF": ("F", Fraction(1, 1_000_000)),
    "µF": ("F", Fraction(1, 1_000_000)),
    "nF": ("F", Fraction(1, 1_000_000_000)),
    "pF": ("F", Fraction(1, 1_000_000_000_000)),
    # Resistance -> Ohm
    "Ohm": ("Ohm", Fraction(1, 1)),
    "ohm": ("Ohm", Fraction(1, 1)),
    "Ω": ("Ohm", Fraction(1, 1)),
    "mOhm": ("Ohm", Fraction(1, 1000)),
    "mΩ": ("Ohm", Fraction(1, 1000)),
    "kOhm": ("Ohm", Fraction(1000, 1)),
    "kΩ": ("Ohm", Fraction(1000, 1)),
    "MOhm": ("Ohm", Fraction(1_000_000, 1)),
    "MΩ": ("Ohm", Fraction(1_000_000, 1)),
    # Temperature -> C
    "C": ("C", Fraction(1, 1)),
    "°C": ("C", Fraction(1, 1)),
    "degC": ("C", Fraction(1, 1)),
    # Thermal resistance -> C/W
    "C/W": ("C/W", Fraction(1, 1)),
    "°C/W": ("C/W", Fraction(1, 1)),
    "K/W": ("C/W", Fraction(1, 1)),
    # Percentage -> %
    "%": ("%", Fraction(1, 1)),
    "pct": ("%", Fraction(1, 1)),
}


def parse_exact_decimal(raw_value: str | float | int | None) -> Fraction:
    """Parse a numeric value into an exact Fraction, failing closed on missing/invalid data."""
    if raw_value is None:
        raise MissingOrInvalidValueError("Value is None")
    text = str(raw_value).strip()
    if not text or text.upper() in {"NOT_FOUND", "UNKNOWN", "N/A", "NONE"}:
        raise MissingOrInvalidValueError(f"Missing or non-numeric value: {raw_value!r}")
    try:
        dec = Decimal(text)
    except InvalidOperation as exc:
        raise MissingOrInvalidValueError(f"Invalid numeric literal: {raw_value!r}") from exc
    if not dec.is_finite():
        raise MissingOrInvalidValueError(f"Non-finite numeric literal: {raw_value!r}")
    return Fraction(dec)


def normalize_to_si(
    raw_value: str | float | int | None,
    unit: str | None,
    expected_dimension: str | None = None,
) -> tuple[Fraction, str]:
    """Normalize a value and unit string to its exact SI Fraction and canonical SI unit."""
    if not unit or not unit.strip():
        raise UnknownUnitError(f"Missing unit for value {raw_value!r}")
    unit_key = unit.strip()
    if unit_key not in _UNIT_FACTORS:
        raise UnknownUnitError(f"Unrecognized unit: {unit!r}")

    si_unit, factor = _UNIT_FACTORS[unit_key]
    if expected_dimension is not None and si_unit != expected_dimension:
        raise UnknownUnitError(
            f"Unit {unit!r} has SI dimension {si_unit!r}, expected {expected_dimension!r}"
        )

    exact_val = parse_exact_decimal(raw_value)
    return exact_val * factor, si_unit
