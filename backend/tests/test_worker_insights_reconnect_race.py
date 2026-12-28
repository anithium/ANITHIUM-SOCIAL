import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app import worker


class FakeResult:
    def __init__(self, values=None):
        self.values = values or []

    def scalars(self):
        return self

    def all(self):
        return self.values


class FakeSession:
    def __init__(self, *, account=None, scalar_values=None):
        self.account = account
        self.scalar_values = iter(scalar_values or [])
        self.executed = []
        self.committed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    async def execute(self, statement):
        self.executed.append(statement)
        return FakeResult([self.account.id] if self.account else [])

    async def get(self, _model, _account_id):
        return self.account

    def expunge(self, _account):
        return None

    async def scalar(self, _statement):
        return next(self.scalar_values)

    async def commit(self):
        self.committed = True


class FakeLock:
    async def acquire(self):
        return True

    async def release(self):
        return None


class FakeRedis:
    def lock(self, *_args, **_kwargs):
        return FakeLock()

    async def hdel(self, *_args, **_kwargs):
        return None

    async def hset(self, *_args, **_kwargs):
        return None

    async def expire(self, *_args, **_kwargs):
        return True


@pytest.mark.parametrize("reconnect_during", ["profile", "insights"])
def test_reconnect_during_provider_io_discards_old_insights_run(
    monkeypatch, reconnect_during
):
    account_id = uuid4()
    old_account = SimpleNamespace(
        id=account_id,
        platform="instagram",
        status="active",
        access_token_encrypted="old-token",
        scopes=["instagram_manage_insights"],
        last_insights_synced_at=None,
    )
    current_account = SimpleNamespace(
        id=account_id,
        platform="instagram",
        status="active",
        access_token_encrypted="old-token",
        scopes=["instagram_manage_insights"],
        last_insights_synced_at=None,
    )

    selection_db = FakeSession(account=old_account)
    load_db = FakeSession(account=old_account)
    profile_save_db = FakeSession(scalar_values=[current_account])
    range_db = FakeSession(scalar_values=[None])
    insights_save_db = FakeSession(scalar_values=[current_account])
    checkpoint_db = FakeSession(scalar_values=[current_account])
    sessions = iter(
        [
            selection_db,
            load_db,
            profile_save_db,
            range_db,
            insights_save_db,
            checkpoint_db,
        ]
    )
    monkeypatch.setattr(worker, "SessionFactory", lambda: next(sessions))

    async def fetch_profile(_account):
        if reconnect_during == "profile":
            current_account.access_token_encrypted = "new-token"
        return {"followers_count": 100, "media_count": 10}

    async def fetch_insights(_account, **_kwargs):
        if reconnect_during == "insights":
            current_account.access_token_encrypted = "new-token"
        return [
            {
                "name": "reach",
                "period": "day",
                "values": [{"value": 25, "end_time": "2026-12-28T00:00:00+00:00"}],
            }
        ]

    monkeypatch.setattr(worker, "fetch_account_profile", fetch_profile)
    monkeypatch.setattr(worker, "fetch_account_insights_range", fetch_insights)

    result = asyncio.run(worker.sync_instagram_insights({"redis": FakeRedis()}))

    assert result == {
        "accounts_processed": 0,
        "snapshots_saved": 0 if reconnect_during == "profile" else 2,
        "accounts_failed": 0,
    }
    assert profile_save_db.committed is (reconnect_during == "insights")
    assert len(profile_save_db.executed) == (0 if reconnect_during == "profile" else 1)
    assert not insights_save_db.executed
    assert not insights_save_db.committed
    assert not checkpoint_db.committed
    assert current_account.last_insights_synced_at is None
