from datetime import datetime, timedelta, timezone

import pytest

from app.worker import stale_job_cutoff


def test_stale_job_cutoff_uses_twenty_minute_utc_window() -> None:
    now = datetime(2026, 12, 28, 7, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))

    cutoff = stale_job_cutoff(now)

    assert cutoff == datetime(2026, 12, 28, 1, 40, tzinfo=timezone.utc)


def test_stale_job_cutoff_normalizes_utc_aware_input() -> None:
    now = datetime(2026, 12, 28, 2, 0, tzinfo=timezone.utc)

    assert stale_job_cutoff(now) == datetime(2026, 12, 28, 1, 40, tzinfo=timezone.utc)


def test_stale_job_cutoff_rejects_naive_datetime() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        stale_job_cutoff(datetime(2026, 12, 28, 2, 0))
