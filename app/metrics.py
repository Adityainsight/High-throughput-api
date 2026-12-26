"""Demo-only telemetry and fault injection for the dashboard. Routes exist only when DEMO=true."""
import asyncio, time
from collections import Counter, defaultdict
from fastapi import APIRouter, Request
from pydantic import BaseModel
from typing import Literal
from prometheus_client import Counter as PromCounter
from prometheus_client import Gauge as PromGauge
from prometheus_client import Histogram as PromHistogram
from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
from fastapi.responses import Response

BUCKETS = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000]   # latency ms
faults: set = set()
history, pending = defaultdict(Counter), defaultdict(Counter)

PROM_REQUESTS = PromCounter("hta_http_requests_total", "HTTP requests by status", ["status"])
PROM_LATENCY = PromHistogram("hta_http_request_duration_seconds", "HTTP request latency",
                         buckets=(0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5))
PROM_ERRORS = PromCounter("hta_http_errors_total", "HTTP 5xx and 429 responses", ["status"])
PROM_CACHE = PromCounter("hta_cache_lookups_total", "Redis cache lookups", ["result"])
PROM_QUEUE = PromGauge("hta_queue_depth", "Current event queue depth")
PROM_FAULTS = PromGauge("hta_active_faults", "Number of active simulated faults")

def inc(field):
    sec = int(time.time())
    history[sec][field] += 1
    pending[sec][field] += 1
    if field in ("hit", "miss"):
        PROM_CACHE.labels(result=field).inc()

def observe(status, ms):
    PROM_REQUESTS.labels(status=str(status)).inc()
    PROM_LATENCY.observe(ms / 1000)
    if status == 429 or status >= 500:
        PROM_ERRORS.labels(status=str(status)).inc()
    inc("req")
    inc("limited" if status == 429 else "err" if status >= 500 else "ok")
    inc(f"le{next((b for b in BUCKETS if ms <= b), BUCKETS[-1])}")

async def flusher(redis):
    """Once a second: share this process's counts through Redis and pick up fault switches."""
    while True:
        await asyncio.sleep(1)
        now = int(time.time())
        for sec in [s for s in history if s < now - 90]:
            del history[sec]
        try:
            f = await redis.smembers("demo:faults")
            faults.clear(); faults.update(f)
            done = [s for s in pending if s < now]
            pipe = redis.pipeline(transaction=False)
            for sec in done:
                for k, v in pending[sec].items():
                    pipe.hincrby(f"m:{sec}", k, v)
                pipe.expire(f"m:{sec}", 120)
            await pipe.execute()
            for sec in done:
                del pending[sec]
        except Exception:
            for sec in [s for s in pending if s < now - 90]:
                del pending[sec]

def summarise(c):
    need, seen, p99 = c["req"] * 0.99, 0, 0
    for b in BUCKETS:
        seen += c[f"le{b}"]
        if c["req"] and seen >= need:
            p99 = b
            break
    lookups = c["hit"] + c["miss"]
    return {"rps": c["req"], "p99": p99, "err": c["err"], "limited": c["limited"], "stale": c["stale"],
            "hit": round(100 * c["hit"] / lookups, 1) if lookups else None}

async def probe(coro):
    try:
        return await asyncio.wait_for(coro, 0.5)
    except Exception:
        return None

router = APIRouter(prefix="/admin")

@router.get("/metrics")
async def prometheus_metrics(request: Request):
    s = request.app.state
    queue = None if s.queue.sqs else await probe(s.redis.xlen("events"))
    PROM_QUEUE.set(queue or 0)
    PROM_FAULTS.set(len(faults))
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

@router.get("/stats")
async def stats(request: Request):
    s, now = request.app.state, int(time.time())
    secs = range(now - 61, now - 1)
    source = "all instances"
    try:
        pipe = s.redis.pipeline(transaction=False)
        for sec in secs:
            pipe.hgetall(f"m:{sec}")
        raw = await asyncio.wait_for(pipe.execute(), 0.5)
        counts = [Counter({k: int(v) for k, v in h.items()}) for h in raw]
    except Exception:
        counts, source = [history.get(sec, Counter()) for sec in secs], "this instance only (Redis unreachable)"
    queue = None if s.queue.sqs else await probe(s.redis.xlen("events"))
    return {
        "series": [summarise(c) for c in counts], "source": source, "faults": sorted(faults), "queue": queue,
        "events": await probe(s.primary.fetchval("SELECT count(*) FROM events")),
        "up": {"redis": bool(await probe(s.redis.ping())) and "redis" not in faults,
               "primary": await probe(s.primary.fetchval("SELECT 1")) == 1 and "primary" not in faults,
               "replica": await probe(s.replica.fetchval("SELECT 1")) == 1 and "replica" not in faults,
               "worker": "worker" not in faults},
        "breakers": {n: "closed" if cb.opened_at is None else "open"
                     for n, cb in (("read", s.read_cb), ("write", s.write_cb), ("redis", s.redis_cb))},
    }

class Fault(BaseModel):
    name: Literal["redis", "replica", "primary", "worker"]
    on: bool

@router.post("/faults")
async def set_fault(f: Fault, request: Request):
    redis = request.app.state.redis
    await (redis.sadd if f.on else redis.srem)("demo:faults", f.name)
    (faults.add if f.on else faults.discard)(f.name)
    return {"faults": sorted(faults)}

@router.post("/flush-cache")
async def flush_cache(request: Request):
    redis, n = request.app.state.redis, 0
    async for key in redis.scan_iter("item:*", count=500):
        n += await redis.delete(key)
    return {"deleted": n}
