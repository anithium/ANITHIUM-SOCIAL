import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from app.worker import (
    PUBLISHING_BATCH_SIZE,
    PUBLISHING_CONCURRENCY,
    WORKER_JOB_STATE_TTL_SECONDS,
    stale_job_cutoff,
    track_worker_job,
)


def test_publishing_claim_batch_never_exceeds_worker_concurrency() -> None:
    assert PUBLISHING_BATCH_SIZE == PUBLISHING_CONCURRENCY
    assert PUBLISHING_BATCH_SIZE == 2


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


class FakeRedis:
    def __init__(self):
        self.hashes = {}
        self.expirations = {}

    async def hset(self, key, *, mapping):
        self.hashes.setdefault(key, {}).update(mapping)

    async def expire(self, key, seconds):
        self.expirations[key] = seconds
        return True

    async def hdel(self, key, *fields):
        state = self.hashes.setdefault(key, {})
        for field in fields:
            state.pop(field, None)
        return len(fields)


def test_track_worker_job_records_success_and_safe_result() -> None:
    redis = FakeRedis()

    @track_worker_job("sample")
    async def job(ctx):
        return {"processed": 3, "ok": True}

    result = asyncio.run(job({"redis": redis}))

    state = redis.hashes["anithium-social:worker:job:sample"]
    assert result == {"processed": 3, "ok": True}
    assert state["last_status"] == "succeeded"
    assert state["last_result"] == '{"processed":3,"ok":true}'
    assert state["last_error"] == ""
    assert int(state["last_duration_ms"]) >= 0
    assert state["last_started_at"]
    assert state["last_finished_at"]
    assert redis.expirations["anithium-social:worker:job:sample"] == WORKER_JOB_STATE_TTL_SECONDS


def test_track_worker_job_clears_previous_run_fields_when_new_run_starts() -> None:
    redis = FakeRedis()
    key = "anithium-social:worker:job:sample"
    redis.hashes[key] = {
        "last_status": "succeeded",
        "last_finished_at": "2026-12-27T10:00:00+00:00",
        "last_duration_ms": "1200",
        "last_result": '{"processed":5}',
    }

    @track_worker_job("sample")
    async def job(ctx):
        state = redis.hashes[key]
        assert state["last_status"] == "running"
        assert state["last_started_at"]
        assert "last_finished_at" not in state
        assert "last_duration_ms" not in state
        assert "last_result" not in state
        return {"processed": 1}

    asyncio.run(job({"redis": redis}))


def test_track_worker_job_records_failure_and_reraises() -> None:
    redis = FakeRedis()

    @track_worker_job("sample")
    async def job(ctx):
        raise ValueError("sensitive provider response must not be stored")

    with pytest.raises(ValueError, match="sensitive provider response"):
        asyncio.run(job({"redis": redis}))

    state = redis.hashes["anithium-social:worker:job:sample"]
    assert state["last_status"] == "failed"
    assert state["last_error"] == "ValueError"
    assert "sensitive provider response" not in str(state)
    assert state["last_finished_at"]


def test_track_worker_job_requires_arq_redis_context() -> None:
    @track_worker_job("sample")
    async def job(ctx):
        return {"processed": 1}

    with pytest.raises(RuntimeError, match="Redis connection is missing"):
        asyncio.run(job({}))


def test_stale_recovery_preserves_a_publish_already_confirmed_in_database() -> None:
    from types import SimpleNamespace

    from app.worker import reconcile_stale_publishing_job

    now = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    job = SimpleNamespace(
        status="processing",
        finished_at=None,
        last_error="old error",
        attempts=1,
        attempt_history=[],
    )
    variant = SimpleNamespace(status="publishing")
    post = SimpleNamespace(status="published", published_at=now)

    outcome = reconcile_stale_publishing_job(job, variant, post, now=now)

    assert outcome == "published"
    assert job.status == "published"
    assert job.finished_at == now
    assert job.last_error is None
    assert variant.status == "published"
    assert post.status == "published"
    assert job.attempt_history[-1]["event"] == "published"


def test_stale_recovery_marks_unconfirmed_publish_unknown_without_retrying() -> None:
    from types import SimpleNamespace

    from app.worker import reconcile_stale_publishing_job

    now = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    job = SimpleNamespace(
        status="processing",
        finished_at=None,
        last_error=None,
        attempts=2,
        attempt_history=[],
    )
    variant = SimpleNamespace(status="publishing")
    post = SimpleNamespace(status="publishing", published_at=None)

    outcome = reconcile_stale_publishing_job(job, variant, post, now=now)

    assert outcome == "unknown"
    assert job.status == "unknown"
    assert job.finished_at == now
    assert variant.status == "unknown"
    assert post.status == "unknown"
    assert job.attempt_history[-1]["event"] == "unknown"


@pytest.mark.parametrize(
    ("post_status", "variant_status", "expected_variant"),
    [
        ("draft", "published", "published"),
        ("scheduled", "published", "published"),
        ("failed", "failed", "unknown"),
        ("publishing", "publishing", "unknown"),
    ],
)
def test_stale_recovery_never_downgrades_confirmed_variant(
    post_status, variant_status, expected_variant
) -> None:
    from types import SimpleNamespace

    from app.worker import reconcile_stale_publishing_job

    now = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    job = SimpleNamespace(
        status="processing",
        finished_at=None,
        last_error=None,
        attempts=1,
        attempt_history=[],
    )
    variant = SimpleNamespace(status=variant_status)
    post = SimpleNamespace(status=post_status, published_at=None)

    outcome = reconcile_stale_publishing_job(job, variant, post, now=now)

    assert outcome == "unknown"
    assert variant.status == expected_variant
    assert post.status == "unknown"
    assert job.status == "unknown"
    assert job.attempt_history[-1]["event"] == "unknown"
