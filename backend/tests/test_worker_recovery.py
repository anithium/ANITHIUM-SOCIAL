from datetime import datetime, timedelta, timezone

import pytest

from app.worker import stale_job_cutoff


def test_stale_job_cutoff_uses_twenty_minute_window() -> None:
    now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)

    assert stale_job_cutoff(now) == now - timedelta(minutes=20)


def test_stale_job_cutoff_normalizes_timezone_to_utc() -> None:
    local = timezone(timedelta(hours=5, minutes=30))
    now = datetime(2026, 12, 22, 17, 30, tzinfo=local)

    assert stale_job_cutoff(now) == datetime(2026, 12, 22, 11, 40, tzinfo=timezone.utc)


def test_stale_job_cutoff_rejects_naive_datetime() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        stale_job_cutoff(datetime(2026, 12, 22, 12, 0))
