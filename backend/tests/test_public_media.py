from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.api.routes.media import _public_media_serializer, create_public_media_url


def test_public_media_url_requires_https_base_url(monkeypatch) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "public_api_base_url", "")
    with pytest.raises(HTTPException) as exc:
        create_public_media_url(uuid4(), uuid4())
    assert exc.value.status_code == 503


def test_public_media_url_contains_signed_asset_scope(monkeypatch) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "public_api_base_url", "https://media.example.com/")
    workspace_id = uuid4()
    asset_id = uuid4()
    url = create_public_media_url(workspace_id, asset_id)
    assert url.startswith("https://media.example.com/api/v1/workspaces/")
    token = url.split("token=", 1)[1]
    payload = _public_media_serializer().loads(token, max_age=60)
    assert payload == {"workspace_id": str(workspace_id), "asset_id": str(asset_id)}


def test_public_media_token_is_bound_to_one_asset() -> None:
    workspace_id = uuid4()
    asset_id = uuid4()
    token = _public_media_serializer().dumps(
        {"workspace_id": str(workspace_id), "asset_id": str(asset_id)}
    )
    payload = _public_media_serializer().loads(token, max_age=60)
    assert payload["asset_id"] == str(asset_id)
    assert payload["workspace_id"] == str(workspace_id)
