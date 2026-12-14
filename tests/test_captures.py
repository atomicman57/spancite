import json
from pathlib import Path

import pytest

from spancite.evals.runner import trial
from spancite.evals.scenario import Scenario


@pytest.mark.parametrize("path", sorted(Path("scenarios").glob("hookrelay-*")))
@pytest.mark.asyncio
async def test_capture_provenance_and_baseline(path):
    source = json.loads((path / "capture.json").read_text())
    assert source["assertions"]
    assert source["source_commit"].startswith(source["runtime_version"])
    text = (path / "telemetry.jsonl").read_text()
    assert "Authorization" not in text
    assert "url.full" not in text
    assert "network.peer" not in text
    assert "decoy.example.test" in text
    scenario = Scenario(path)
    _, oracle = await trial(scenario)
    _, heuristic = await trial(scenario, "heuristic")
    assert oracle["passed"]
    assert not heuristic["passed"]
