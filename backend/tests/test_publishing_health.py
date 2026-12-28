import asyncio
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

from app.api.routes import publishing


def test_publishing_queue_health_returns_workspace_scoped_summary(monkeypatch) -> None:
    workspace_id = uuid4()
    user = Mock()
    db = Mock()

    status_result = Mock()
    status_result.all.return_value = [
        ("scheduled", 2),
        ("unknown", 1),
        ("custom_state", 3),
    ]
    overdue_result = Mock()
    overdue_result.scalar_one.return_value = 1
    stale_result = Mock()
    stale_result.scalar_one.return_value = 2
    db.execute = AsyncMock(
        side_effect=[status_result, overdue_result, stale_result]
    )
    membership_check = AsyncMock()
    monkeypatch.setattr(publishing, "require_workspace_member", membership_check)
    monkeypatch.setattr(
        publishing.redis_client,
        "get",
        AsyncMock(return_value="2026-12-28T10:00:00+00:00"),
    )
    monkeypatch.setattr(
        publishing.redis_client,
        "hgetall",
        AsyncMock(return_value={"last_status": "succeeded"}),
    )

    result = asyncio.run(
        publishing.publishing_queue_health(workspace_id, user, db)
    )

    assert result["workspace_id"] == str(workspace_id)
    assert result["jobs_by_status"] == {
        "scheduled": 2,
        "processing": 0,
        "published": 0,
        "failed": 0,
        "unknown": 1,
        "cancelled": 0,
        "other": 3,
    }
    assert result["overdue_scheduled"] == 1
    assert result["stale_processing"] == 2
    assert result["needs_attention"] == 1
    assert result["stale_after_minutes"] == 20
    assert result["worker"] == {
        "status": "healthy",
        "last_seen_at": "2026-12-28T10:00:00+00:00",
        "jobs": {
            "publishing": {"last_status": "succeeded", "is_stale": "false"},
            "stale-job-recovery": {"last_status": "succeeded", "is_stale": "false"},
            "instagram-insights": {"last_status": "succeeded", "is_stale": "false"},
            "instagram-token-health": {"last_status": "succeeded", "is_stale": "false"},
        },
    }
    membership_check.assert_awaited_once_with(workspace_id, user, db)
    assert db.execute.await_count == 3



def test_publishing_queue_health_reports_missing_worker_heartbeat(monkeypatch) -> None:
    workspace_id = uuid4()
    user = Mock()
    db = Mock()
    status_result = Mock()
    status_result.all.return_value = []
    overdue_result = Mock()
    overdue_result.scalar_one.return_value = 0
    stale_result = Mock()
    stale_result.scalar_one.return_value = 0
    db.execute = AsyncMock(side_effect=[status_result, overdue_result, stale_result])
    monkeypatch.setattr(
        publishing, "require_workspace_member", AsyncMock()
    )
    monkeypatch.setattr(
        publishing.redis_client, "get", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        publishing.redis_client, "hgetall", AsyncMock(return_value={})
    )

    result = asyncio.run(
        publishing.publishing_queue_health(workspace_id, user, db)
    )

    assert result["worker"]["status"] == "unavailable"
    assert result["worker"]["last_seen_at"] is None
    assert all(not state for state in result["worker"]["jobs"].values())



def test_publishing_queue_health_flags_old_running_worker_job(monkeypatch) -> None:
    workspace_id = uuid4()
    user = Mock()
    db = Mock()
    status_result = Mock()
    status_result.all.return_value = []
    overdue_result = Mock()
    overdue_result.scalar_one.return_value = 0
    stale_result = Mock()
    stale_result.scalar_one.return_value = 0
    db.execute = AsyncMock(side_effect=[status_result, overdue_result, stale_result])
    monkeypatch.setattr(publishing, "require_workspace_member", AsyncMock())
    monkeypatch.setattr(publishing.redis_client, "get", AsyncMock(return_value="heartbeat"))
    async def read_job_state(key):
        if key.endswith(":instagram-insights"):
            return {
                "last_status": "running",
                "last_started_at": "2000-01-01T00:00:00+00:00",
            }
        return {"last_status": "succeeded"}

    monkeypatch.setattr(publishing.redis_client, "hgetall", AsyncMock(side_effect=read_job_state))

    result = asyncio.run(publishing.publishing_queue_health(workspace_id, user, db))

    assert result["worker"]["jobs"]["instagram-insights"]["is_stale"] == "true"
    assert result["worker"]["jobs"]["publishing"]["is_stale"] == "false"
