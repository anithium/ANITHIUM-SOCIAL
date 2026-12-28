from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes.analytics import _utc_bounds, validate_insights_account_access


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
        ("\t=1+1", "'\t=1+1"),
        ("\r@SUM(A1:A2)", "'\r@SUM(A1:A2)"),
        ("-cmd|' /C calc'!A0", "'-cmd|' /C calc'!A0"),
        ("@SUM(A1:A2)", "'@SUM(A1:A2)"),
        ("Instagram:anithium", "Instagram:anithium"),
        (123, 123),
    ],
)
def test_csv_safe_cell_neutralizes_formula_prefixes(value: object, expected: object) -> None:
    from app.api.routes.analytics import _csv_safe_cell
    assert _csv_safe_cell(value) == expected


def test_normalize_insights_metrics_preserves_lifetime_values() -> None:
    from app.api.routes.analytics import _normalize_insights_metrics
    metrics = _normalize_insights_metrics([
        {"name": "views", "title": "Views", "values": [{"value": 1250}]},
        {"name": "likes", "period": "lifetime", "values": [{"value": 42}]},
        "invalid-entry",
    ])
    assert metrics == [
        {"name": "views", "title": "Views", "description": None, "period": "lifetime", "values": [{"value": 1250}]},
        {"name": "likes", "title": None, "description": None, "period": "lifetime", "values": [{"value": 42}]},
    ]


def test_normalize_insights_metrics_rejects_unexpected_payload() -> None:
    from app.api.routes.analytics import _normalize_insights_metrics
    with pytest.raises(HTTPException) as exc_info:
        _normalize_insights_metrics({"unexpected": "shape"})
    assert exc_info.value.status_code == 502


@pytest.mark.parametrize(
    "account",
    [
        SimpleNamespace(status="reauth_required", access_token_encrypted="encrypted", scopes=["instagram_manage_insights"]),
        SimpleNamespace(status="active", access_token_encrypted=None, scopes=["instagram_manage_insights"]),
    ],
)
def test_insights_access_rejects_disconnected_or_missing_credentials(account) -> None:
    with pytest.raises(HTTPException) as exc:
        validate_insights_account_access(account)
    assert exc.value.status_code == 409


def test_insights_access_rejects_missing_permission() -> None:
    account = SimpleNamespace(status="active", access_token_encrypted="encrypted", scopes=["instagram_basic"])
    with pytest.raises(HTTPException) as exc:
        validate_insights_account_access(account)
    assert exc.value.status_code == 409
    assert "permission" in exc.value.detail


def test_insights_access_accepts_active_account_with_permission() -> None:
    account = SimpleNamespace(status="active", access_token_encrypted="encrypted", scopes=["instagram_manage_insights"])
    validate_insights_account_access(account)


def test_insight_snapshot_rows_uses_provider_end_time_and_preserves_values() -> None:
    from uuid import uuid4
    from app.services.instagram_insights import insight_snapshot_rows
    account_id = uuid4()
    captured_at = datetime(2026, 12, 23, 4, 15, tzinfo=timezone.utc)
    rows = insight_snapshot_rows(account_id, [
        {"name": "reach", "period": "day", "values": [
            {"value": 128, "end_time": "2026-12-22T08:00:00+0000"},
            {"value": 141, "end_time": "2026-12-23T08:00:00+0000"},
        ]},
    ], captured_at)
    assert [row["snapshot_date"] for row in rows] == [date(2026, 12, 22), date(2026, 12, 23)]
    assert [row["value"] for row in rows] == [128, 141]
    assert all(row["account_id"] == account_id for row in rows)


def test_insight_snapshot_rows_ignores_malformed_provider_dates() -> None:
    from uuid import uuid4
    from app.services.instagram_insights import insight_snapshot_rows
    rows = insight_snapshot_rows(uuid4(), [
        {"name": "reach", "period": "day", "values": [{"value": 5, "end_time": "not-a-date"}]},
    ], datetime(2026, 12, 23, tzinfo=timezone.utc))
    assert rows == []


def test_insight_snapshot_rows_requires_timezone_aware_capture_time() -> None:
    from uuid import uuid4
    from app.services.instagram_insights import insight_snapshot_rows
    with pytest.raises(ValueError, match="timezone-aware"):
        insight_snapshot_rows(uuid4(), [], datetime(2026, 12, 23))


def test_insight_snapshot_rows_deduplicates_metric_dates() -> None:
    from uuid import uuid4
    from app.services.instagram_insights import insight_snapshot_rows
    rows = insight_snapshot_rows(uuid4(), [
        {"name": "reach", "period": "day", "values": [
            {"value": 10, "end_time": "2026-12-22T00:00:00+00:00"},
            {"value": 12, "end_time": "2026-12-22T12:00:00+00:00"},
        ]},
    ], datetime(2026, 12, 23, tzinfo=timezone.utc))
    assert len(rows) == 1
    assert rows[0]["value"] == 12


def test_normalize_insights_metrics_supports_total_value_payload() -> None:
    from app.services.instagram_insights import normalize_insights_metrics
    metrics = normalize_insights_metrics([
        {"name": "total_interactions", "period": "day", "total_value": {"value": 42}},
    ])
    assert metrics == [
        {"name": "total_interactions", "title": None, "description": None, "period": "day", "values": [{"value": 42}]},
    ]


def test_split_insights_date_range_keeps_windows_within_30_days() -> None:
    from app.services.instagram_insights import split_insights_date_range
    windows = split_insights_date_range(date(2026, 1, 1), date(2026, 3, 31))
    assert windows == [
        (date(2026, 1, 1), date(2026, 1, 30)),
        (date(2026, 1, 31), date(2026, 3, 1)),
        (date(2026, 3, 2), date(2026, 3, 31)),
    ]
    assert all((end - start).days + 1 <= 30 for start, end in windows)


def test_split_insights_date_range_rejects_reversed_dates() -> None:
    from app.services.instagram_insights import split_insights_date_range
    with pytest.raises(ValueError, match="on or before"):
        split_insights_date_range(date(2026, 2, 1), date(2026, 1, 1))


def test_profile_snapshot_rows_capture_current_profile_counters() -> None:
    from uuid import uuid4
    from app.services.instagram_insights import profile_snapshot_rows
    account_id = uuid4()
    captured_at = datetime(2026, 12, 28, 4, 15, tzinfo=timezone.utc)
    rows = profile_snapshot_rows(
        account_id,
        {"username": "anithium", "followers_count": 2, "media_count": 11},
        captured_at,
    )
    assert {row["metric_name"]: row["value"] for row in rows} == {
        "followers_count": 2,
        "media_count": 11,
    }
    assert all(row["account_id"] == account_id for row in rows)
    assert all(row["snapshot_date"] == date(2026, 12, 28) for row in rows)
    assert all(row["period"] == "day" for row in rows)


def test_profile_snapshot_rows_ignores_missing_or_invalid_counters() -> None:
    from uuid import uuid4
    from app.services.instagram_insights import profile_snapshot_rows
    rows = profile_snapshot_rows(
        uuid4(),
        {"followers_count": -1, "media_count": "11"},
        datetime(2026, 12, 28, tzinfo=timezone.utc),
    )
    assert rows == []


def test_profile_snapshot_rows_requires_timezone_aware_capture_time() -> None:
    from uuid import uuid4
    from app.services.instagram_insights import profile_snapshot_rows
    with pytest.raises(ValueError, match="timezone-aware"):
        profile_snapshot_rows(uuid4(), {"followers_count": 2}, datetime(2026, 12, 28))
