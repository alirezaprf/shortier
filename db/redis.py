import redis.asyncio as redis
from dotenv import load_dotenv
import os
import asyncio
import logging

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
                socket_connect_timeout=5,
                socket_keepalive=True,
            )
            # PING to test connection
            await redis_client.ping()
            logging.info("✅ Redis connected successfully")
            return
        except Exception as e:
            logging.warning(f"❌ Redis connection attempt {attempt} failed: {e}")
            await asyncio.sleep(RETRY_DELAY)

    raise ConnectionError("❌ Failed to connect to Redis after multiple attempts.")

def get_redis():
    if not redis_client:
        raise RuntimeError("Redis not connected yet. Call connect_to_redis() first.")
    return redis_client
