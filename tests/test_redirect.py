from datetime import timezone
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from pymongo.errors import AutoReconnect
from redis.exceptions import ConnectionError

import server


@pytest.fixture
def stores(monkeypatch):
    cache = AsyncMock()
    cache.get.return_value = None
    db = {"urls": AsyncMock(), "visits": AsyncMock()}
    db["urls"].find_one.return_value = {"url": "example.org/path?x=1"}
    monkeypatch.setattr(server, "get_redis", lambda: cache)
    monkeypatch.setattr(server, "get_db", lambda: db)
    monkeypatch.setattr(server, "BLOCK_BOTS", True)
    return cache, db["urls"], db["visits"]


@pytest.fixture
def client(stores):
    # No lifespan here. Compose exercises the real startup and connections.
    return TestClient(server.app, follow_redirects=False, headers={
        "user-agent": "Mozilla/5.0 (X11; Linux x86_64) Firefox/128.0",
        "accept-language": "en",
    })


def test_cold_then_warm(client, stores):
    cache, urls, visits = stores
    cold = client.get("/abc")
    assert cold.status_code == 307
    assert cold.headers["location"] == "https://example.org/path?x=1"
    urls.find_one.assert_awaited_once_with({"shortcode": "abc"})
    cache.set.assert_awaited_once_with("abc", cold.headers["location"], ex=900)
    cache.get.return_value = cold.headers["location"]
    warm = client.get("/abc")
    assert warm.status_code == 307
    assert warm.headers["location"] == cold.headers["location"]
    urls.find_one.assert_awaited_once()
    cache.set.assert_awaited_once()
    assert visits.insert_one.await_count == 2


def test_unknown_code_is_never_cached(client, stores):
    cache, urls, visits = stores
    urls.find_one.return_value = None
    response = client.get("/missing")
    assert response.status_code == 404
    assert "Page not found" in response.text
    cache.set.assert_not_awaited()
    visits.insert_one.assert_not_awaited()


@pytest.mark.parametrize("target", [
    "javascript:alert(1)", "ftp://example.org", "https://", "https://a:b@host",
    "https://[broken", "example.org:invalid", "a\\b", "a\r\nb", "", None,
])
def test_bad_mapping(client, stores, target):
    cache, urls, visits = stores
    urls.find_one.return_value = {"url": target}
    assert client.get("/abc").status_code == 400
    cache.set.assert_not_awaited()
    visits.insert_one.assert_not_awaited()


def test_cached_target_is_checked_too(client, stores):
    cache, urls, visits = stores
    cache.get.return_value = "data:text/html,invalid"
    assert client.get("/abc").status_code == 400
    urls.find_one.assert_not_awaited()
    visits.insert_one.assert_not_awaited()


@pytest.mark.parametrize("headers", [
    {"user-agent": "TelegramBot"}, {"user-agent": "curl/8.1"},
    {"purpose": "preview"}, {"x-purpose": "prerender"},
    {"sec-purpose": "prefetch;anonymous-client-ip"}, {"user-agent": ""},
])
@pytest.mark.parametrize("block", [True, False])
def test_automated_traffic_never_counts(client, stores, monkeypatch, headers, block):
    monkeypatch.setattr(server, "BLOCK_BOTS", block)
    response = client.get("/abc", headers=headers)
    assert response.status_code == (404 if block else 307)
    stores[2].insert_one.assert_not_awaited()


def test_visit_fields(client, stores):
    response = client.get("/abc?private=1", headers={
        "authorization": "Bearer example", "cookie": "session=example",
        "referer": "https://example.com/private",
    })
    assert response.status_code == 307
    visit = stores[2].insert_one.await_args.args[0]
    assert set(visit) == {
        "shortcode", "timestamp", "browser", "os", "is_mobile", "is_tablet", "is_pc"
    }
    assert visit["timestamp"].tzinfo == timezone.utc
    assert visit["shortcode"] == "abc"


def test_redis_outage(client, stores):
    cache, urls, visits = stores
    cache.get.side_effect = cache.set.side_effect = ConnectionError()
    assert client.get("/abc").status_code == 307
    urls.find_one.assert_awaited_once()
    visits.insert_one.assert_awaited_once()


def test_unavailable_mapping_is_distinct_from_unknown_code(client, stores):
    cache, urls, visits = stores
    urls.find_one.side_effect = AutoReconnect()
    assert client.get("/abc").status_code == 503
    visits.insert_one.assert_not_awaited()


def test_warm_redirect_survives_mongo_outage(client, stores):
    cache, urls, visits = stores
    cache.get.return_value = "https://example.org/"
    visits.insert_one.side_effect = AutoReconnect()
    assert client.get("/abc").status_code == 307
    urls.find_one.assert_not_awaited()
    visits.insert_one.assert_awaited_once()
