import json
import math
import os
import tempfile
import time
import uuid
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from spancite.agent.loop import investigate
from spancite.agent.prompt import prompt_hash
from spancite.evals.graders import grade
from spancite.evals.metrics import percentile, reliability
from spancite.evals.runner import load_fixture
from spancite.evals.scenario import Scenario
from spancite.providers.base import Provider
from spancite.providers.pricing import PricedProvider, SpendBudget, load_prices


def available() -> list[tuple[str, str]]:
    models = []
    if os.environ.get("ANTHROPIC_API_KEY"):
        models.append(
            ("anthropic", os.environ.get("SPANCITE_ANTHROPIC_MODEL", "claude-sonnet-4-6"))
        )
    if os.environ.get("OPENAI_API_KEY"):
        models.append(("openai", os.environ.get("SPANCITE_OPENAI_MODEL", "gpt-6.2-sol")))
    return models


def live_gate(report: dict[str, Any], thresholds: dict[str, Any]) -> str:
    if not report["complete"]:
        raise ValueError("incomplete live run, possibly spend cap reached")
    if thresholds.get("status") == "calibration_required":
        return "calibration required: no measured model-quality baseline yet"
    for name, floor in thresholds["floors"].items():
        if report["metrics"][name] < floor:
            raise ValueError("live metric below floor: " + name)
    for name, ceiling in thresholds["ceilings"].items():
        if report["metrics"][name] > ceiling:
            raise ValueError("live metric above ceiling: " + name)
    return "passed measured live thresholds"


async def run_live(root: Path, output: Path, *, k: int = 5, max_usd: float = 1.0) -> int:
    if k < 1 or not math.isfinite(max_usd) or max_usd <= 0:
        raise ValueError("k and max-usd must be finite and positive")
    if not available():
        print("skipped: no key (ANTHROPIC_API_KEY or OPENAI_API_KEY)")
        return 0
    output.mkdir(parents=True, exist_ok=True)
    spend = SpendBudget(max_usd)
    any_failure = False
    for name, model in available():
        prices = load_prices(Path("evals/prices.json"), model, date.today())
        provider: Provider
        if name == "anthropic":
            from spancite.providers.anthropic import AnthropicProvider

            provider = AnthropicProvider(model)
        else:
            from spancite.providers.openai import OpenAIProvider

            provider = OpenAIProvider(model)
        priced = PricedProvider(provider, model, prices, spend)
        trials: list[dict[str, Any]] = []
        paths = sorted(root.glob("*/truth.yaml"))
        complete = True
        for path in paths:
            scenario = Scenario(path.parent)
            for index in range(k):
                with tempfile.TemporaryDirectory(prefix="spancite-live-") as directory:
                    tools = load_fixture(scenario, Path(directory) / "trial.db")
                    started = time.monotonic()
                    run = await investigate(
                        scenario.incident, tools, priced, scenario.truth.budgets, time.monotonic
                    )
                    grades = grade(run, scenario.truth).to_dict()
                    trials.append(
                        {
                            "scenario": scenario.truth.id,
                            "tier": scenario.truth.tier,
                            "trial": index,
                            "grades": grades,
                            "latency_seconds": time.monotonic() - started,
                            "usage": run.usage.model_dump(),
                            "outcome": run.outcome,
                        }
                    )
                    if not grades["passed"]:
                        transcript = {
                            "scenario": scenario.truth.id,
                            "report": run.report.model_dump(mode="json"),
                            "steps": run.steps,
                            "exchanges": priced.transcripts,
                        }
                        (output / f"failure-{name}-{scenario.truth.id}-{index}.json").write_text(
                            json.dumps(transcript, indent=2) + "\n"
                        )
                    priced.transcripts.clear()
                    if run.outcome == "provider_error":
                        complete = False
                        break
            if not complete:
                break
        metrics = {
            **reliability(trials),
            "p95_latency_seconds": percentile([t["latency_seconds"] for t in trials], 0.95),
            "cost_usd": spend.actual_usd,
            "root_cause_top1": sum(t["grades"]["root_cause_top1"] for t in trials)
            / max(1, len(trials)),
            "citation_recall": sum(t["grades"]["citation_recall"] for t in trials)
            / max(1, len(trials)),
            "citation_valid_raw": sum(t["grades"]["citation_valid_raw"] for t in trials)
            / max(1, len(trials)),
        }
        report: dict[str, Any] = {
            "source": "live",
            "model": model,
            "provider": name,
            "prompt_hash": prompt_hash(model),
            "run_id": uuid.uuid4().hex,
            "artifact_url": os.environ.get("SPANCITE_EVAL_ARTIFACT_URL", ""),
            "date": date.today().isoformat(),
            "k": k,
            "complete": complete,
            "metrics": metrics,
            "trials": trials,
            "reserved_usd": spend.reserved_usd,
        }
        try:
            report["gate"] = live_gate(
                report, yaml.safe_load(Path("evals/thresholds.yaml").read_text())
            )
        except ValueError as error:
            report["gate"] = str(error)
            any_failure = True
        filename = f"{date.today().isoformat()}-{model}-{prompt_hash()[:12]}"
        (output / (filename + ".json")).write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n"
        )
        (output / (filename + ".md")).write_text(
            "# Live evaluation\n\n" + json.dumps(metrics, indent=2) + "\n\n" + report["gate"] + "\n"
        )
        print(
            json.dumps({"model": model, "metrics": metrics, "gate": report["gate"]}, sort_keys=True)
        )
    return int(any_failure)
