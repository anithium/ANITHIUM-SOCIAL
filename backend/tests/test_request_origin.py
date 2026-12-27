from starlette.requests import Request

from app.api.deps import cookie_request_origin_is_trusted


FRONTEND_URL = "http://localhost:3001"


def make_request(method: str, origin: str | None = None) -> Request:
    headers = []
    if origin is not None:
        headers.append((b"origin", origin.encode("latin-1")))
    return Request({
        "type": "http",
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": "/api/v1/workspaces/example/analytics/export.csv",
        "raw_path": b"/api/v1/workspaces/example/analytics/export.csv",
        "query_string": b"",
        "headers": headers,
        "server": ("localhost", 8001),
        "client": ("127.0.0.1", 12345),
    })


def test_safe_get_navigation_does_not_require_origin_header() -> None:
    assert cookie_request_origin_is_trusted(make_request("GET"), FRONTEND_URL)


def test_safe_head_and_options_do_not_require_origin_header() -> None:
    assert cookie_request_origin_is_trusted(make_request("HEAD"), FRONTEND_URL)
    assert cookie_request_origin_is_trusted(make_request("OPTIONS"), FRONTEND_URL)


def test_state_changing_request_requires_exact_frontend_origin() -> None:
    assert cookie_request_origin_is_trusted(make_request("POST", FRONTEND_URL), FRONTEND_URL)
    assert not cookie_request_origin_is_trusted(make_request("POST"), FRONTEND_URL)
    assert not cookie_request_origin_is_trusted(make_request("POST", "https://attacker.example"), FRONTEND_URL)


def test_put_patch_and_delete_require_exact_frontend_origin() -> None:
    for method in ("PUT", "PATCH", "DELETE"):
        assert not cookie_request_origin_is_trusted(make_request(method), FRONTEND_URL)
        assert cookie_request_origin_is_trusted(make_request(method, FRONTEND_URL), FRONTEND_URL)
