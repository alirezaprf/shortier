# How Shortier resolves a link

[README](../README.md) · [Redirect handler](../server.py) · [Database clients](../db) · [Demo data](../demo/seed.js)

A shortcode is a single path segment such as `abc`. A trusted operator creates its mapping. The application exposes a read path for visitors and writes a limited visit record for requests that pass its filter. There is no public link creation endpoint.

## Cold and warm requests

Both requests below pass the traffic filter. The first loads a destination into Redis. The second avoids a mapping read, but still attempts its own visit write.

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as FastAPI
    participant R as Redis
    participant M as MongoDB
    B->>A: GET /abc
    A->>R: GET abc
    R-->>A: Miss
    A->>M: Find shortcode abc
    M-->>A: Destination
    A->>A: Validate URL
    A->>R: SET abc with 900 s expiry
    A->>A: Classify request
    A->>M: Insert visit
    A-->>B: 307 with Location
    B->>A: GET /abc
    A->>R: GET abc
    R-->>A: Destination
    A->>A: Validate URL and classify
    A->>M: Insert visit
    A-->>B: 307 with Location
```

### Why cache only the destination?

The mapping is shared across requests. The classification depends on each client's headers. Caching the entire HTTP response could reuse a preview client's 404 for the next browser or skip the visit write. The application uses a temporary redirect because operators can update a mapping. Configure any reverse proxy to bypass response caching for this route.

### Why keep the visit write inline?

Awaiting a single insert keeps the write path easy to inspect and avoids a queue and worker. The cost is visible even on Redis hits. A slow MongoDB write delays the response. A failed write produces a warning and the redirect continues. There is no durable event retry or exactly-once counting. If this path becomes a bottleneck, measure the lookup and insert times separately before introducing a queue.

## Data and indexes

| Store | Key or index | Value and purpose |
| --- | --- | --- |
| MongoDB `urls` | Unique `{ shortcode: 1 }` | One operator-managed destination per code |
| Redis | The literal shortcode | Normalized URL string with a 900-second TTL |
| MongoDB `visits` | `{ shortcode: 1, timestamp: -1 }` | Recent visits for one code in descending time order |

The [Compose seed](../demo/seed.js) creates both indexes when MongoDB initializes a fresh volume. The application expects an existing installation to provide its own indexes. Use a dedicated Redis database because keys have no namespace.

A visit has the following shape, shown in MongoDB shell syntax. MongoDB also assigns an `_id`.

```js
{
  shortcode: "abc",
  timestamp: ISODate("2025-10-18T16:30:00Z"),
  browser: "Firefox",
  os: "Linux",
  is_mobile: false,
  is_tablet: false,
  is_pc: true
}
```

### Change a link in the demo

Write MongoDB first, then evict the cache key. The next request repopulates Redis. These commands affect only the `abc` mapping in the running Compose project.

```sh
docker compose exec mongo mongosh url_shortener --quiet --eval "db.urls.updateOne({shortcode:'abc'}, {\$set:{url:'https://example.com/'}})"
docker compose exec redis redis-cli DEL abc
```

The update example above uses a POSIX shell. In PowerShell, use the following command for the MongoDB update, then run the same Redis command.

```powershell
docker compose exec mongo mongosh url_shortener --quiet --eval "db.urls.updateOne({shortcode:'abc'}, {`$set:{url:'https://example.com/'}})"
```

## Failure cases

| Condition | Behavior | Trade-off |
| --- | --- | --- |
| Unknown code | Custom 404, no cache entry | Repeated misses each query MongoDB |
| Invalid stored target | 400, no visit | Correct the source mapping and evict a bad cache entry |
| Redis read or write fails | Continue with MongoDB | Extra database load and possible timeout delay |
| MongoDB lookup fails on a miss | 503 | The code may exist, so a 404 would be misleading |
| Visit insert fails after resolution | Log a warning and return 307 | Visit counts can understate actual traffic |
| Link edited or deleted | Cached URL can survive until expiry | Invalidate the key for prompt changes |

Only successful fills set the TTL. Reads do not extend it. Concurrent misses can load the same mapping more than once. An in-flight read of an old mapping can refill Redis after an operator evicts the key. Treat immediate revocation as a separate requirement that this cache policy cannot guarantee.

## Filtering and privacy

The [classifier](../server.py) first checks the optional in-code IP allowlist, empty by default. Allowlisted traffic bypasses filtering and can count as a visit. Other requests go through the user-agent parser, a pattern list, purpose headers and a check for missing browser headers.

- With `BLOCK_BOTS=true`, a flagged request for a known, valid link receives the same page as an unknown code.
- With `BLOCK_BOTS=false`, the request gets the redirect. Neither mode writes a visit for flagged traffic.
- Header values can be spoofed. Privacy tools and minimal HTTP clients can also trigger the filter. Counts represent accepted requests, including repeat visits, and cannot identify unique people.

The Compose command disables Uvicorn access logs. Check proxy and platform logging separately. Visit timestamps and device categories can still be sensitive. The demo has no automatic retention policy. Operators should define one before collecting live traffic. These changes apply to new writes and leave any pre-existing records untouched.

## Configuration and operation

| Environment variable | Standalone default | Purpose |
| --- | --- | --- |
| `MONGO_URI` | `mongodb://localhost:27017` | MongoDB connection |
| `MONGO_DB_NAME` | `url_shortener` | Database for mappings and visits |
| `REDIS_HOST`, `REDIS_PORT` | `localhost`, `6379` | Redis endpoint |
| `REDIS_DB`, `REDIS_PASSWORD` | `0`, unset | Dedicated cache database and optional credential |
| `BLOCK_BOTS` | `true` | Set to `false` or `0` to allow uncounted redirects |

The [Compose configuration](../compose.yaml) uses internal hostnames `mongo` and `redis`. Only the API binds to a host port, on loopback. For a standalone run, provide the services separately, install [requirements.txt](../requirements.txt) and run `uvicorn server:app --no-access-log`. Keep local credentials out of version control.

The app checks MongoDB at startup and stops if it cannot connect after five attempts. Redis gets five attempts too, then the app can start with an unavailable cache. Both clients close on shutdown. `GET /` returns the UTC clock and acts as a liveness probe. It does not check database health.

**Deployment boundary.** Only trusted operators should write mappings. The URL check adds HTTPS to a bare hostname, accepts HTTP and HTTPS and rejects malformed authority fields such as embedded credentials. It does not assess destination reputation or enforce a domain allowlist. Use ASCII or punycode hostnames. Reserve `docs`, `redoc`, `openapi.json` and `static` for framework routes. Add TLS, authenticated storage, traffic limits and a destination policy before exposing a service to untrusted users.

## Verify the stack

With a fresh demo and the default filter enabled, run these checks from the repository root.

```sh
docker compose up --build --wait
python tests/smoke.py
docker compose exec redis redis-cli TTL abc
docker compose exec mongo mongosh url_shortener --quiet --eval "db.visits.countDocuments({shortcode:'abc'})"
```

Expect two 307 responses, then three 404 responses. The probe never follows the destination. Immediately afterward, the TTL should be positive and at most 900 seconds. On an untouched demo the count is two. On a reused database the two accepted requests add to existing data. The [CI job](../.github/workflows/checks.yml) uses a fresh volume and verifies every field in both visits.
