import asyncio
import json
from pathlib import Path

from spancite.evals.gates import offline_gate
from spancite.evals.runner import evaluate

actual = asyncio.run(evaluate(Path("scenarios")))
offline_gate(actual, json.loads(Path("evals/baseline.replay.json").read_text()))
print(json.dumps(actual, sort_keys=True, indent=2))
