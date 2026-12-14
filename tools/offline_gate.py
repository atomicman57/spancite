import asyncio
import json
from pathlib import Path

from spancite.evals.gates import baseline_ceiling, offline_gate
from spancite.evals.runner import evaluate

actual = asyncio.run(evaluate(Path("scenarios")))
offline_gate(actual, json.loads(Path("evals/baseline.replay.json").read_text()))
print(json.dumps(actual, sort_keys=True, indent=2))

# Recompute weak/negative baselines so stale committed scores cannot hide grader regressions.

for mode in ("heuristic", "hallucinator"):
    result = asyncio.run(evaluate(Path("scenarios"), mode))
    baseline_ceiling(result, minimum_passed=1 if mode == "heuristic" else 0)
    print(f"{mode}: {result['passed']}/{result['total']} passed; ceiling 25%")
