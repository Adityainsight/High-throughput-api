import asyncio, json, random, time, uuid
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request, Depends
from fastapi.responses import FileResponse
from fastapi.responses import Response
from pydantic import BaseModel, Field
from . import config as c, metrics
from .core import CircuitBreaker, CircuitOpen, TOKEN_BUCKET
from .clients import make_redis, make_pool, Queue

STALE_TTL = 3600
inflight: dict[int, asyncio.Task] = {}

@asynccontextmanager
async def lifespan(app):
    s = app.state
    s.redis = make_redis()
    s.primary, s.replica = await make_pool(c.PRIMARY_DSN), await make_pool(c.REPLICA_DSN)
    s.queue = Queue(s.redis)
    s.read_cb, s.write_cb, s.redis_cb = CircuitBreaker(), CircuitBreaker(), CircuitBreaker()
    flush = asyncio.create_task(metrics.flusher(s.redis)) if c.DEMO else None
    yield
    if flush:
        flush.cancel()
    await s.redis.aclose(); await s.primary.close(); await s.replica.close()

app = FastAPI(lifespan=lifespan)

def faulty(name, fn):
    """Wrap a dependency call so the dashboard can simulate its failure."""
    async def run():
        if name in metrics.faults:
            raise ConnectionError(f"simulated {name} outage")
        return await fn()
    return run

if c.DEMO:
    app.include_router(metrics.router)

    @app.middleware("http")
    async def measure(request: Request, call_next):
        if not request.url.path.startswith(("/items", "/events")):
            return await call_next(request)
        start, status = time.perf_counter(), 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            metrics.observe(status, (time.perf_counter() - start) * 1000)

    @app.get("/dashboard")
    async def dashboard():
        return FileResponse(Path(__file__).with_name("dashboard.html"))

    @app.get("/assets/{filename}")
    async def dashboard_asset(filename: str):
        path = Path(__file__).parent / "assets" / filename
        if filename not in {"dashboard-background.png", "project-icon.png"} or not path.is_file():
            raise HTTPException(404, "asset not found")
        return FileResponse(path)

async def cache(request, *args):
    """Redis is optional: on error or open circuit, behave like a miss."""
    s = request.app.state
    try:
        return await s.redis_cb.call(faulty("redis", lambda: s.redis.execute_command(*args)), 0.3)
    except Exception:
        return None

async def rate_limit(request: Request):
    api_key = request.headers.get("x-api-key")
    if c.REQUIRE_API_KEYS:
        if not api_key:
            raise HTTPException(401, "X-API-Key required")
        if api_key not in c.API_KEYS:
            raise HTTPException(403, "invalid API key")
    elif api_key and c.API_KEYS and api_key not in c.API_KEYS:
        raise HTTPException(403, "invalid API key")
    # The load balancer appends the real peer address as the LAST X-Forwarded-For entry.
    ip = request.headers.get("x-forwarded-for", request.client.host).split(",")[-1].strip()
    who = api_key or ((c.TRUST_CLIENT_ID and request.headers.get("x-client-id")) or ip)
    if await cache(request, "EVAL", TOKEN_BUCKET, 1, f"rl:{who}", c.RATE, c.BURST) == 0:  # fails open
        raise HTTPException(429, "rate limit exceeded", {"Retry-After": "1"})

async def load_item(request, item_id):
    s = request.app.state
    try:
        row = await s.read_cb.call(faulty("replica", lambda: s.replica.fetchrow(
            "SELECT id, name, price FROM items WHERE id=$1", item_id)), 0.8)
    except Exception:
        stale = await cache(request, "GET", f"stale:{item_id}")
        if stale:
            metrics.inc("stale")
            return {**json.loads(stale), "stale": True}
        raise HTTPException(503, "database unavailable", {"Retry-After": "5"})
    value = json.dumps(dict(row)) if row else "null"
    ttl = c.CACHE_TTL + random.randint(0, c.CACHE_TTL // 5) if row else 5
    # NX: a lagging replica read must never overwrite a fresher value set by a writer.
    if c.CACHE_ENABLED:
        await cache(request, "SET", f"item:{item_id}", value, "EX", ttl, "NX")
        if row:
            await cache(request, "SET", f"stale:{item_id}", value, "EX", STALE_TTL, "NX")
    return dict(row) if row else None

@app.get("/items/{item_id}", dependencies=[Depends(rate_limit)])
async def get_item(item_id: int, request: Request):
    hit = await cache(request, "GET", f"item:{item_id}") if c.CACHE_ENABLED else None
    metrics.inc("miss" if hit is None else "hit")
    if hit is not None:
        item = json.loads(hit)
    else:  # single flight: concurrent misses in one process share one DB read
        task = inflight.get(item_id)
        if task is None:
            task = inflight[item_id] = asyncio.create_task(load_item(request, item_id))
            task.add_done_callback(lambda _: inflight.pop(item_id, None))
        item = await asyncio.shield(task)
    if item is None:
        raise HTTPException(404, "not found")
    return item

class ItemIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    price: int = Field(ge=0, le=1_000_000_000)

@app.put("/items/{item_id}", dependencies=[Depends(rate_limit)])
async def put_item(item_id: int, body: ItemIn, request: Request):
    s = request.app.state
    try:
        row = await s.write_cb.call(faulty("primary", lambda: s.primary.fetchrow(
            "UPDATE items SET name=$2, price=$3 WHERE id=$1 RETURNING id, name, price",
            item_id, body.name, body.price)), 0.8)
    except Exception:
        raise HTTPException(503, "database unavailable", {"Retry-After": "5"})
    if not row:
        raise HTTPException(404, "not found")
    value = json.dumps(dict(row))
    if c.CACHE_ENABLED:
        await cache(request, "SET", f"item:{item_id}", value, "EX", c.CACHE_TTL)
        await cache(request, "SET", f"stale:{item_id}", value, "EX", STALE_TTL)
    return dict(row)

class Event(BaseModel):
    item_id: int
    kind: str = Field(max_length=32)
    event_id: uuid.UUID = Field(default_factory=uuid.uuid4)   # idempotency key

@app.post("/events", status_code=202, dependencies=[Depends(rate_limit)])
async def post_event(event: Event, request: Request):
    try:
        await asyncio.wait_for(request.app.state.queue.send(event.model_dump_json()), 1.0)
    except Exception:
        raise HTTPException(503, "queue unavailable", {"Retry-After": "2"})
    return {"event_id": event.event_id}

@app.get("/healthz")   # liveness only: a dependency outage must not make the ASG replace every node
async def healthz():
    return {"ok": True}
