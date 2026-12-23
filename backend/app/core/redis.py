
from redis.asyncio import Redis, from_url

from app.core.config import settings


redis_client: Redis | None = None


async def initialize_redis() -> Redis:
    """Create and verify the shared Redis connection."""

    global redis_client

    if redis_client is None:
        redis_client = from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
            max_connections=settings.redis_max_connections,
            socket_timeout=settings.redis_socket_timeout,
            health_check_interval=30,
        )

    await redis_client.ping()
    return redis_client


async def get_redis() -> Redis:
    """Return the initialized Redis client."""

    if redis_client is None:
        return await initialize_redis()

    return redis_client


async def close_redis() -> None:
    """Close the shared Redis connection pool."""

    global redis_client

    if redis_client is not None:
        await redis_client.aclose()
        redis_client = None
