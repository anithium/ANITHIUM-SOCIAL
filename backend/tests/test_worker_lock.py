import pytest

from app.worker import WORKER_SYNC_LOCK_TIMEOUT_SECONDS, redis_singleton_job


class FakeLock:
    def __init__(self, acquired: bool = True, release_error: Exception | None = None):
        self.acquired = acquired
        self.release_error = release_error
        self.release_calls = 0

    async def acquire(self) -> bool:
        return self.acquired

    async def release(self) -> None:
        self.release_calls += 1
        if self.release_error:
            raise self.release_error


class FakeRedis:
    def __init__(self, lock: FakeLock):
        self.fake_lock = lock
        self.lock_args = None

    def lock(self, name: str, *, timeout: int, blocking: bool):
        self.lock_args = (name, timeout, blocking)
        return self.fake_lock


@pytest.mark.asyncio
async def test_singleton_job_acquires_and_releases_redis_lock() -> None:
    lock = FakeLock()
    redis = FakeRedis(lock)
    calls = 0

    @redis_singleton_job("test-sync")
    async def job(ctx):
        nonlocal calls
        calls += 1
        return {"processed": 3}

    result = await job({"redis": redis})

    assert result == {"processed": 3}
    assert calls == 1
    assert lock.release_calls == 1
    assert redis.lock_args == (
        "anithium-social:worker-lock:test-sync",
        WORKER_SYNC_LOCK_TIMEOUT_SECONDS,
        False,
    )


@pytest.mark.asyncio
async def test_singleton_job_skips_when_another_worker_holds_lock() -> None:
    lock = FakeLock(acquired=False)
    redis = FakeRedis(lock)
    calls = 0

    @redis_singleton_job("test-sync")
    async def job(ctx):
        nonlocal calls
        calls += 1
        return {"processed": 1}

    result = await job({"redis": redis})

    assert result == {"skipped": 1}
    assert calls == 0
    assert lock.release_calls == 0


@pytest.mark.asyncio
async def test_singleton_job_releases_lock_when_job_raises() -> None:
    lock = FakeLock()
    redis = FakeRedis(lock)

    @redis_singleton_job("test-sync")
    async def job(ctx):
        raise ValueError("provider failure")

    with pytest.raises(ValueError, match="provider failure"):
        await job({"redis": redis})

    assert lock.release_calls == 1


@pytest.mark.asyncio
async def test_singleton_job_does_not_mask_job_error_if_lock_expired() -> None:
    lock = FakeLock(release_error=RuntimeError("lock no longer owned"))
    redis = FakeRedis(lock)

    @redis_singleton_job("test-sync")
    async def job(ctx):
        raise ValueError("original failure")

    with pytest.raises(ValueError, match="original failure"):
        await job({"redis": redis})

    assert lock.release_calls == 1


@pytest.mark.asyncio
async def test_singleton_job_requires_arq_redis_context() -> None:
    @redis_singleton_job("test-sync")
    async def job(ctx):
        return {"processed": 1}

    with pytest.raises(RuntimeError, match="Redis connection is missing"):
        await job({})
