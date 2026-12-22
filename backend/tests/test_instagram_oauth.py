from urllib.parse import parse_qs, urlparse

from app.api.routes.instagram import _build_authorization_url
from app.core.config import settings


def test_unified_login_url_uses_config_id_without_legacy_scopes(monkeypatch) -> None:
    monkeypatch.setattr(settings, "meta_app_id", "123456789")
    monkeypatch.setattr(settings, "meta_login_config_id", "987654321")
    monkeypatch.setattr(
        settings,
        "meta_redirect_uri",
        "http://localhost:8001/api/v1/integrations/instagram/callback",
    )
    monkeypatch.setattr(settings, "meta_graph_api_version", "v27.0")

    url = _build_authorization_url("signed-state")
    parsed = urlparse(url)
    query = parse_qs(parsed.query)

    assert parsed.scheme == "https"
    assert parsed.netloc == "www.facebook.com"
    assert parsed.path == "/v27.0/dialog/oauth"
    assert query["client_id"] == ["123456789"]
    assert query["config_id"] == ["987654321"]
    assert query["redirect_uri"] == [
        "http://localhost:8001/api/v1/integrations/instagram/callback"
    ]
    assert query["response_type"] == ["code"]
    assert query["override_default_response_type"] == ["true"]
    assert query["state"] == ["signed-state"]
    assert "scope" not in query
