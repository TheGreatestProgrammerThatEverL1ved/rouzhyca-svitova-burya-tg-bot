"""Finite, nonnegative construction arithmetic, preserving ordinary float rounding."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from fractions import Fraction
import math
import sys
from typing import Any, Iterable


class InvalidPrice(ValueError):
    pass


def pricing_number(value: Any) -> float | Fraction:
    if isinstance(value, bool):
        raise InvalidPrice("price must be a finite nonnegative number")
    try:
        number = float(value)
        # A positive textual/Decimal input must not become an explicit zero.
        if not isinstance(value, Fraction) and number == 0 and Decimal(str(value)) != 0:
            raise InvalidPrice("price input underflows float representation")
    except (TypeError, ValueError, OverflowError, InvalidOperation) as exc:
        raise InvalidPrice("price must be a finite nonnegative number") from exc
    negative = value < 0 if isinstance(value, Fraction) else number < 0
    if not math.isfinite(number) or negative:
        raise InvalidPrice("price must be a finite nonnegative number")
    return value if isinstance(value, Fraction) else number


def pricing_product(values: Iterable[Any]) -> float | Fraction:
    """Retain exact factors once a positive product enters the subnormal range.

    Ordinary products follow the established float order. Exact binary fractions
    prevent a tiny intermediate from becoming zero or losing precision before a
    later large factor restores it. Overflow at any stage remains invalid.
    """
    result: float | Fraction = 1.0
    exact = Fraction(1)
    for raw in values:
        value = pricing_number(raw)
        exact *= Fraction(value)
        if isinstance(result, Fraction) or isinstance(value, Fraction):
            result = exact
        else:
            result *= value
        pricing_number(result)
        if exact > 0 and result < sys.float_info.min:
            result = exact
    return result
