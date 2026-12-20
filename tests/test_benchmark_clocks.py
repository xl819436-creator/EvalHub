import pytest

from scripts.benchmark_concurrency import run_batch


@pytest.mark.asyncio
@pytest.mark.parametrize("rate", [None, 200.0])
async def test_different_clocks_and_scored_throughput(rate):
    metrics = await run_batch(2, 10, rate)
    assert metrics["passed_per_second"] == pytest.approx(0.9 * metrics["throughput"])
    assert metrics["end_to_end_p95_ms"] >= metrics["p95_ms"] > 0
    assert metrics["end_to_end_p95_ms"] >= metrics["queue_p95_ms"] >= 0
    assert metrics["arrival_rate"] == rate


@pytest.mark.asyncio
@pytest.mark.parametrize("rate", [0, -1, float("nan")])
async def test_invalid_arrival_rate(rate):
    with pytest.raises(ValueError):
        await run_batch(1, arrival_rate=rate)
