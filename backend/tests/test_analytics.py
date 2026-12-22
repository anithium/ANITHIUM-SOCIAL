from datetime import date, datetime, timezone

import pytest
from fastapi import HTTPException

from app.api.routes.analytics import _utc_bounds


def test_utc_bounds_include_entire_until_day() -> None:
    start, end = _utc_bounds(date(2026, 12, 1), date(2026, 12, 7))

    assert start == datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)
    assert end == datetime(2026, 12, 8, 0, 0, tzinfo=timezone.utc)


def test_utc_bounds_allow_open_ended_range() -> None:
    start, end = _utc_bounds(date(2026, 12, 1), None)

    assert start == datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)
    assert end is None


def test_utc_bounds_reject_reversed_range() -> None:
    with pytest.raises(HTTPException) as exc_info:
        _utc_bounds(date(2026, 12, 8), date(2026, 12, 1))

    assert exc_info.value.status_code == 422



@pytest.mark.parametrize(
    "value, expected",
    [
        ("=1+1", "'=1+1"),
        ("  +SUM(A1:A2)", "'  +SUM(A1:A2)"),
        ("\\t=1+1", "'\\t=1+1"),
        ("\\r@SUM(A1:A2)", "'\\r@SUM(A1:A2)"),
        ("-cmd|' /C calc'!A0", "'-cmd|' /C calc'!A0"),
        ("@SUM(A1:A2)", "'@SUM(A1:A2)"),
        ("Instagram:anithium", "Instagram:anithium"),
        (123, 123),
    ],
)
def test_csv_safe_cell_neutralizes_formula_prefixes(value: object, expected: object) -> None:
    from app.api.routes.analytics import _csv_safe_cell

    assert _csv_safe_cell(value) == expected
