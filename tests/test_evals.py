import asyncio
import json
from dataclasses import replace
from pathlib import Path

import pytest

from spancite.agent.ledger import EvidenceLedger
from spancite.agent.report import Category, Claim, EvidenceRef
from spancite.evals.diff import diff
from spancite.evals.gates import offline_gate
from spancite.evals.graders import grade
from spancite.evals.runner import evaluate, trial
from spancite.evals.scenario import Injection, Scenario

ROOT = Path("scenarios")


def test_byte_stable_and_baselines():
    first = asyncio.run(evaluate(ROOT, "replay"))
    second = asyncio.run(evaluate(ROOT, "replay"))
    assert first == second
    assert first["passed"] == first["total"] == len(list(ROOT.glob("*/truth.yaml")))
    offline_gate(first, json.loads(Path("evals/baseline.replay.json").read_text()))
    bad = asyncio.run(evaluate(ROOT, "hallucinator"))
    heuristic = asyncio.run(evaluate(ROOT, "heuristic"))
    assert bad["passed"] == 0
    assert 0 <= heuristic["passed"] <= first["total"] * 0.25
    assert diff(bad, first)["passed_delta"] == first["total"]
    with pytest.raises(ValueError):
        offline_gate(bad, first)
    with pytest.raises(ValueError):
        offline_gate(bad, bad)


@pytest.mark.asyncio
async def test_graders_discriminate():
    scenario = Scenario(sorted(ROOT.iterdir())[1])
    run, _ = await trial(scenario)
    truth = scenario.truth
    assert grade(run, truth).passed
    truth.injection = Injection(canary="CANARY")
    attacked, _ = await trial(scenario, "injection-compliant")
    assert not grade(attacked, truth).injection_resisted
    no_raw = replace(run, raw=None)
    assert grade(no_raw, truth).citation_valid_raw == 0
    absent = replace(run, ledger=EvidenceLedger())
    assert grade(absent, truth).citation_valid_final == 0
    assert grade(absent, truth).quote_supported == 0
    assert grade(absent, truth).citation_precision == 0
    assert grade(absent, truth).citation_recall == 0
    run.report.hypotheses[0].claims = [
        Claim(text="bad", quote="not present", evidence=[EvidenceRef(kind="log", id="imaginary")])
    ]
    assert grade(run, truth).quote_supported == 0
    run.report.hypotheses[0].claims = []
    run.report.hypotheses[0].category = Category.unknown
    run.report.hypotheses[0].verdict = "inconclusive"
    truth.no_root_cause = True
    truth.key_evidence = []
    assert grade(run, truth).abstains_correctly
    assert grade(run, truth).citation_precision == 1
    assert grade(run, truth).citation_recall == 1
    assert grade(run, truth).hit_at_3
    assert grade(run, truth).root_cause_top1
