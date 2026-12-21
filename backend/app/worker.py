from typing import Any

from arq.connections import RedisSettings

from app.core.config import settings


async def startup(_: dict[str, Any]) -> None:
    """Initialize worker resources."""
    return None


async def shutdown(_: dict[str, Any]) -> None:
    """Close worker resources."""
    return None


async def worker_health_check(_: dict[str, Any]) -> dict[str, str]:
    """Minimal registered task so the ARQ worker can start cleanly.

    Publishing jobs will be added here as the scheduling pipeline is implemented.
    """
    return {"status": "ok"}


class WorkerSettings:
    functions = [worker_health_check]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    max_jobs = 10
    job_timeout = 300
