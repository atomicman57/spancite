"""Safe terminal-only demo transcript, suitable for text proof."""

import asyncio
from pathlib import Path

from spancite.agent.render import markdown
from spancite.evals.runner import trial
from spancite.evals.scenario import Scenario

scenario = Scenario(Path("scenarios/hookrelay-429-storm"))
run, grades = asyncio.run(trial(scenario, "replay"))
print(markdown(run.report))
print("Replay source: synthetic scripted responses over captured local telemetry. $0.")
print("Citation validity:", grades["citation_valid_final"])
