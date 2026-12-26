import asyncio, pytest
from app.core import CircuitBreaker, CircuitOpen
from collections import Counter
from app.metrics import summarise

async def ok(): return 1
async def boom(): raise RuntimeError()
async def slow(): await asyncio.sleep(1)

def test_breaker_opens_then_recovers():
    async def run():
        now = [0.0]
        cb = CircuitBreaker(threshold=2, reset_after=5, clock=lambda: now[0])
        for _ in range(2):
            with pytest.raises(RuntimeError): await cb.call(boom, 1)
        with pytest.raises(CircuitOpen): await cb.call(ok, 1)
        now[0] = 6
        with pytest.raises(RuntimeError): await cb.call(boom, 1)   # failed probe reopens
        with pytest.raises(CircuitOpen): await cb.call(ok, 1)
        now[0] = 12
        assert await cb.call(ok, 1) == 1
        assert await cb.call(ok, 1) == 1
    asyncio.run(run())

def test_timeout_counts_as_failure():
    async def run():
        cb = CircuitBreaker(threshold=1)
        with pytest.raises(TimeoutError): await cb.call(slow, 0.01)
        with pytest.raises(CircuitOpen): await cb.call(ok, 1)
    asyncio.run(run())

def test_summarise_calculates_live_dashboard_metrics():
    counts = Counter({
        "req": 10,
        "ok": 8,
        "err": 1,
        "limited": 1,
        "hit": 7,
        "miss": 3,
        "stale": 1,
        "le20": 10,
    })

    result = summarise(counts)

    assert result["rps"] == 10
    assert result["p99"] == 20
    assert result["hit"] == 70.0
    assert result["err"] == 1
    assert result["limited"] == 1
    assert result["stale"] == 1
