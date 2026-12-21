from arq.connections import RedisSettings

from app.core.config import settings


async def startup(_: dict) -> None:
    return None


async def shutdown(_: dict) -> None:
    return None


class WorkerSettings:
    functions: list = []
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    max_jobs = 10
    job_timeout = 300
