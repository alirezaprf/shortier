import motor.motor_asyncio
from dotenv import load_dotenv
import os
import asyncio
import logging
from pymongo.errors import PyMongoError

load_dotenv()  # Load from .env

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB_NAME = os.getenv("MONGO_DB_NAME", "url_shortener")

# Global MongoDB client (shared across imports)
mongo_client = None
mongo_db = None

MAX_RETRIES = 5
RETRY_DELAY = 2  # seconds


async def connect_to_mongo():
    global mongo_client, mongo_db

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            mongo_client = motor.motor_asyncio.AsyncIOMotorClient(
                MONGO_URI,
                serverSelectionTimeoutMS=5000,  # timeout for server selection
                timeoutMS=5000,
                maxPoolSize=100,                # connections in pool
                uuidRepresentation='standard'   # recommended setting
            )
            # Force connection check
            await mongo_client.server_info()
            mongo_db = mongo_client[MONGO_DB_NAME]
            logging.info("✅ MongoDB connected successfully")
            return
        except PyMongoError:
            close_mongo()
            logging.warning("MongoDB connection attempt %d failed", attempt)
            if attempt < MAX_RETRIES:
                await asyncio.sleep(RETRY_DELAY)

    raise ConnectionError("MongoDB unavailable after retries")


def close_mongo():
    global mongo_client, mongo_db
    if mongo_client is not None:
        mongo_client.close()
    mongo_client = mongo_db = None


def get_db():
    if mongo_db is None:
        raise RuntimeError("MongoDB not connected yet. Call connect_to_mongo() first.")
    return mongo_db
