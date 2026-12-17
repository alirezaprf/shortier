# Shortier

A self-hosted **FastAPI redirect service** that keeps link previews and browser prefetches out of visit counts.

<p>
  <img src="docs/icons/python.svg" width="19" height="19" alt=""> Python &nbsp;&nbsp;
  <img src="docs/icons/fastapi.svg" width="19" height="19" alt=""> FastAPI &nbsp;&nbsp;
  <img src="docs/icons/redis.svg" width="19" height="19" alt=""> Redis &nbsp;&nbsp;
  <img src="docs/icons/mongodb.svg" width="19" height="19" alt=""> MongoDB &nbsp;&nbsp;
  <img src="docs/icons/docker.svg" width="19" height="19" alt=""> Docker &nbsp;&nbsp;
  <img src="docs/icons/pytest.svg" width="19" height="19" alt=""> pytest
</p>

[Design notes](docs/design.md) · [Request handler](server.py) · [Tests](tests/test_redirect.py) · [CI results](https://github.com/alirezaprf/shortier-redirect/actions/workflows/checks.yml)

Share a short link in a chat and the preview client may open it before anyone clicks. Shortier makes two decisions for each known code. **Where does it go? Should this request count as a visit?**

MongoDB owns the mappings. Redis caches each resolved destination for 15 minutes. A cache hit skips the mapping lookup, while the request still passes through the traffic filter. Operators manage links directly in MongoDB.

## Request path

```mermaid
flowchart LR
    A["GET /abc"] --> B["FastAPI"]
    B -->|Check first| R[("Redis")]
    B -->|Cache miss| M[("MongoDB urls")]
    B -->|Valid URL| F["Traffic filter"]
    F -->|Accepted| V["Visit + 307"]
    F -->|Flagged| G["404 or 307"]
    classDef store fill:#e6f5f2,stroke:#278579,color:#11473e
    classDef result fill:#e9f1fb,stroke:#5986b8,color:#1a3e68
    class R,M store
    class V,G result
```

On a miss, the service caches only a validated destination. If Redis fails, it reads MongoDB directly. A visit write can add latency, but a database error during that write still allows the redirect. See the [request sequence](docs/design.md#cold-and-warm-requests) and [failure cases](docs/design.md#failure-cases) for details.

## Try it locally

With Docker Compose installed, run the following from the repository root.

```sh
docker compose up --build --wait
```

Open [localhost:8000/abc](http://127.0.0.1:8000/abc) in a browser. The [seed script](demo/seed.js) creates this mapping on the first start. To see the responses without following the redirects, send the same request twice with one header changed.

```sh
curl -i -A "Mozilla/5.0" -H "Accept-Language: en" http://127.0.0.1:8000/abc
curl -i -A "Mozilla/5.0" -H "Accept-Language: en" -H "Purpose: prefetch" http://127.0.0.1:8000/abc
```

| Request | Default response | Visit write |
| --- | --- | --- |
| Browser-like request | `307` to `https://example.org/` | Attempted once |
| Same headers plus `Purpose: prefetch` | `404` with the custom page | Skipped |
| Plain curl or a recognized preview client | `404` with the custom page | Skipped |
| Unknown shortcode | `404` with the custom page | Skipped |

Use `curl.exe` in Windows PowerShell. Set `BLOCK_BOTS=false` in the shell before starting Compose to redirect recognized clients without counting them. Classification uses heuristics and can misclassify legitimate traffic.

## Inspect the result

```sh
docker compose exec redis redis-cli TTL abc
docker compose exec mongo mongosh url_shortener --quiet --eval "db.visits.find({shortcode:'abc'}, {_id:0}).sort({timestamp:-1}).limit(3).toArray()"
```

The first command reports the remaining cache lifetime in seconds. The second shows recent visits with a UTC timestamp, browser and OS families, and device flags. The service omits IP addresses, raw headers, cookies, referrers and query strings from visit documents.

[Interactive API docs](http://127.0.0.1:8000/docs) are available while the stack is running. Stop it with `docker compose down`. The MongoDB volume persists across restarts.

## Verification

Run the unit suite in a Python 3.11 virtual environment. It uses test doubles for both stores.

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

The [integration job](.github/workflows/checks.yml) starts a fresh Compose stack and sends five requests. It checks the destination, Redis expiry, the two expected visit documents and their exact fields. [Run the same probes locally](docs/design.md#verify-the-stack).

## History

The [first version](https://github.com/alirezaprf/shortier-redirect/commit/14949917e3ff682af1e3042b978552f088e944ab) dates to **May 12, 2025**. The [October 18, 2025 update](https://github.com/alirezaprf/shortier-redirect/commit/d1531a2773f462b8316744334f24d00deeb035b2) added bot and prefetch detection. This edition preserves all six original commits. The December 2026 changes add the runnable demo, tests, privacy changes and failure handling.

[MIT license](LICENSE) · [Icon credits](docs/icons/README.md)
