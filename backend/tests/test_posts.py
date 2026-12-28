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
