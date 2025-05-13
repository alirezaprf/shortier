from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import RedirectResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from db.mongo import connect_to_mongo, get_db
from db.redis import connect_to_redis, get_redis
from user_agents import parse
from datetime import datetime
import logging
from urllib.parse import urlparse
import os

app = FastAPI()

# Serve static HTML (like 404.html)
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.on_event("startup")
async def startup():
    await connect_to_mongo()
    await connect_to_redis()
    logging.info("🚀 Server started and DB connections ready")


@app.get("/")
async def root():
    return {"current_time_utc": datetime.utcnow().isoformat()}



def is_valid_redirect_url(url: str) -> str:
    # Ensure HTTPS if scheme missing
    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HTTPException(status_code=400, detail="Invalid redirect URL")

    return url

@app.get("/{shortcode}")
async def redirect(shortcode: str, request: Request):
    redis = get_redis()
    db = get_db()

    # Try Redis
    url = await redis.get(shortcode)

    # Fallback to MongoDB
    if not url:
        doc = await db["urls"].find_one({"shortcode": shortcode})
        if not doc:
            return custom_404()
        url = doc["url"]
        await redis.set(shortcode, url, ex=60 * 15)

    # Validate and normalize URL
    try:
        url = is_valid_redirect_url(url)
    except HTTPException as e:
        logging.warning(f"Blocked invalid redirect: {url}")
        raise e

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


# Custom 404 response with static HTML
def custom_404():
    file_path = os.path.join("static", "404.html")
    if os.path.exists(file_path):
        with open(file_path, "r") as f:
            return HTMLResponse(content=f.read(), status_code=404)
    return HTMLResponse(content="<h1>404 Not Found</h1>", status_code=404)
