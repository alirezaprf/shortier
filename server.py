from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import RedirectResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from db.mongo import connect_to_mongo, get_db, close_mongo
from db.redis import connect_to_redis, get_redis, close_redis
from user_agents import parse
from datetime import datetime, timezone
import logging
from urllib.parse import urlsplit
from pymongo.errors import PyMongoError
from redis.exceptions import RedisError
import os
import re
from typing import Iterable
from pathlib import Path

# --- Bot detection config ---------------------------------
# Flip this to False if you prefer to *allow* bots but skip logging.
BLOCK_BOTS = os.getenv("BLOCK_BOTS", "true").lower() not in {"false", "0"}
CACHE_TTL = 15 * 60
STATIC = Path(__file__).parent / "static"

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


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        await connect_to_mongo()
        await connect_to_redis()
        yield
    finally:
        close_mongo()
        await close_redis()


app = FastAPI(title="Shortier", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
async def root():
    return {"current_time_utc": datetime.now(timezone.utc).isoformat()}


def is_valid_redirect_url(url: str) -> str:
    invalid = HTTPException(status_code=400, detail="Invalid redirect URL")
    if not isinstance(url, str) or not url or "\\" in url or any(
        c.isspace() or not c.isprintable() for c in url
    ):
        raise invalid
    if not url.lower().startswith(("http://", "https://")):
        url = "https://" + url
    try:
        parsed = urlsplit(url)
        # Reading port also checks its syntax and range.
        if not parsed.hostname or parsed.username is not None or parsed.port == 0:
            raise invalid
        if parsed.netloc.endswith(":") or not parsed.netloc.isascii():
            raise invalid
    except ValueError:
        raise invalid from None
    return url


async def resolve(shortcode: str):
    redis = get_redis()
    try:
        cached = await redis.get(shortcode)
    except RedisError:
        logging.warning("Cache read failed, checking MongoDB")
    else:
        if cached is not None:
            return is_valid_redirect_url(cached)

    try:
        doc = await get_db()["urls"].find_one({"shortcode": shortcode})
    except PyMongoError:
        raise HTTPException(status_code=503, detail="Link lookup unavailable") from None
    if not doc:
        return None

    url = is_valid_redirect_url(doc.get("url"))
    try:
        await redis.set(shortcode, url, ex=CACHE_TTL)
    except RedisError:
        logging.warning("Cache fill failed")
    return url


@app.get("/{shortcode}", response_class=RedirectResponse, status_code=307,
         responses={400: {"description": "Invalid destination"},
                    404: {"description": "Unknown code or filtered request"},
                    503: {"description": "Mapping unavailable"}})
async def redirect(shortcode: str, request: Request):
    url = await resolve(shortcode)
    if url is None:
        return custom_404()

    ua = parse(request.headers.get("user-agent", ""))
    if is_probable_bot(request, ua):
        if BLOCK_BOTS:
            return custom_404()
        return RedirectResponse(url=url)

    # Keep useful device categories without collecting raw request data.
    visit_log = {
        "shortcode": shortcode,
        "timestamp": datetime.now(timezone.utc),
        "browser": ua.browser.family,
        "os": ua.os.family,
        "is_mobile": ua.is_mobile,
        "is_tablet": ua.is_tablet,
        "is_pc": ua.is_pc,
    }
    try:
        await get_db()["visits"].insert_one(visit_log)
    except PyMongoError:
        logging.warning("Visit write failed, continuing redirect")
    return RedirectResponse(url=url)


def custom_404():
    file_path = STATIC / "404.html"
    if file_path.exists():
        return HTMLResponse(content=file_path.read_text(encoding="utf-8"), status_code=404)
    return HTMLResponse(content="<h1>404 Not Found</h1>", status_code=404)
