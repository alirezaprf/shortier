from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import RedirectResponse
from db.mongo import connect_to_mongo, get_db
from db.redis import connect_to_redis, get_redis
from user_agents import parse
from datetime import datetime
import logging

app = FastAPI()


@app.on_event("startup")
async def startup():
    await connect_to_mongo()
    await connect_to_redis()
    logging.info("🚀 Server started and DB connections ready")


@app.get("/{shortcode}")
async def redirect(shortcode: str, request: Request):
    redis = get_redis()
    db = get_db()

    # Try Redis first
    url = await redis.get(shortcode)

    # Fallback to MongoDB
    if not url:
        doc = await db["urls"].find_one({"shortcode": shortcode})
        if not doc:
            raise HTTPException(status_code=404, detail="Shortcode not found")
        url = doc["url"]
        await redis.set(shortcode, url, ex=60*15)

    # Parse user-agent
    ua = parse(request.headers.get("user-agent", ""))

    # Log visit
    visit_log = {
        "shortcode": shortcode,
        "timestamp": datetime.utcnow(),
        "ip": request.client.host,
        "headers": dict(request.headers),
        "method": request.method,
        "path": request.url.path,
        "browser": ua.browser.family,
        "browser_version": ua.browser.version_string,
        "os": ua.os.family,
        "os_version": ua.os.version_string,
        "device": ua.device.family,
        "is_mobile": ua.is_mobile,
        "is_tablet": ua.is_tablet,
        "is_pc": ua.is_pc,
        "is_bot": ua.is_bot,
    }
    await db["visits"].insert_one(visit_log)

    return RedirectResponse(url=url)
