import os
E = os.environ.get
REDIS_URL = E("REDIS_URL", "redis://localhost:6379/0")
REDIS_CLUSTER = E("REDIS_CLUSTER", "false") == "true"
PRIMARY_DSN = E("PRIMARY_DSN", "postgresql://app:app@localhost:5432/app")
REPLICA_DSN = E("REPLICA_DSN", PRIMARY_DSN)
SQS_URL = E("SQS_URL", "")            # empty: use a Redis Stream (local development)
RATE, BURST = float(E("RATE", "100")), int(E("BURST", "200"))
TRUST_CLIENT_ID = E("TRUST_CLIENT_ID", "false") == "true"   # load testing only
DEMO = E("DEMO", "false") == "true"             # dashboard + fault injection, no auth
CACHE_TTL = int(E("CACHE_TTL", "60"))
CACHE_ENABLED = E("CACHE_ENABLED", "true") == "true"
POOL_SIZE = int(E("POOL_SIZE", "10"))
REQUIRE_API_KEYS = E("REQUIRE_API_KEYS", "false") == "true"
API_KEYS = {entry.strip() for entry in E("API_KEYS", "").split(",") if entry.strip()}
BENCHMARK_MODE = E("BENCHMARK_MODE", "false") == "true"
