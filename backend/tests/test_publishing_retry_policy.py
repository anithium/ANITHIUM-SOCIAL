import pytest

from app.worker import publishing_retry_delay_seconds


def test_publishing_retry_backoff_grows_exponentially() -> None:
    assert publishing_retry_delay_seconds(1) == 60
    assert publishing_retry_delay_seconds(2) == 120
    assert publishing_retry_delay_seconds(3) == 240


def test_publishing_retry_backoff_is_capped_at_fifteen_minutes() -> None:
    assert publishing_retry_delay_seconds(5) == 900
    assert publishing_retry_delay_seconds(10) == 900


def test_publishing_retry_backoff_rejects_invalid_attempt_count() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        publishing_retry_delay_seconds(0)
