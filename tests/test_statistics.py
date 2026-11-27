import pytest
from pydantic import ValidationError

from app.schemas.mildiu import StatisticsIn


def valid_statistics() -> dict:
    return {
        "total_capturadas": 500,
        "total_procesadas": 500,
        "total_no_procesadas": 0,
        "total_validas": 480,
        "sin_mildiu": 300,
        "con_mildiu": 140,
        "posible_mildiu": 40,
        "descartadas": 20,
        "georreferenciadas_validas": 470,
        "sin_georreferenciacion_valida": 10,
        "porcentaje_sin_mildiu": 62.5,
        "porcentaje_mildiu": 29.1666666667,
        "porcentaje_posible_mildiu": 8.3333333333,
    }


def test_statistics_accept_consistent_counts() -> None:
    statistics = StatisticsIn.model_validate(valid_statistics())
    assert statistics.calculated_percentages()["porcentaje_mildiu"] == pytest.approx(29.1666667)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("total_no_procesadas", 1),
        ("total_validas", 479),
        ("con_mildiu", 141),
        ("georreferenciadas_validas", 469),
        ("porcentaje_mildiu", 50),
    ],
)
def test_statistics_reject_inconsistent_values(field: str, value: int | float) -> None:
    payload = valid_statistics()
    payload[field] = value
    with pytest.raises(ValidationError):
        StatisticsIn.model_validate(payload)


def test_zero_valid_images_requires_null_percentages() -> None:
    statistics = StatisticsIn(
        total_capturadas=0,
        total_procesadas=0,
        total_no_procesadas=0,
        total_validas=0,
        sin_mildiu=0,
        con_mildiu=0,
        posible_mildiu=0,
        descartadas=0,
        georreferenciadas_validas=0,
        sin_georreferenciacion_valida=0,
    )
    assert statistics.calculated_percentages()["porcentaje_mildiu"] is None
