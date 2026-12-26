# High-throughput API (design target: 1M RPS)
FastAPI, Nginx, Redis, PostgreSQL (primary + replica), PgBouncer, Docker, k6, Terraform for AWS.
The 1M RPS figure is a design target. It has not been load tested.

## Run (Docker Compose v2)
    docker compose up -d --build
    sh tests/integration.sh http://localhost:8080
    docker compose run --rm k6                     # steady 1000 RPS
    docker compose run --rm -e SCENARIO=spike k6   # or ramp

## Live dashboard
Open http://localhost:8080/dashboard. Use the traffic slider, the failure switches and the request buttons.
DEMO=true enables it. It has no authentication, so never enable it on a public deployment.

## Authentication
Set `REQUIRE_API_KEYS=true` and a comma-separated `API_KEYS` list to protect item and event endpoints.
Send the key in `X-API-Key`. When keys are configured, rate-limit buckets are keyed per API key instead
of by IP; `TRUST_CLIENT_ID=true` remains available for load-test-only traffic.

## Monitoring
Prometheus is available at http://localhost:9090 and Grafana at http://localhost:3000
(development credentials: `admin` / `admin`). Prometheus scrapes `/admin/metrics` and evaluates
alerts for p99 latency, error rate and event queue backlog.

## CI
GitHub Actions runs unit tests, starts Compose, executes integration checks and performs a short k6
smoke benchmark on pushes and pull requests.

## Test walkthrough
1. Traffic at 100 RPS: cache hit ratio should climb as the hot set is cached.
2. Burst button: some requests are allowed, the rest get 429.
3. Flush cache, then "Replica down": previously read items return stale copies, others 503.
4. "Redis down": reads fall back to PostgreSQL.
5. "Pause worker" with writes on: queue depth grows, then drains when resumed (local queue only).
For load, run k6 while watching the dashboard. Real outages: docker compose stop redis (or replica).

## API
GET /items/{id}, PUT /items/{id} {"name","price"}, POST /events {"item_id","kind"}, GET /healthz.
No authentication: add it before exposing this publicly. Set TRUST_CLIENT_ID=false outside load tests.

## Unit tests
    pip install -r requirements.txt pytest && python -m pytest tests

## Layout
app/ service and worker | db/ schema and replication | nginx/ | k6/ | infra/ Terraform + bootstrap
docs/design.md | docs/results/ measured numbers | tools/capacity.py

## Verification status
Run natively: unit tests, integration script, k6 steady load, replica and Redis outage drills.
Not run: docker-compose.yml, Terraform / user_data, the SQS and Redis Cluster code paths, PgBouncer,
ramp and spike scenarios.
