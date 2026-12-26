"""PREREGISTRATION section 9 grading: signed Decimal error, |error| <= 3% inside, exactly 3% in."""

from __future__ import annotations

from decimal import Decimal

import pytest
from nowcaster.grading import BAND, EXACT, OVER, UNDER, Grade, grade

D = Decimal


def test_band_is_three_percent() -> None:
    assert D("0.03") == BAND
    assert type(BAND) is Decimal


def test_error_is_signed_and_relative_to_the_actual() -> None:
    over = grade(D("110.00"), D("100.00"))
    under = grade(D("95.00"), D("100.00"))
    assert over == Grade(error=D("0.1"), abs_error=D("0.1"), called_it=False, direction=OVER)
    assert under.error == D("-0.05")
    assert under.abs_error == D("0.05")
    assert under.direction == UNDER
    assert not under.called_it


@pytest.mark.parametrize("predicted", ["103.00", "97.00"])
def test_exactly_three_percent_is_called_it(predicted: str) -> None:
    result = grade(D(predicted), D("100.00"))
    assert result.abs_error == D("0.03")
    assert result.called_it


@pytest.mark.parametrize("predicted", ["103.00000001", "96.99999999"])
def test_a_hair_outside_three_percent_is_missed(predicted: str) -> None:
    result = grade(D(predicted), D("100"))
    assert result.abs_error == D("0.0300000001")
    assert not result.called_it


def test_no_rounding_before_the_comparison() -> None:
    """0.03000000001 would display as 3.00%, but it is outside the band."""
    actual = D("12345.67")
    predicted = actual * D("1.03") + D("0.0000001")
    result = grade(predicted, actual)
    assert f"{result.abs_error * 100:.2f}" == "3.00"
    assert not result.called_it
    assert grade(actual * D("1.03"), actual).called_it


def test_exact_prediction() -> None:
    result = grade(D("100.00"), D("100.00"))
    assert result == Grade(error=D("0"), abs_error=D("0"), called_it=True, direction=EXACT)


@pytest.mark.parametrize(
    "predicted, actual", [(103.0, D("100")), (D("103"), 100.0), (103, D("100"))]
)
def test_non_decimal_input_raises_type_error(predicted: object, actual: object) -> None:
    with pytest.raises(TypeError, match="Decimal"):
        grade(predicted, actual)  # type: ignore[arg-type]


@pytest.mark.parametrize("actual", ["0", "-1.00"])
def test_non_positive_actual_raises_value_error(actual: str) -> None:
    with pytest.raises(ValueError, match="positive"):
        grade(D("1.00"), D(actual))


@pytest.mark.parametrize("bad", ["NaN", "Infinity"])
def test_non_finite_input_raises_value_error(bad: str) -> None:
    with pytest.raises(ValueError, match="finite"):
        grade(D(bad), D("100"))
