import pytest
from fastapi import HTTPException

from app.api.routes.instagram import _extract_granted_permissions


def test_extract_granted_permissions_returns_only_verified_scope_strings() -> None:
    assert _extract_granted_permissions({
        "data": {
            "is_valid": True,
            "scopes": [
                "instagram_basic",
                "instagram_content_publish",
                "instagram_manage_insights",
                None,
                "",
            ],
        },
    }) == [
        "instagram_basic",
        "instagram_content_publish",
        "instagram_manage_insights",
    ]


def test_extract_granted_permissions_deduplicates_and_sorts_scopes() -> None:
    assert _extract_granted_permissions({
        "data": {
            "is_valid": True,
            "scopes": ["instagram_content_publish", "instagram_basic", "instagram_basic"],
        },
    }) == ["instagram_basic", "instagram_content_publish"]


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"data": {"is_valid": False, "scopes": ["instagram_manage_insights"]}},
        {"data": {"is_valid": True}},
        {"data": {"is_valid": True, "scopes": "instagram_manage_insights"}},
    ],
)
def test_extract_granted_permissions_rejects_unverifiable_token_grants(
    payload: dict[str, object],
) -> None:
    with pytest.raises(HTTPException) as exc_info:
        _extract_granted_permissions(payload)

    assert exc_info.value.status_code == 502
