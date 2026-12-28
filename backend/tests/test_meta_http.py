import asyncio

import httpx
import pytest

from app.services.meta_http import meta_get_with_retry


def test_meta_get_retries_rate_limit_then_succeeds(monkeypatch) -> None:
    attempts = 0
    delays: list[float] = []

    async def no_sleep(delay: float) -> None:
        delays.append(delay)

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "2"}, json={"error": "rate limited"})
        return httpx.Response(200, json={"data": []})

    monkeypatch.setattr("app.services.meta_http.asyncio.sleep", no_sleep)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await meta_get_with_retry(client, "https://graph.facebook.com/test", params={})

    response = asyncio.run(run())

    assert response.status_code == 200
    assert attempts == 2
    assert delays == [2.0]


def test_meta_get_does_not_retry_non_transient_client_errors(monkeypatch) -> None:
    attempts = 0

    async def no_sleep(delay: float) -> None:
        raise AssertionError("sleep should not be called for non-transient errors")

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(403, json={"error": "permission denied"})

    monkeypatch.setattr("app.services.meta_http.asyncio.sleep", no_sleep)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await meta_get_with_retry(client, "https://graph.facebook.com/test", params={})

    response = asyncio.run(run())

    assert response.status_code == 403
    assert attempts == 1


def test_meta_get_retries_transient_server_error(monkeypatch) -> None:
    attempts = 0
    delays: list[float] = []

    async def no_sleep(delay: float) -> None:
        delays.append(delay)

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            return httpx.Response(503, json={"error": "temporarily unavailable"})
        return httpx.Response(200, json={"data": []})

    monkeypatch.setattr("app.services.meta_http.asyncio.sleep", no_sleep)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await meta_get_with_retry(client, "https://graph.facebook.com/test", params={})

    response = asyncio.run(run())

    assert response.status_code == 200
    assert attempts == 3
    assert delays == [0.5, 1.0]


def test_meta_get_rejects_invalid_attempt_limits() -> None:
    async def run():
        async with httpx.AsyncClient() as client:
            await meta_get_with_retry(
                client,
                "https://graph.facebook.com/test",
                params={},
                max_attempts=0,
            )

    with pytest.raises(ValueError, match="between 1 and 5"):
        asyncio.run(run())
