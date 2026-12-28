"""Grading by PREREGISTRATION section 9, in exact ``Decimal`` (BACK-01).

- ``error = (predicted - actual) / actual``, kept signed.
- CALLED IT when ``|error| <= 3%`` (``BAND``) against the first-reported actual. An error of
  exactly 3% is inside the band; anything larger in absolute value is not, however it would be
  displayed. The comparison is made without rounding: ``|predicted - actual| <= BAND x actual``
  is evaluated exactly (both sides are finite decimals, so the product and the difference are
  exact), which is the same test as ``|error| <= BAND`` with no division in the way.
- MISSED carries ``|error|`` and a direction: ``over`` (predicted above actual) or ``under``.
- A model call also needs the actual inside its 80% interval under section 9. This module
  grades the point only (the baseline-only rule); a caller that grades a model point here
  must say that the baseline-only rule was used.

Pure: no store, no clock. Inputs must be ``Decimal``: a float raises ``TypeError``, because a
binary float cannot hold a crore value exactly.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, localcontext

BAND = Decimal("0.03")

OVER = "over"
UNDER = "under"
EXACT = "exact"


@dataclass(frozen=True)
class Grade:
    """One graded point: the signed error, its absolute value, the verdict and the direction."""

    error: Decimal
    abs_error: Decimal
    called_it: bool
    direction: str


def _require_decimal(value: object, name: str) -> Decimal:
    if type(value) is not Decimal:
        raise TypeError(
            f"{name} must be a Decimal (got {type(value).__name__}); grading has no float path"
        )
    if not value.is_finite():
        raise ValueError(f"{name} must be a finite Decimal")
    return value


def grade(predicted: Decimal, actual: Decimal) -> Grade:
    """Grade ``predicted`` against the first-reported ``actual`` (section 9)."""
    predicted = _require_decimal(predicted, "predicted")
    actual = _require_decimal(actual, "actual")
    if actual <= 0:
        raise ValueError("actual must be positive (revenue from operations in INR crore)")
    with localcontext() as ctx:
        ctx.prec = 28
        ctx.rounding = ROUND_HALF_EVEN
        error = (predicted - actual) / actual
    # Exact comparison: unary minus, subtraction of two short decimals and the product with
    # BAND are exact at any precision these values reach, so nothing is rounded here.
    with localcontext() as ctx:
        ctx.prec = 60
        called_it = abs(predicted - actual) <= BAND * actual
    if predicted > actual:
        direction = OVER
    elif predicted < actual:
        direction = UNDER
    else:
        direction = EXACT
    return Grade(error=error, abs_error=abs(error), called_it=called_it, direction=direction)


__all__ = ["BAND", "EXACT", "OVER", "UNDER", "Grade", "grade"]
