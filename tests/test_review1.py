import json
import sqlite3
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from test_agent import example_report
from test_ingest import payload

from spancite.agent.briefing import briefing
from spancite.agent.budget import Limits
from spancite.agent.guard import envelope
from spancite.agent.ledger import EvidenceLedger
from spancite.agent.loop import investigate
from spancite.agent.report import Incident
from spancite.agent.verify import verify
from spancite.api.app import create_app
from spancite.config import Settings
from spancite.evals.freshness import check_fresh
from spancite.providers.base import CompletionRequest, CompletionResponse, Message, Usage
from spancite.providers.pricing import PricedProvider, SpendBudget
from spancite.providers.scripted import ScriptedProvider
from spancite.store.db import connection, initialize
from spancite.store.ingest import ingest
from spancite.tools.models import Evidence, Result
from spancite.tools.registry import Tools


def test_redact_decoded_nested_attributes(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    attrs = [
        {"key": "note", "value": {"stringValue": "password=x"}},
        {
            "key": "nested",
            "value": {
                "kvlistValue": {
                    "values": [
                        {
                            "key": "array",
                            "value": {
                                "arrayValue": {
                                    "values": [
                                        {"stringValue": "password=hidden"},
                                        {"intValue": "4"},
                                    ]
                                }
                            },
                        }
                    ]
                }
            },
        },
    ]
    ingest(path, payload(attributes=attrs, events=[{"name": "password=event"}]), "traces")
    with connection(path) as db:
        row = db.execute("SELECT attrs,events FROM spans").fetchone()
    assert json.loads(row["attrs"]) == {
        "note": "password=[REDACTED]",
        "nested": {"array": ["password=[REDACTED]", 4]},
    }
    assert json.loads(row["events"]) == [{"name": "password=[REDACTED]"}]


def test_bad_stored_attributes_are_typed(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    ingest(path, payload(), "traces")
    with connection(path) as db:
        db.execute("UPDATE spans SET attrs='{' ")
        db.execute("INSERT INTO logs VALUES ('one',100,17,'svc','failure','','','{')")
    tools = Tools(path)
    assert tools.call("get_trace", {"trace_id": "a" * 32}).error == "invalid_stored_data"
    assert tools.call("search_logs", {"query": "failure"}).error == "invalid_stored_data"
    assert briefing(Incident(title="bad", start=0, end=1000), tools).error == "invalid_stored_data"


def test_readonly_missing_database_never_created(tmp_path):
    path = tmp_path / "missing?#.db"
    with pytest.raises(sqlite3.OperationalError), connection(path, readonly=True):
        pass
    assert not path.exists()


@pytest.mark.parametrize(
    "quote", ["\" angle < > & apostrophe '", "&quot; angle &lt; &gt; &amp; apostrophe &#x27;"]
)
def test_quote_encoding(quote):
    text = "\" angle < > & apostrophe ' "
    item = Evidence(kind="span", id="one", text=text, ts_ns=1, service="svc", origin="structured")
    ledger = EvidenceLedger()
    ledger.add(Result(items=[item]))
    checked = verify(example_report("span:one", quote), ledger, lambda _: item, 0, 2)
    assert checked.invalid == 0
    assert checked.report.hypotheses[0].verdict == "supported"
    assert "&quot;" not in envelope(text, "known")
    assert "&lt;" in envelope(text, "known")


@pytest.mark.parametrize("quote", ["failure", "observed failure"])
def test_logs_alone_cannot_support(quote):
    item = Evidence(
        kind="log", id="one", text="observed failure", ts_ns=1, service="svc", origin="free_text"
    )
    ledger = EvidenceLedger()
    ledger.add(Result(items=[item]))
    checked = verify(example_report("log:one", quote), ledger, lambda _: item, 0, 2)
    assert checked.invalid == (1 if len(quote) < 12 else 0)
    assert checked.report.hypotheses[0].verdict == "inconclusive"


@pytest.mark.asyncio
async def test_pricing_refunds_each_call():
    provider = ScriptedProvider([CompletionResponse(usage=Usage(input_tokens=1))] * 4)
    priced = PricedProvider(provider, "test", {"input": 1.0, "output": 1.0}, SpendBudget(0.02))
    request = CompletionRequest(messages=[Message(role="user", content="hi")], tools=[])
    for _ in range(4):
        await priced.complete(request)
    assert priced.budget.reserved_usd == pytest.approx(0.000004)
    assert priced.budget.actual_usd == pytest.approx(0.000004)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "limits,reason",
    [(Limits(max_input_tokens=1), "input_tokens"), (Limits(max_cost_usd=0.000001), "cost")],
)
async def test_predispatch_limits(tmp_path, limits, reason):
    path = tmp_path / "db"
    initialize(path)
    raw = ScriptedProvider([CompletionResponse()])
    provider = PricedProvider(raw, "test", {"input": 1.0, "output": 1.0}, SpendBudget(1.0))
    run = await investigate(
        Incident(title="test", start=0, end=10), Tools(path), provider, limits, lambda: 0.0
    )
    assert run.outcome == reason
    assert not raw.requests


def test_incident_body_cap_and_api_rate_limit(tmp_path):
    settings = Settings(
        database=tmp_path / "db", bearer_token=SecretStr("test"), max_body_bytes=100
    )
    with TestClient(create_app(settings)) as client:
        client.headers["Authorization"] = "Bearer test"
        assert client.post("/api/incidents", content=b" " * 101).status_code == 413
        statuses = [client.get("/api/investigations/missing").status_code for _ in range(65)]
        assert 429 in statuses
        assert client.get("/healthz").status_code == 200


def fresh_fixture(tmp_path):
    from spancite.agent.prompt import prompt_hash

    root = tmp_path / "scenarios"
    (root / "one").mkdir(parents=True)
    (root / "one/truth.yaml").write_text("id: one\n")
    thresholds = tmp_path / "thresholds.yaml"
    thresholds.write_text("status: measured\nfloors: {pass_power_k: 0.8}\nceilings: {cost: 1}\n")
    report = {
        "source": "live",
        "model": "test",
        "prompt_hash": prompt_hash("test"),
        "complete": True,
        "gate": "passed measured live thresholds",
        "run_id": "ci-123",
        "artifact_url": "https://github.com/atomicman57/spancite/actions/runs/123#artifacts",
        "date": "2026-12-14",
        "k": 5,
        "metrics": {"pass_power_k": 1.0, "cost": 0.1},
        "trials": [{"scenario": "one", "trial": i} for i in range(5)],
    }
    return root, thresholds, report


@pytest.mark.parametrize(
    "change",
    [
        {"source": "synthetic-scripted"},
        {"prompt_hash": "wrong"},
        {"complete": False},
        {"gate": "calibration required"},
        {"run_id": ""},
        {"artifact_url": ""},
        {"artifact_url": None},
        {"artifact_url": "file:///tmp/report"},
        {"k": 4},
        {"k": True},
        {"date": "2026-11-29"},
        {"date": "2026-12-15"},
        {"date": "bad"},
        {"trials": []},
        {"trials": [{"scenario": "one", "trial": 0}] * 5},
        {"trials": [{"scenario": "other", "trial": i} for i in range(5)]},
        {"metrics": {"pass_power_k": 0.5, "cost": 0.1}},
        {"metrics": {"pass_power_k": 1.0, "cost": 2}},
        {"metrics": {"cost": 0.1}},
        {"metrics": {"pass_power_k": float("nan"), "cost": 0.1}},
        {"model": "changed"},
    ],
)
def test_freshness_rejects_each_invalid_report(tmp_path, change):
    root, thresholds, report = fresh_fixture(tmp_path)
    report.update(change)
    (tmp_path / "live.json").write_text(json.dumps(report))
    with pytest.raises(ValueError, match="no current live report"):
        check_fresh(
            tmp_path, None, date(2026, 12, 14), thresholds_path=thresholds, scenarios_root=root
        )


def test_freshness_acceptance_age_and_calibration(tmp_path):
    root, thresholds, report = fresh_fixture(tmp_path)
    (tmp_path / "live.json").write_text(json.dumps(report))
    assert check_fresh(
        tmp_path, None, date(2026, 12, 28), thresholds_path=thresholds, scenarios_root=root
    ).startswith("fresh")
    with pytest.raises(ValueError):
        check_fresh(
            tmp_path,
            None,
            date(2026, 12, 28),
            max_age_days=13,
            thresholds_path=thresholds,
            scenarios_root=root,
        )
    thresholds.write_text("status: calibration_required\nfloors: {}\nceilings: {}\n")
    with pytest.raises(ValueError):
        check_fresh(
            tmp_path, None, date(2026, 12, 14), thresholds_path=thresholds, scenarios_root=root
        )


@pytest.mark.parametrize("days,valid", [(-1, False), (0, True), (30, True), (31, False)])
def test_waiver_lifetime(tmp_path, days, valid):
    from spancite.agent.prompt import prompt_hash

    waiver = tmp_path / "waiver.json"
    today = date(2026, 12, 14)
    waiver.write_text(
        json.dumps(
            {
                "prompt_hash": prompt_hash(),
                "reason": "No paid calls authorized",
                "expires": str(today + timedelta(days=days)),
            }
        )
    )
    if valid:
        assert check_fresh(tmp_path / "reports", waiver, today).startswith("eval-skip")
    else:
        with pytest.raises(ValueError):
            check_fresh(tmp_path / "reports", waiver, today)


@pytest.mark.asyncio
async def test_retry_attempts_reserve_individually():
    class TransientProvider:
        name = "test"
        calls = 0

        async def complete(self, request):
            self.calls += 1
            if self.calls == 1:
                raise TimeoutError()
            return CompletionResponse(usage=Usage(input_tokens=1))

    raw = TransientProvider()
    priced = PricedProvider(raw, "test", {"input": 1.0, "output": 1.0}, SpendBudget(0.02))
    request = CompletionRequest(messages=[], tools=[])
    upper = priced.reservation_cost(request)
    await priced.complete(request)
    assert raw.calls == 2
    assert priced.budget.reserved_usd == pytest.approx(upper + 0.000001)
    from spancite.providers.pricing import SpendCapExceeded

    raw.calls = 0
    priced.budget = SpendBudget(upper * 1.5)
    with pytest.raises(SpendCapExceeded):
        await priced.complete(request)
    assert raw.calls == 1


def test_independent_token_and_service_limits():
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    from spancite.http_security import BearerMiddleware

    async def ok(request):
        return JSONResponse({"ok": True})

    api = BearerMiddleware(Starlette(routes=[Route("/", ok)]), ("one", "two"))
    mcp = BearerMiddleware(Starlette(routes=[Route("/", ok)]), "one")
    with TestClient(api) as client, TestClient(mcp) as mcp_client:
        for _ in range(60):
            assert client.get("/", headers={"Authorization": "Bearer one"}).status_code == 200
        assert client.get("/", headers={"Authorization": "Bearer one"}).status_code == 429
        assert client.get("/", headers={"Authorization": "Bearer two"}).status_code == 200
        assert mcp_client.get("/", headers={"Authorization": "Bearer one"}).status_code == 200


def test_baseline_ceiling_rejects_unexpected_success():
    from spancite.evals.gates import baseline_ceiling

    baseline_ceiling({"total": 24, "passed": 6})
    for report in [{"total": 24, "passed": 7}, {"total": 0, "passed": 0}]:
        with pytest.raises(ValueError):
            baseline_ceiling(report)


def test_quote_minimum_is_configurable():
    item = Evidence(
        kind="span", id="one", text="failure observed", ts_ns=1, service="svc", origin="structured"
    )
    ledger = EvidenceLedger()
    ledger.add(Result(items=[item]))
    report = example_report("span:one", "failure")
    assert verify(report, ledger, lambda _: item, 0, 2).invalid == 1
    assert verify(report, ledger, lambda _: item, 0, 2, min_quote_length=7).invalid == 0


def test_live_sdk_retries_disabled(monkeypatch):
    import anthropic
    import openai

    from spancite.providers.anthropic import AnthropicProvider
    from spancite.providers.openai import OpenAIProvider

    calls = []

    def client(**kwargs):
        calls.append(kwargs)
        return object()

    monkeypatch.setattr(anthropic, "AsyncAnthropic", client)
    monkeypatch.setattr(openai, "AsyncOpenAI", client)
    AnthropicProvider("test")
    OpenAIProvider("test")
    assert all(c["max_retries"] == 0 for c in calls)


@pytest.mark.parametrize(
    "provider_name,model", [("anthropic", "claude-sonnet-4-6"), ("openai", "gpt-6.2-sol")]
)
def test_api_live_factories_are_priced(tmp_path, monkeypatch, provider_name, model):
    import spancite.api.app as api_module
    import spancite.providers.anthropic as anthropic_module
    import spancite.providers.openai as openai_module
    from spancite.agent.loop import Investigation
    from spancite.agent.report import empty_report

    seen = []
    monkeypatch.setattr(anthropic_module, "AnthropicProvider", lambda model: ScriptedProvider([]))
    monkeypatch.setattr(openai_module, "OpenAIProvider", lambda model: ScriptedProvider([]))

    async def fake_investigate(incident, tools, provider, limits, clock):
        seen.append((provider, limits))
        return Investigation(
            empty_report("partial", "test"), EvidenceLedger(), Usage(), None, (), "test"
        )

    monkeypatch.setattr(api_module, "investigate", fake_investigate)
    settings = Settings(
        database=tmp_path / "db",
        bearer_token=SecretStr("test"),
        provider=provider_name,
        model=model,
        max_cost_usd=0.25,
    )
    import time

    with TestClient(create_app(settings)) as client:
        client.headers["Authorization"] = "Bearer test"
        ident = client.post("/api/incidents", json={"title": "test", "start": 0, "end": 10}).json()[
            "incident_id"
        ]
        assert client.post(f"/api/incidents/{ident}/investigate").status_code == 202
        for _ in range(100):
            if seen:
                break
            time.sleep(0.01)
    assert isinstance(seen[0][0], PricedProvider)
    assert seen[0][0].budget.maximum_usd == settings.daily_max_cost_usd
    assert seen[0][1].max_cost_usd == 0.25


@pytest.mark.asyncio
async def test_sdk_transport_retry_and_investigation_cap():
    import httpx

    from spancite.providers.pricing import SpendCapExceeded

    class SDKFailure:
        name = "test"
        calls = 0

        async def complete(self, request):
            self.calls += 1
            raise RuntimeError("SDK wrapped transport failure") from httpx.ConnectError("offline")

    raw = SDKFailure()
    priced = PricedProvider(raw, "test", {"input": 1.0, "output": 1.0}, SpendBudget(1.0))
    request = CompletionRequest(messages=[], tools=[])
    with pytest.raises(SpendCapExceeded):
        await priced.complete(
            request,
            max_cost_usd=priced.estimate_cost(request) + priced.reservation_cost(request) * 0.5,
        )
    assert raw.calls == 1
    raw.calls = 0
    with pytest.raises(RuntimeError):
        await priced.complete(request)
    assert raw.calls == 3


def test_prompt_hash_covers_model_and_behavior(monkeypatch):
    import spancite.agent.prompt as prompt

    original = prompt.prompt_hash("model")
    assert original != prompt.prompt_hash("other")
    real_files = prompt.files
    for name in [
        "providers/anthropic.py",
        "providers/openai.py",
        "providers/wire.py",
        "agent/briefing.py",
        "agent/loop.py",
        "agent/verify.py",
        "agent/guard.py",
        "tools/registry.py",
        "store/ingest.py",
        "otlp/decode.py",
        "otlp/models.py",
    ]:

        class ChangedFile:
            def joinpath(self, path):
                self.path = path
                return self

            def read_text(self, changed=name):
                return real_files("spancite").joinpath(self.path).read_text() + (
                    " changed" if self.path == changed else ""
                )

        monkeypatch.setattr(prompt, "files", lambda _: ChangedFile())
        assert prompt.prompt_hash("model") != original


@pytest.mark.asyncio
async def test_mcp_tool_limits_are_per_identity(tmp_path):
    from mcp import Client

    from spancite.http_security import auth_identity
    from spancite.mcp_server import create_server

    path = tmp_path / "db"
    initialize(path)
    server = create_server(path, clock=lambda: 0.0)
    reset = auth_identity.set("token-one")
    try:
        async with Client(server) as client:
            for _ in range(60):
                response = await client.call_tool("get_trace", {"trace_id": "a" * 32})
                assert "rate_limited" not in str(response)
            response = await client.call_tool("get_trace", {"trace_id": "a" * 32})
            assert "rate_limited" in str(response)
    finally:
        auth_identity.reset(reset)
    reset = auth_identity.set("token-two")
    try:
        async with Client(server) as client:
            response = await client.call_tool("get_trace", {"trace_id": "a" * 32})
            assert "rate_limited" not in str(response)
    finally:
        auth_identity.reset(reset)


@pytest.mark.asyncio
async def test_owner_authorized_cap_covers_documented_24_by_5_estimate():
    budget = SpendBudget(20.0)
    request = CompletionRequest(messages=[Message(role="user", content="x" * 20000)], tools=[])
    for prices in [{"input": 3.0, "output": 15.0}, {"input": 2.0, "output": 10.0}]:
        raw = ScriptedProvider(
            [CompletionResponse(usage=Usage(input_tokens=20000, output_tokens=2000))] * 120
        )
        priced = PricedProvider(raw, "test", prices, budget)
        for _ in range(24 * 5):
            await priced.complete(request, max_cost_usd=0.5)
    assert budget.actual_usd == pytest.approx(18.0)
    assert budget.reserved_usd == pytest.approx(18.0)


def test_log_attributes_redact_before_json(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    ingest(
        path,
        {
            "resourceLogs": [
                {
                    "scopeLogs": [
                        {
                            "logRecords": [
                                {
                                    "timeUnixNano": "100",
                                    "body": {"stringValue": "failure"},
                                    "attributes": [
                                        {"key": "note", "value": {"stringValue": "password=x"}}
                                    ],
                                }
                            ]
                        }
                    ]
                }
            ]
        },
        "logs",
    )
    result = Tools(path).call("search_logs", {"query": "failure"})
    assert result.error is None
    assert result.items[0].attrs["note"] == "password=[REDACTED]"
