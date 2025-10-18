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

import re
from typing import Iterable

# --- Bot detection config ---------------------------------
# Flip this to False if you prefer to *allow* bots but skip logging.
BLOCK_BOTS = True

# Optional: your own IP allowlist for health checks or synthetic tests
IP_ALLOWLIST: set[str] = set()  # e.g., {"127.0.0.1"}

# Common bot/user-agent fingerprints (broad but practical).
# Keep specific names first, then generic patterns like "bot|crawl|spider".
BOT_UA_PATTERNS: Iterable[str] = (
    r"facebookexternalhit",
    r"WhatsApp",
    r"TelegramBot",
    r"Slackbot",
    r"Discordbot",
    r"Twitter(bot|Card)",
    r"LinkedIn(Bot|Preview)",
    r"Pinterest(bot|/)",
    r"Quora Link Preview",
    r"vkShare",
    r"SkypeUriPreview",
    r"Applebot",
    r"bingbot|BingPreview",
    r"Googlebot",
    r"Yandex(Bot|Images)",
    r"AhrefsBot|SemrushBot|MJ12bot|DotBot|PetalBot|Baiduspider|Sogou|Qwantify",
    r"UptimeRobot|Pingdom|StatusCake",
    r"HeadlessChrome|PhantomJS|Puppeteer|Playwright",
    r"curl|wget|python-requests|httpx|aiohttp|Scrapy|Go-http-client|libwww-perl|okhttp|Apache-HttpClient|Java/\d",
    r"\b(bot|crawl(er)?|spider|scanner|archiver)\b",
)
BOT_UA_REGEX = re.compile("|".join(BOT_UA_PATTERNS), re.IGNORECASE)

# Some header-level heuristics that frequently indicate non-human fetches


def _looks_like_prefetch(headers: dict) -> bool:
    purpose = headers.get("purpose") or headers.get("x-purpose") or ""
    if purpose.lower() in {"prefetch", "prerender", "preview"}:
        return True
    sec_purpose = headers.get("sec-purpose", "")
    if "prefetch" in sec_purpose.lower():
        return True
    return False


def _suspicious_client(headers: dict) -> bool:
    # Very bare clients often omit Accept-Language and sec-ch-ua headers.
    has_al = "accept-language" in headers
    has_ch = "sec-ch-ua" in headers
    ua = headers.get("user-agent", "")
    # HEAD or OPTIONS from link expanders are common; keep it simple here.
    return (not has_al and not has_ch) or ua.strip() == ""


def is_probable_bot(request: Request, ua) -> bool:
    # IP allowlist first
    client_ip = request.client.host if request.client else None
    if client_ip in IP_ALLOWLIST:
        return False

    # If the library already thinks it’s a bot, trust that signal.
    if getattr(ua, "is_bot", False):
        return True

    ua_str = request.headers.get("user-agent", "")
    if BOT_UA_REGEX.search(ua_str):
        return True

    # Header heuristics
    if _looks_like_prefetch(request.headers):
        return True

    # Eager but useful: treat extremely bare clients as bots
    if _suspicious_client(request.headers):
        return True

    return False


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

    # Validate and normalize URL early
    try:
        url = is_valid_redirect_url(url)
    except HTTPException as e:
        logging.warning(f"Blocked invalid redirect: {url}")
        raise e

    # Parse user-agent
    ua = parse(request.headers.get("user-agent", ""))

    # Bot gate
    if is_probable_bot(request, ua):
        msg = f"Bot blocked: UA={request.headers.get('user-agent','')[:120]}"
        logging.info(msg)
        if BLOCK_BOTS:
            # Hide the existence of the shortcode to crawlers
            return custom_404()
        else:
            # Allow the redirect but *don’t* log it as a visit
            return RedirectResponse(url=url)

    # Log visit (humans only)
    visit_log = {
        "shortcode": shortcode,
        "timestamp": datetime.utcnow(),
        "ip": request.client.host if request.client else None,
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
