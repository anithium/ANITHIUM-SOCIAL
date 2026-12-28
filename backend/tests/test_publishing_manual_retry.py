import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from app.api.routes import posts


class FakeResult:
    def __init__(self, *, scalar=None, row=None):
        self.scalar = scalar
        self.row = row

    def scalar_one_or_none(self):
        return self.scalar

    def scalar_one(self):
        return self.scalar

    def one_or_none(self):
        return self.row


class FakeDB:
    def __init__(self, *, job_status="failed", post_status="failed",
                 variant_status="failed", active_job=None):
        self.workspace_id = uuid4()
        self.job_id = uuid4()
        self.post_id = uuid4()
        self.variant_id = uuid4()
        self.user_id = uuid4()
        self.job = SimpleNamespace(
            id=self.job_id,
            status=job_status,
            scheduled_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
            started_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
            finished_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
            attempts=2,
            max_attempts=3,
            last_error="temporary error",
            provider_post_id=None,
        )
        self.variant = SimpleNamespace(id=self.variant_id, status=variant_status)
        self.post = SimpleNamespace(
            id=self.post_id,
            status=post_status,
            approval_status="not_required",
            scheduled_at=None,
        )
        self.account = SimpleNamespace(status="active", platform="instagram")
        self.active_job = active_job
        self.committed = False
        self.added = []
        self.calls = 0
        self.statements = []

    async def execute(self, statement):
        self.statements.append(statement)
        self.calls += 1
        if self.calls == 1:
            return FakeResult(scalar=self.post_id)
        if self.calls == 2:
            return FakeResult(row=(self.job, self.variant, self.post, self.account))
        if self.calls == 3:
            return FakeResult(scalar=False)
        if self.calls == 4:
            return FakeResult(scalar=self.active_job)
        raise AssertionError("Unexpected database query")

    def add(self, value):
        self.added.append(value)

    async def commit(self):
        self.committed = True

    async def rollback(self):
        return None


def assert_post_then_job_lock_order(db):
    post_lock = str(db.statements[0].compile(dialect=postgresql.dialect()))
    job_lock = str(db.statements[1].compile(dialect=postgresql.dialect()))
    assert "FOR UPDATE OF posts" in post_lock
    assert "FOR UPDATE OF publishing_jobs" in job_lock


@pytest.mark.parametrize(
    ("job_status", "post_status", "variant_status"),
    [
        ("unknown", "unknown", "unknown"),
        ("processing", "publishing", "publishing"),
        ("scheduled", "scheduled", "scheduled"),
        ("failed", "failed", "published"),
        ("failed", "published", "failed"),
    ],
)
def test_manual_retry_rejects_non_definite_failure(
    monkeypatch, job_status, post_status, variant_status
):
    db = FakeDB(
        job_status=job_status,
        post_status=post_status,
        variant_status=variant_status,
    )
    monkeypatch.setattr(posts, "require_workspace_role", AsyncMock())
    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            posts.retry_failed_publishing_job(
                db.workspace_id, db.job_id, SimpleNamespace(id=db.user_id), db,
            )
        )
    assert exc.value.status_code == 409
    assert not db.committed
    assert_post_then_job_lock_order(db)


def test_manual_retry_rejects_when_another_job_is_active(monkeypatch):
    db = FakeDB(active_job=uuid4())
    monkeypatch.setattr(posts, "require_workspace_role", AsyncMock())
    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            posts.retry_failed_publishing_job(
                db.workspace_id, db.job_id, SimpleNamespace(id=db.user_id), db,
            )
        )
    assert exc.value.status_code == 409
    assert "already active" in exc.value.detail
    assert not db.committed
    assert_post_then_job_lock_order(db)


def test_manual_retry_resets_only_a_confirmed_failed_job(monkeypatch):
    db = FakeDB()
    monkeypatch.setattr(posts, "require_workspace_role", AsyncMock())
    result = asyncio.run(
        posts.retry_failed_publishing_job(
            db.workspace_id, db.job_id, SimpleNamespace(id=db.user_id), db,
        )
    )
    assert result["status"] == "scheduled"
    assert db.job.status == "scheduled"
    assert db.post.status == "scheduled"
    assert db.variant.status == "scheduled"
    assert db.job.attempts == 0
    assert db.job.started_at is None
    assert db.job.finished_at is None
    assert db.job.last_error is None
    assert db.job.provider_post_id is None
    assert db.job.scheduled_at <= datetime.now(timezone.utc)
    assert db.committed
    assert len(db.added) == 1
    assert_post_then_job_lock_order(db)
