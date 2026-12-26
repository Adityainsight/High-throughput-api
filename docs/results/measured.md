# Measured results (sandbox, 26 Dec 2026)
Setup: ONE shared vCPU, ~3 GB RAM, running k6, Nginx, 1 Uvicorn worker, worker process, Redis,
PostgreSQL primary + replica all together. No Docker, no PgBouncer. Mix: 95% reads / 5% writes.
One run per level, 10 s ramp + 20 s hold. "Average" includes the ramp, so it is below the target.

| Target RPS | Average RPS | p50 ms | p95 ms | p99 ms | Failed checks | Dropped |
|---|---|---|---|---|---|---|
| 200  | 170 | 0.8 | 1.7 | 2.6 | 0 | 0 |
| 500  | 425 | 0.8 | 2.1 | 7.0 | 0 | 0 |
| 800  | 680 | 1.5 | 16.7 | 35.9 | 0 | 0 |
| 1200 | 904 | 114.6 | 2001 | 2079 | 4707 | 1919 |

The knee is between 800 and 1200 target RPS. These are not per-node figures for any AWS instance type.

## Failure drills
- Replica stopped: a cache miss returned the stale copy with "stale": true (HTTP 200).
- Redis stopped: reads still served from PostgreSQL; POST /events returned 503 (local queue is Redis;
  with SQS the queue does not depend on Redis).
