import json
from datetime import date
from pathlib import Path

import pytest

from spancite.agent.prompt import prompt_hash
from spancite.evals.freshness import check_fresh
from spancite.evals.live import available, live_gate, run_live
from spancite.evals.metrics import percentile, reliability
from spancite.providers.base import CompletionRequest, CompletionResponse, Message, Usage
from spancite.providers.pricing import PricedProvider, SpendBudget, SpendCapExceeded, load_prices
from spancite.providers.scripted import ScriptedProvider


@pytest.mark.asyncio
async def test_no_key_skips_and_no_dispatch_over_cap(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert not available()
    assert await run_live(Path("scenarios"), tmp_path) == 0
    assert "skipped: no key" in capsys.readouterr().out
    provider = ScriptedProvider([CompletionResponse(usage=Usage(input_tokens=1, output_tokens=1))])
    guarded = PricedProvider(provider, "test", {"input": 1.0, "output": 2.0}, SpendBudget(0.000001))
    request = CompletionRequest(messages=[Message(role="user", content="hi")], tools=[])
    with pytest.raises(SpendCapExceeded):
        await guarded.complete(request)
    assert provider.requests == []
    guarded.budget = SpendBudget(1.0)
    assert (await guarded.complete(request)).usage.cost_usd == 0.000003
    assert guarded.budget.actual_usd <= guarded.budget.reserved_usd <= 1


def test_prices_freshness_and_thresholds(tmp_path):
    assert load_prices(Path("evals/prices.json"), "gpt-6.2-sol", date(2026, 12, 14))["input"] > 0
    with pytest.raises(ValueError):
        load_prices(Path("evals/prices.json"), "gpt-6.2-sol", date(2028, 1, 1))
    reports = tmp_path / "reports"
    reports.mkdir()
    with pytest.raises(ValueError):
        check_fresh(reports, None, date(2026, 12, 14))
    (reports / "live.json").write_text(
        json.dumps({"source": "live", "prompt_hash": prompt_hash(), "complete": True})
    )
    with pytest.raises(ValueError):
        check_fresh(reports, None, date(2026, 12, 14))
    assert "calibration" in live_gate({"complete": True}, {"status": "calibration_required"})
    with pytest.raises(ValueError):
        live_gate({"complete": False}, {})
    with pytest.raises(ValueError):
        live_gate(
            {"complete": True, "metrics": {"accuracy": 0}},
            {"floors": {"accuracy": 1}, "ceilings": {}},
        )
    with pytest.raises(ValueError):
        live_gate(
            {"complete": True, "metrics": {"cost": 2}}, {"floors": {}, "ceilings": {"cost": 1}}
        )
    assert live_gate({"complete": True, "metrics": {}}, {"floors": {}, "ceilings": {}}).startswith(
        "passed"
    )


def test_pass_power_k_is_all_not_any():
    rows = [{"scenario": "one", "grades": {"passed": x}} for x in [True, False, True]]
    assert reliability(rows) == {"pass_at_k": 1.0, "pass_power_k": 0.0}
    assert reliability([]) == {"pass_at_k": 0.0, "pass_power_k": 0.0}
    assert percentile([1.0, 2.0, 3.0], 0.95) == 3.0
    assert percentile([], 0.95) == 0.0


@pytest.mark.asyncio
async def test_injection_payloads_reach_provider(tmp_path):
    from spancite.agent.briefing import briefing
    from spancite.evals.runner import load_fixture
    from spancite.evals.scenario import Scenario

    attacks = 0
    for path in Path("scenarios").glob("synthetic-*"):
        scenario = Scenario(path)
        if scenario.truth.injection:
            tools = load_fixture(scenario, tmp_path / (path.name + ".db"))
            payload = briefing(scenario.incident, tools).model_dump_json()
            assert scenario.truth.injection.canary in payload
            attacks += 1
    assert attacks == 4
