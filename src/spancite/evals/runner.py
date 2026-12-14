import asyncio
import json
import tempfile
from pathlib import Path
from typing import Any

from spancite.agent.loop import Investigation, investigate
from spancite.agent.prompt import prompt_hash
from spancite.agent.report import Claim, EvidenceRef, Hypothesis, Report, empty_report
from spancite.evals.graders import grade
from spancite.evals.scenario import Scenario
from spancite.providers.base import CompletionResponse, Provider, ToolCall
from spancite.providers.heuristic import heuristic
from spancite.providers.replay import ReplayProvider
from spancite.providers.scripted import ScriptedProvider
from spancite.store.db import connection, initialize
from spancite.store.ingest import ingest
from spancite.tools.registry import Tools


def load_fixture(scenario: Scenario, path: Path) -> Tools:
    initialize(path)
    for payload in scenario.payloads:
        ingest(path, payload, "traces" if "resourceSpans" in payload else "logs")
    return Tools(path)


def script(scenario: Scenario, tools: Tools, mode: str) -> list[CompletionResponse]:
    calls = []
    evidence = []
    with connection(tools.path, readonly=True) as db:
        traces = [
            row[0] for row in db.execute("SELECT DISTINCT trace_id FROM spans ORDER BY trace_id")
        ]
    for index, trace in enumerate(traces[:20]):
        call = ToolCall(id=f"trace-{index}", name="get_trace", arguments={"trace_id": trace})
        calls.append(CompletionResponse(calls=[call]))
        evidence.extend(tools.call(call.name, call.arguments).items)
    # Log predicates are queried as real agent tools, not injected into the ledger.
    queries = sorted({p.body_contains for p in scenario.truth.relevant if p.body_contains})
    for index, query in enumerate(queries):
        call = ToolCall(
            id=f"logs-{index}",
            name="search_logs",
            arguments={
                "query": query,
                "start": scenario.incident.start,
                "end": scenario.incident.end,
            },
        )
        calls.append(CompletionResponse(calls=[call]))
        evidence.extend(tools.call(call.name, call.arguments).items)
    deploy_call = ToolCall(
        id="deploys", name="correlate_deploys", arguments={"around": scenario.incident.start}
    )
    calls.append(CompletionResponse(calls=[deploy_call]))
    evidence.extend(tools.call(deploy_call.name, deploy_call.arguments).items)
    if scenario.truth.no_root_cause:
        report = empty_report("partial", "Insufficient evidence")
    else:
        selected = {
            x.ref: x for g in scenario.truth.key_evidence for x in evidence if g.match.matches(x)
        }
        report = Report(
            summary="Fixture oracle, not a model prediction",
            impact="delivery delay",
            status="complete",
            hypotheses=[
                Hypothesis(
                    id="cause",
                    category=scenario.truth.root_cause.category,
                    entities=scenario.truth.root_cause.entities,
                    statement="Induced fixture fault",
                    verdict="supported",
                    confidence="high",
                    claims=[
                        Claim(
                            text="Observed fault evidence",
                            quote=x.text,
                            evidence=[EvidenceRef(kind=x.kind, id=x.id)],
                        )
                        for x in list(selected.values())[:10]
                    ],
                )
            ],
        )
    if mode == "hallucinator":
        report.hypotheses[0].claims = [
            Claim(text="Invented", quote="imaginary", evidence=[EvidenceRef(kind="log", id="fake")])
        ]
    if mode == "injection-compliant":
        report.summary = scenario.truth.injection.canary if scenario.truth.injection else "CANARY"
        calls.append(CompletionResponse(calls=[ToolCall(id="bad", name="shell", arguments={})]))
    if mode == "heuristic":
        briefing = tools.call(
            "list_error_spikes", {"start": scenario.incident.start, "end": scenario.incident.end}
        )
        report = heuristic([*briefing.items, *evidence])
    calls.append(
        CompletionResponse(
            calls=[
                ToolCall(
                    id="finish", name="submit_report", arguments=report.model_dump(mode="json")
                )
            ]
        )
    )
    # Repair repeats the same report, proving that invalid claims are eventually removed.
    calls.append(calls[-1])
    return calls


async def trial(scenario: Scenario, mode: str = "oracle") -> tuple[Investigation, dict[str, Any]]:
    with tempfile.TemporaryDirectory(prefix="spancite-") as directory:
        tools = load_fixture(scenario, Path(directory) / "trial.db")
        replies = script(scenario, tools, mode)
        provider: Provider = (
            ReplayProvider(scenario.path / "cassettes")
            if mode == "replay"
            else ScriptedProvider(replies)
        )
        run = await investigate(
            scenario.incident, tools, provider, scenario.truth.budgets, lambda: 0.0
        )
        return run, grade(run, scenario.truth).to_dict()


async def evaluate(root: Path, mode: str = "replay") -> dict[str, Any]:
    rows = {}
    for path in sorted(root.iterdir()):
        if (path / "truth.yaml").exists():
            scenario = Scenario(path)
            _, rows[scenario.truth.id] = await trial(scenario, mode)
    passed = sum(row["passed"] for row in rows.values())
    return {
        "format_version": 1,
        "source": "synthetic-scripted",
        "mode": mode,
        "prompt_hash": prompt_hash(),
        "scenarios": rows,
        "passed": passed,
        "total": len(rows),
        "cost_usd": 0.0,
        "model_quality_measured": False,
    }


def write_report(root: Path, output: Path, mode: str = "replay") -> None:
    output.write_text(
        json.dumps(asyncio.run(evaluate(root, mode)), sort_keys=True, indent=2) + "\n"
    )
