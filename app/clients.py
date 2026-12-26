import asyncio, asyncpg
from redis.asyncio import Redis, RedisCluster
from . import config as c

def make_redis():
    cls = RedisCluster if c.REDIS_CLUSTER else Redis
    return cls.from_url(c.REDIS_URL, decode_responses=True, socket_timeout=0.25, socket_connect_timeout=0.25)

async def make_pool(dsn):
    # statement_cache_size=0 is required behind PgBouncer in transaction mode.
    # min_size=0 lets the API start (and degrade) while the database is down.
    return await asyncpg.create_pool(dsn, min_size=0, max_size=c.POOL_SIZE,
                                     statement_cache_size=0, command_timeout=1.0)

class Queue:
    STREAM, GROUP = "events", "writers"

    def __init__(self, redis):
        self.redis, self.sqs = redis, None
        if c.SQS_URL:
            import boto3
            from botocore.config import Config
            self.sqs = boto3.client("sqs", config=Config(max_pool_connections=50, connect_timeout=1,
                                                         read_timeout=12, retries={"max_attempts": 2}))

    async def send(self, body: str):
        if self.sqs:
            await asyncio.to_thread(self.sqs.send_message, QueueUrl=c.SQS_URL, MessageBody=body)
        else:
            await self.redis.xadd(self.STREAM, {"b": body})
