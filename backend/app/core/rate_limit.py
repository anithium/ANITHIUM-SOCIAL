from fastapi import HTTPException, Request, status
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import settings

redis_client = Redis.from_url(settings.redis_url, decode_responses=True)

_RATE_LIMIT_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then
  redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return {count, redis.call('TTL', KEYS[1])}
"""


async def enforce_rate_limit(
    request: Request,
    *,
    scope: str,
    limit: int,
    window_seconds: int,
) -> None:
    client_host = request.client.host if request.client else "unknown"
    if client_host in settings.trusted_proxy_ip_list:
        forwarded_for = request.headers.get("x-forwarded-for", "")
        if forwarded_for:
            client_host = forwarded_for.split(",", maxsplit=1)[0].strip() or client_host
    key = f"anithium:rate-limit:{scope}:{client_host}"
    try:
        result = await redis_client.eval(_RATE_LIMIT_SCRIPT, 1, key, window_seconds)
    except RedisError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service is temporarily unavailable",
            headers={"Retry-After": "30"},
        ) from exc

    count, ttl = int(result[0]), max(int(result[1]), 1)
    if count > limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many attempts. Please try again later.",
            headers={"Retry-After": str(ttl)},
        )


async def limit_login_attempts(request: Request) -> None:
    await enforce_rate_limit(request, scope="login", limit=10, window_seconds=900)


async def limit_registration_attempts(request: Request) -> None:
    await enforce_rate_limit(request, scope="register", limit=5, window_seconds=3600)
