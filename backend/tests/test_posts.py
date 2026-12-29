import asyncio

import httpx
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.schemas.posts import PostCreateRequest, PostUpdateRequest


def test_post_create_defaults_to_empty_draft_caption_and_utc() -> None:
    payload = PostCreateRequest()
    assert payload.caption == ""
    assert payload.timezone == "UTC"


def test_post_create_accepts_valid_iana_timezone() -> None:
    payload = PostCreateRequest(caption="Hello\nWorld", timezone="Asia/Kolkata")
    assert payload.caption == "Hello\nWorld"
    assert payload.timezone == "Asia/Kolkata"


def test_post_create_rejects_unknown_timezone() -> None:
    with pytest.raises(ValidationError):
        PostCreateRequest(timezone="Mars/Olympus")


def test_post_caption_is_limited_to_twenty_thousand_characters() -> None:
    with pytest.raises(ValidationError):
        PostUpdateRequest(caption="x" * 20_001)


def test_claim_post_for_publishing_returns_true_when_atomic_update_claims_row() -> None:
    from unittest.mock import AsyncMock, Mock
    from uuid import uuid4

    from app.api.routes.posts import claim_post_for_publishing

    result = Mock()
    result.scalar_one_or_none.return_value = uuid4()
    db = Mock()
    db.execute = AsyncMock(return_value=result)

    claimed = asyncio.run(claim_post_for_publishing(uuid4(), uuid4(), db))

    assert claimed is True
    db.execute.assert_awaited_once()


def test_claim_post_for_publishing_returns_false_when_another_request_won() -> None:
    from unittest.mock import AsyncMock, Mock
    from uuid import uuid4

    from app.api.routes.posts import claim_post_for_publishing

    result = Mock()
    result.scalar_one_or_none.return_value = None
    db = Mock()
    db.execute = AsyncMock(return_value=result)

    claimed = asyncio.run(claim_post_for_publishing(uuid4(), uuid4(), db))

    assert claimed is False
    db.execute.assert_awaited_once()



def test_meta_response_json_classifies_non_json_rate_limit_as_retryable() -> None:
    from app.api.routes.posts import _meta_response_json

    response = httpx.Response(429, text="rate limited")

    with pytest.raises(HTTPException) as exc:
        asyncio.run(_meta_response_json(response, "media container creation"))

    assert exc.value.status_code == 429
    assert "retried safely" in exc.value.detail



def test_meta_response_json_preserves_retry_after_for_rate_limits() -> None:
    from app.api.routes.posts import _meta_response_json

    response = httpx.Response(429, headers={"Retry-After": "120"}, text="rate limited")

    with pytest.raises(HTTPException) as exc:
        asyncio.run(_meta_response_json(response, "media container creation"))

    assert exc.value.status_code == 429
    assert exc.value.headers == {"Retry-After": "120"}

def test_cancel_scheduled_jobs_only_updates_jobs_still_scheduled() -> None:
    from datetime import datetime, timezone
    from unittest.mock import AsyncMock, Mock
    from uuid import uuid4

    from sqlalchemy.dialects import postgresql

    from app.api.routes.posts import cancel_scheduled_publishing_jobs

    variant_id = uuid4()
    result = Mock()
    result.scalars.return_value.all.return_value = [variant_id]
    db = Mock()
    db.execute = AsyncMock(return_value=result)

    cancelled = asyncio.run(
        cancel_scheduled_publishing_jobs(
            db, [variant_id], datetime.now(timezone.utc)
        )
    )

    assert cancelled == [variant_id]
    statement = db.execute.await_args.args[0]
    compiled = statement.compile(dialect=postgresql.dialect())
    assert "publishing_jobs.status" in str(compiled)
    assert "scheduled" in compiled.params.values()
    assert "cancelled" in compiled.params.values()


def test_cancel_scheduled_jobs_with_no_targets_does_not_query_database() -> None:
    from datetime import datetime, timezone
    from unittest.mock import AsyncMock, Mock

    from app.api.routes.posts import cancel_scheduled_publishing_jobs

    db = Mock()
    db.execute = AsyncMock()

    cancelled = asyncio.run(
        cancel_scheduled_publishing_jobs(db, [], datetime.now(timezone.utc))
    )

    assert cancelled == []
    db.execute.assert_not_awaited()

def test_commit_active_publishing_job_translates_integrity_conflict() -> None:
    from unittest.mock import AsyncMock, Mock

    from fastapi import HTTPException
    from sqlalchemy.exc import IntegrityError

    from app.api.routes.posts import commit_active_publishing_job

    db = Mock()
    db.commit = AsyncMock(
        side_effect=IntegrityError("INSERT", {}, Exception("unique violation"))
    )
    db.rollback = AsyncMock()

    with pytest.raises(HTTPException) as exc:
        asyncio.run(commit_active_publishing_job(db))

    assert exc.value.status_code == 409
    assert "active publishing job" in exc.value.detail
    db.rollback.assert_awaited_once()


def test_commit_active_publishing_job_commits_successfully() -> None:
    from unittest.mock import AsyncMock, Mock

    from app.api.routes.posts import commit_active_publishing_job

    db = Mock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()

    asyncio.run(commit_active_publishing_job(db))

    db.commit.assert_awaited_once()
    db.rollback.assert_not_awaited()



def test_instagram_caption_validation_accepts_provider_limit() -> None:
    from app.api.routes.posts import validate_instagram_caption

    assert validate_instagram_caption("x" * 2200) == "x" * 2200


def test_instagram_caption_validation_rejects_caption_over_provider_limit() -> None:
    from app.api.routes.posts import validate_instagram_caption

    with pytest.raises(HTTPException) as exc:
        validate_instagram_caption("x" * 2201)

    assert exc.value.status_code == 422
    assert "2,200 characters" in exc.value.detail


def test_instagram_container_error_is_a_confirmed_failure_not_unknown() -> None:
    from app.api.routes.posts import instagram_container_processing_error

    error = instagram_container_processing_error({
        "status_code": "ERROR",
        "status": "Media upload has failed with error code 2207077",
    })

    assert error.status_code == 422
    assert "2207077" in error.detail
    assert "processing failed" in error.detail


def test_expired_instagram_container_is_a_confirmed_failure() -> None:
    from app.api.routes.posts import instagram_container_processing_error

    error = instagram_container_processing_error({"status_code": "EXPIRED"})

    assert error.status_code == 422
    assert "EXPIRED" in error.detail
