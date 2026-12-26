# Benchmark Report

## Methodology

The benchmark uses Grafana k6 against Nginx, with a 10-second warm-up followed by a sustained rate.
The workload is 95% reads and 5% events, matching `k6/load.js`. Results are from Docker Compose on the
same workstation and should be interpreted as comparative rather than as production capacity guarantees.

## Baseline measurement

Run: 100 target RPS, 3 API replicas, Redis cache enabled, PgBouncer enabled, 25-second scenario.

| Metric | Measured |
|---|---:|
| HTTP requests | 2,049 |
| Average latency | 2.48 ms |
| Median latency | 1.87 ms |
| p95 latency | 5.46 ms |
| p99 latency | 9.78 ms |
| Maximum latency | 26.94 ms |
| Error rate | 0.00% |
| Dropped iterations | 0 |
| Iteration throughput | 81.96/s |

The k6 threshold for p99 latency, 99% checks, and dropped iterations all passed.

## Comparison matrix

| Cache | API replicas | Database proxy | Status |
|---|---:|---|---|
| On | 3 | PgBouncer | Measured baseline |
| Off | 3 | PgBouncer | Run with `CACHE_ENABLED=false` |
| On | 1 | PgBouncer | Run with `docker compose up -d --scale api=1` |
| Off | 1 | PgBouncer | Run matrix variant |
| On | 3 | Direct PostgreSQL | Run matrix variant |
| Off | 3 | Direct PostgreSQL | Run matrix variant |

## Commands

```powershell
docker compose up -d --build
docker compose run --rm -e RPS=100 -e DURATION=15s k6
docker compose up -d --scale api=1
```

Set `CACHE_ENABLED=false` in the API environment for cache-off runs. Use direct PostgreSQL DSNs only for
the direct-vs-proxy comparison, with a clean warm-up and identical 15-second sustained duration.
