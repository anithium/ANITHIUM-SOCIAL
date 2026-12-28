from types import SimpleNamespace
from uuid import uuid4

import asyncio
from sqlalchemy.dialects import postgresql

from app import worker


class FakeResult:
    def __init__(self, *, scalar_values=None, row=None):
        self.scalar_values = scalar_values or []
        self.row = row

    def scalars(self):
        return self

    def all(self):
        return self.scalar_values

    def one_or_none(self):
        return self.row

    def scalar_one_or_none(self):
        return self.row


class FakeSession:
    def __init__(self, results):
        self.results = iter(results)
        self.statements = []
        self.added = []
        self.committed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def execute(self, statement):
        self.statements.append(statement)
        return next(self.results)

    def add(self, value):
        self.added.append(value)

    async def commit(self):
        self.committed = True


class FakeLock:
    async def acquire(self):
        return True

    async def release(self):
        return None


class FakeRedis:
    def __init__(self):
        self.hashes = {}

    def lock(self, *_args, **_kwargs):
        return FakeLock()

    async def hdel(self, key, *fields):
        state = self.hashes.setdefault(key, {})
        for field in fields:
            state.pop(field, None)

    async def hset(self, key, *, mapping):
        self.hashes.setdefault(key, {}).update(mapping)

    async def expire(self, *_args, **_kwargs):
        return True


def test_stale_recovery_locks_post_before_publishing_job(monkeypatch) -> None:
    job_id = uuid4()
    post_id = uuid4()
    workspace_id = uuid4()
    user_id = uuid4()
    variant_id = uuid4()
    post = SimpleNamespace(
        id=post_id,
        created_by=user_id,
        workspace_id=workspace_id,
        status="scheduled",
    )
    variant = SimpleNamespace(id=variant_id, status="scheduled")
    job = SimpleNamespace(id=job_id, status="processing")
    session = FakeSession(
        [
            FakeResult(scalar_values=[job_id]),
            FakeResult(row=(post, variant)),
            FakeResult(row=job),
        ]
    )
    monkeypatch.setattr(worker, "SessionFactory", lambda: session)
    monkeypatch.setattr(
        worker,
        "reconcile_stale_publishing_job",
        lambda *_args, **_kwargs: "unknown",
    )

    result = asyncio.run(
        worker.recover_stale_publishing_jobs({"redis": FakeRedis()})
    )

    assert result == {"recovered": 1, "reconciled_published": 0}
    assert len(session.statements) == 3
    candidate_sql = str(
        session.statements[0].compile(dialect=postgresql.dialect())
    )
    post_lock_sql = str(
        session.statements[1].compile(dialect=postgresql.dialect())
    )
    job_lock_sql = str(
        session.statements[2].compile(dialect=postgresql.dialect())
    )
    assert "FOR UPDATE" not in candidate_sql
    assert "FOR UPDATE OF posts SKIP LOCKED" in post_lock_sql
    assert "FOR UPDATE SKIP LOCKED" in job_lock_sql
    assert session.committed
    assert len(session.added) == 1
