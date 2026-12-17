import redis.asyncio as redis
from dotenv import load_dotenv
import os
import asyncio
import logging
from redis.exceptions import RedisError

load_dotenv()

REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", 6379))
REDIS_DB = int(os.getenv("REDIS_DB", 0))
REDIS_PASSWORD = os.getenv("REDIS_PASSWORD", None)

MAX_RETRIES = 5
RETRY_DELAY = 2  # seconds

redis_client = None


async def connect_to_redis():
    global redis_client
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            redis_client = redis.Redis(
                host=REDIS_HOST,
                port=REDIS_PORT,
                db=REDIS_DB,
                password=REDIS_PASSWORD,
                decode_responses=True,
                socket_connect_timeout=2,
                socket_timeout=2,
                socket_keepalive=True,
            )
            # PING to test connection
            await redis_client.ping()
            logging.info("✅ Redis connected successfully")
            return
        except RedisError:
            logging.warning("Redis connection attempt %d failed", attempt)
            if attempt < MAX_RETRIES:
                await close_redis()
                await asyncio.sleep(RETRY_DELAY)

    # Keep the client so later requests can reconnect.
    logging.warning("Starting with MongoDB while Redis is unavailable")


async def close_redis():
    global redis_client
    if redis_client is not None:
        await redis_client.aclose()
    redis_client = None


def get_redis():
    if not redis_client:
        raise RuntimeError("Redis not connected yet. Call connect_to_redis() first.")
    return redis_client
