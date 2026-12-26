import asyncio, time

class CircuitOpen(Exception):
    pass

class CircuitBreaker:
    """closed -> open after `threshold` consecutive failures; one probe after `reset_after` seconds."""
    def __init__(self, threshold=5, reset_after=5.0, clock=time.monotonic):
        self.threshold, self.reset_after, self.clock = threshold, reset_after, clock
        self.failures, self.opened_at, self.probing = 0, None, False

    async def call(self, fn, timeout):
        probe = False
        if self.opened_at is not None:
            if self.probing or self.clock() - self.opened_at < self.reset_after:
                raise CircuitOpen()
            probe = self.probing = True
        try:
            result = await asyncio.wait_for(fn(), timeout)
        except Exception:
            self.failures += 1
            if probe or self.failures >= self.threshold:
                self.opened_at = self.clock()
            raise
        else:
            self.failures, self.opened_at = 0, None
            return result
        finally:
            if probe:
                self.probing = False

# Atomic token bucket; uses the Redis clock so all API nodes agree on time.
TOKEN_BUCKET = """
local rate, burst = tonumber(ARGV[1]), tonumber(ARGV[2])
local t = redis.call('TIME'); local now = t[1] + t[2] / 1000000
local d = redis.call('HMGET', KEYS[1], 'n', 't')
local n = tonumber(d[1]) or burst
n = math.min(burst, n + math.max(0, now - (tonumber(d[2]) or now)) * rate)
local ok = 0
if n >= 1 then n = n - 1; ok = 1 end
redis.call('HSET', KEYS[1], 'n', n, 't', now)
redis.call('EXPIRE', KEYS[1], math.ceil(burst / rate) + 1)
return ok
"""
