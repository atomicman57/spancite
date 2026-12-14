import argparse
import asyncio
from pathlib import Path

from spancite.evals.live import run_live

parser = argparse.ArgumentParser()
parser.add_argument("--k", type=int, default=5)
parser.add_argument("--max-usd", type=float, default=100.0)
parser.add_argument("--output", type=Path, default=Path("evals/live-output"))
args = parser.parse_args()
raise SystemExit(
    asyncio.run(run_live(Path("scenarios"), args.output, k=args.k, max_usd=args.max_usd))
)
