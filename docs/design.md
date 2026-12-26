# Design

## Request flow
Route 53 -> ALB -> stateless API (Auto Scaling Group) -> Redis (rate limit, cache-aside)
-> PostgreSQL replica on a miss. Updates go to the primary and refresh the cache. Events go to SQS
(Redis Stream locally) -> worker -> batched insert into the primary. Nginx replaces the ALB locally.

## Key decisions
- Cache: TTL with jitter, short negative caching, per-process single flight. Miss fills use SET NX so a
  lagging replica cannot overwrite a writer's fresh value. A failed cache update after a write can still
  leave old data until the TTL expires.
- Async writes: 202 means queued, not stored. Delivery is at least once; event_id makes inserts idempotent.
  Failed SQS messages move to a dead-letter queue after 5 receives.
- Rate limit: token bucket in one atomic Lua script, per client IP. Fails open if Redis is down.
- Resilience: timeouts on every dependency, circuit breakers (DB read, DB write, Redis), stale reads,
  503 with Retry-After. Liveness ignores dependencies to avoid replacement storms.

## Fleet estimate
nodes = ceil(target / (per_node * utilisation)); then multiply by AZs/(AZs-1) to survive one AZ.
`python tools/capacity.py --per-node N` (N must be measured on the target instance type).
Purely as arithmetic, N = 2400 gives 695 nodes, 1,043 with AZ headroom, 47,500 cache misses/s,
50,000 queued writes/s and about 1.95M Redis ops/s.

## What 1M RPS would still need
- Redis: many shards (Terraform has 2), and hot-key handling.
- Database: 50k rows/s on one primary and 47.5k reads/s need load testing, more replicas, partitioning
  or sharding, and a longer-lived store design for events. Only one replica is defined here.
- SQS: one SendMessage per request is costly; batch on the producer. Workers receive at most 10 per call,
  so far more consumers are needed.
- ALB: capacity reservation, possibly several ALBs behind Route 53 weighted records.

## Bottlenecks to check
- PgBouncer transaction pooling (asyncpg statement cache disabled); total server connections across all
  nodes must stay below PostgreSQL max_connections. At fleet scale use a central pooler tier or RDS Proxy.
- File descriptors (nofile 65535), TCP backlog (uvicorn and Nginx 4096, somaxconn), keep-alive to
  upstreams, ephemeral ports, and load-generator limits.
