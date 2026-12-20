"""Day 27：1/5/10 并发基准实验（Mock，不花钱）。"""

import argparse
import asyncio
import json
import math
import statistics
import time

from evalhub_core.evaluators import EvaluationItem, ExactMatchEvaluator
from evalhub_core.metrics import percentile


def make_items(total: int = 50) -> list[EvaluationItem]:
    return [
        EvaluationItem(id=f"case-{i}", category="math", input="q",
                       expected="2", actual="2" if i % 10 != 0 else "3")
        for i in range(total)
    ]


async def run_batch(concurrency: int, total: int = 50, arrival_rate: float | None = None) -> dict:
    """默认整批同时到达。指定到达率后，按理想到达时间记录调度滞后。"""
    if concurrency < 1 or total < 1:
        raise ValueError("concurrency and total must be positive")
    if arrival_rate is not None and (not math.isfinite(arrival_rate) or arrival_rate <= 0):
        raise ValueError("arrival_rate must be positive and finite")
    items = make_items(total)
    evaluator = ExactMatchEvaluator()
    sem = asyncio.Semaphore(concurrency)
    latencies, queues, end_to_end, lag = [], [], [], []
    started = time.perf_counter()

    async def one(index: int, item: EvaluationItem) -> None:
        scheduled = started + (index / arrival_rate if arrival_rate else 0)
        if arrival_rate:
            await asyncio.sleep(max(0, scheduled - time.perf_counter()))
        arrived = time.perf_counter()
        lag.append((arrived - scheduled) * 1000)
        async with sem:
            t0 = time.perf_counter()
            await asyncio.sleep(0.01)  # 模拟一次调用
            evaluator.evaluate(item)
            finished = time.perf_counter()
            queues.append((t0 - arrived) * 1000)
            latencies.append((finished - t0) * 1000)
            end_to_end.append((finished - scheduled) * 1000)

    await asyncio.gather(*(one(i, item) for i, item in enumerate(items)))
    elapsed = time.perf_counter() - started
    return {
        "concurrency": concurrency,
        "total": total,
        "arrival_rate": arrival_rate,
        "throughput": total / elapsed,
        "passed_per_second": sum(item.passed for item in items) / elapsed,
        "schedule_lag_p95_ms": percentile(lag, 95),
        "queue_p95_ms": percentile(queues, 95),
        "end_to_end_p95_ms": percentile(end_to_end, 95),
        "mean_ms": statistics.mean(latencies),
        "p95_ms": percentile(latencies, 95),
        "fail_rate": sum(1 for i in items if not i.passed) / total,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--arrival-rate", type=float, help="每秒计划到达的请求数，默认同时到达")
    parser.add_argument("--total", type=int, default=50)
    args = parser.parse_args()
    for c in (1, 5, 10):
        result = asyncio.run(run_batch(c, args.total, args.arrival_rate))
        print(json.dumps(result))