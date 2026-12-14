import argparse
import asyncio
import math
from pathlib import Path

from spancite.evals.live import run_live


def positive_finite(value: str) -> float:
    amount = float(value)
    if not math.isfinite(amount) or amount <= 0:
        raise argparse.ArgumentTypeError("max-usd must be finite and positive")
    return amount


parser = argparse.ArgumentParser()
parser.add_argument("--k", type=int, default=5)
parser.add_argument("--max-usd", type=positive_finite, default=1.0)
parser.add_argument("--output", type=Path, default=Path("evals/live-output"))
args = parser.parse_args()
raise SystemExit(
    asyncio.run(run_live(Path("scenarios"), args.output, k=args.k, max_usd=args.max_usd))
)
