import pytest
import redis.asyncio as redis

from app.core.config import settings


def _client():
    return redis.Redis.from_url(settings.BROKER_URL, decode_responses=True)


@pytest.mark.asyncio
async def test_redis_connection():
    redis_client = _client()
    try:
        response = await redis_client.ping()
        assert response is True
    finally:
        await redis_client.aclose()


@pytest.mark.asyncio
async def test_redis_set_get():
    redis_client = _client()
    try:
        await redis_client.set("test_key", "hello_revit")
        value = await redis_client.get("test_key")
        assert value == "hello_revit"
    finally:
        await redis_client.aclose()
