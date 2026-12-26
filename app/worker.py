"""Drains the queue and writes events to the primary in batches. At-least-once + idempotent insert."""
import asyncio, json, logging, socket, os
from redis.exceptions import ResponseError
from . import config as c
from .clients import make_redis, make_pool, Queue

SQL = """INSERT INTO events(event_id, item_id, kind)
SELECT * FROM unnest($1::uuid[], $2::int[], $3::text[]) ON CONFLICT (event_id) DO NOTHING"""

def parse(bodies):
    rows = []
    for b in bodies:
        try:
            e = json.loads(b)
            item = int(e["item_id"])
            if not -2**31 <= item < 2**31 or "\x00" in e["kind"]:
                raise ValueError("out of range")
            rows.append((e["event_id"], item, e["kind"]))
        except Exception:
            logging.error("dropping malformed message: %r", b)
    return rows

async def write(pool, bodies):
    rows = parse(bodies)
    if rows:
        await pool.execute(SQL, *map(list, zip(*rows)))

async def redis_loop(redis, pool):
    name, start = f"{socket.gethostname()}-{os.getpid()}", "0"
    while True:
        try:
            await redis.xgroup_create(Queue.STREAM, Queue.GROUP, id="0", mkstream=True)
        except ResponseError as e:
            if "BUSYGROUP" not in str(e):
                raise
        if c.DEMO and await redis.sismember("demo:faults", "worker"):
            await asyncio.sleep(1)
            continue
        # reclaim messages left unacknowledged by crashed workers
        claimed = await redis.xautoclaim(Queue.STREAM, Queue.GROUP, name, 30000, start, count=500)
        start, msgs = claimed[0], claimed[1]
        if not msgs:
            res = await redis.xreadgroup(Queue.GROUP, name, {Queue.STREAM: ">"}, count=500, block=100)
            msgs = res[0][1] if res else []
        if msgs:
            await write(pool, [m[1]["b"] for m in msgs])
            ids = [m[0] for m in msgs]
            await redis.xack(Queue.STREAM, Queue.GROUP, *ids)
            await redis.xdel(Queue.STREAM, *ids)

async def sqs_loop(queue, pool):
    while True:
        r = await asyncio.to_thread(queue.sqs.receive_message, QueueUrl=c.SQS_URL,
                                    MaxNumberOfMessages=10, WaitTimeSeconds=10)
        msgs = r.get("Messages", [])
        if msgs:   # SQS returns at most 10 per call; run several workers for more throughput
            await write(pool, [m["Body"] for m in msgs])
            await asyncio.to_thread(queue.sqs.delete_message_batch, QueueUrl=c.SQS_URL,
                Entries=[{"Id": str(i), "ReceiptHandle": m["ReceiptHandle"]} for i, m in enumerate(msgs)])

async def main():
    redis = make_redis()
    # blocking stream reads need a longer socket timeout than the API's
    if not c.REDIS_CLUSTER:
        from redis.asyncio import Redis
        redis = Redis.from_url(c.REDIS_URL, decode_responses=True, socket_timeout=5)
    pool, queue = await make_pool(c.PRIMARY_DSN), Queue(redis)
    while True:
        try:
            await (sqs_loop(queue, pool) if queue.sqs else redis_loop(redis, pool))
        except Exception:
            logging.exception("worker error; retrying")
            await asyncio.sleep(1)

if __name__ == "__main__":
    asyncio.run(main())
