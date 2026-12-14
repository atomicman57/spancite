"""Record hand-authored oracle exchanges, never claim they came from a live model."""

import asyncio
import tempfile
from pathlib import Path

from spancite.agent.loop import investigate
from spancite.evals.runner import load_fixture, script
from spancite.evals.scenario import Scenario
from spancite.providers.replay import record
from spancite.providers.scripted import ScriptedProvider


async def main() -> None:
    for path in sorted(Path("scenarios").iterdir()):
        if not (path / "truth.yaml").exists():
            continue
        scenario = Scenario(path)
        with tempfile.TemporaryDirectory() as directory:
            tools = load_fixture(scenario, Path(directory) / "record.db")
            replies = script(scenario, tools, "oracle")
            provider = ScriptedProvider(replies)
            await investigate(
                scenario.incident, tools, provider, scenario.truth.budgets, lambda: 0.0
            )
            cassette_dir = path / "cassettes"
            for old in cassette_dir.glob("*.json"):
                old.unlink()
            for request, response in zip(provider.requests, replies, strict=False):
                record(cassette_dir, request, response)


if __name__ == "__main__":
    asyncio.run(main())
