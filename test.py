import asyncio
from db.mongo import connect_to_mongo, get_db
from db.redis import connect_to_redis, get_redis

async def test():
    print("🔄 Connecting to MongoDB...")
    await connect_to_mongo()
    db = get_db()
    result = await db["urls"].find_one({"shortcode": "abc"})
    print("✅ Mongo result:", result)

    print("🔄 Connecting to Redis...")
    await connect_to_redis()
    redis = get_redis()
    url = await redis.get("abc")
    print("✅ Redis result:", url)

if __name__ == "__main__":
    asyncio.run(test())
