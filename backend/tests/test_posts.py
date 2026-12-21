import pytest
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
