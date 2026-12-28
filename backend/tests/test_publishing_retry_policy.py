import pytest

from app.db.models import PublishingJob
from app.worker import append_publishing_attempt_event, publishing_retry_delay_seconds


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


def test_attempt_history_records_lifecycle_without_error_payloads() -> None:
    job = PublishingJob(attempts=2, attempt_history=[])

    append_publishing_attempt_event(job, "started")
    append_publishing_attempt_event(job, "retry_scheduled", retry_delay_seconds=120)

    assert [event["event"] for event in job.attempt_history] == [
        "started",
        "retry_scheduled",
    ]
    assert job.attempt_history[-1]["retry_delay_seconds"] == 120
    assert all("token" not in str(event).lower() for event in job.attempt_history)


def test_attempt_history_is_bounded_to_fifty_events() -> None:
    job = PublishingJob(attempts=1, attempt_history=[])

    for index in range(55):
        append_publishing_attempt_event(job, f"event_{index}")

    assert len(job.attempt_history) == 50
    assert job.attempt_history[0]["event"] == "event_5"
