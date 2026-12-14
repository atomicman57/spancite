from datetime import date
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from test_agent import example_report, submit
from test_ingest import payload

from spancite.agent.briefing import briefing
from spancite.agent.budget import Limits
from spancite.agent.ledger import EvidenceLedger
from spancite.agent.loop import investigate
from spancite.agent.report import Incident, empty_report
from spancite.agent.verify import verify
from spancite.api.app import create_app
from spancite.config import Settings
from spancite.evals.gates import baseline_ceiling
from spancite.evals.runner import trial
from spancite.evals.scenario import Scenario
from spancite.mcp_server import create_server, http_app
from spancite.providers.base import CompletionRequest, CompletionResponse, Message, Usage
from spancite.providers.pricing import PricedProvider, SpendBudget, SpendCapExceeded
from spancite.providers.scripted import ScriptedProvider
from spancite.store.db import connection, initialize
from spancite.store.ingest import ingest
from spancite.tools.models import Evidence, Result
from spancite.tools.registry import Tools


def test_ingest_five_rps_per_signal_preserves_interactive_bucket(tmp_path, monkeypatch):
    import spancite.http_security as security

    now = [0.0]
    monkeypatch.setattr(security, "time", SimpleNamespace(monotonic=lambda: now[0]))
    settings = Settings(database=tmp_path / "db", bearer_token=SecretStr("test"))
    with TestClient(create_app(settings)) as client:
        client.headers["Authorization"] = "Bearer test"
        # Simulate 30 seconds, 5 rps for each signal, beyond the old 60-request burst.
        for _ in range(150):
            for signal in ("traces", "logs"):
                assert client.post(f"/v1/{signal}", json={}).status_code == 200
            now[0] += 0.2
        for _ in range(60):
            assert client.get("/metrics").status_code == 200
        assert client.get("/metrics").status_code == 429


@pytest.mark.parametrize(
    "path",
    [
        "/api/incidents",
        "/api/incidents/missing/investigate",
        "/other",
        "/v1/other",
        "/healthz",
        "/readyz",
    ],
)
def test_every_non_otlp_post_has_streamed_body_cap(tmp_path, path):
    settings = Settings(database=tmp_path / "db", bearer_token=SecretStr("test"), max_body_bytes=32)
    with TestClient(create_app(settings)) as client:
        response = client.post(
            path, headers={"Authorization": "Bearer test"}, content=iter([b"x" * 20] * 2)
        )
        assert response.status_code == 413


def test_mcp_http_body_cap(tmp_path):
    server = create_server(tmp_path / "db")
    with TestClient(http_app(server, "test")) as client:
        assert (
            client.post(
                "/mcp",
                headers={"Authorization": "Bearer test"},
                content=b"x" * (4 * 1024 * 1024 + 1),
            ).status_code
            == 413
        )


def test_otlp_keeps_body_cap(tmp_path):
    settings = Settings(database=tmp_path / "db", bearer_token=SecretStr("test"), max_body_bytes=32)
    with TestClient(create_app(settings)) as client:
        for signal in ("traces", "logs"):
            assert (
                client.post(
                    f"/v1/{signal}",
                    headers={"Authorization": "Bearer test", "Content-Type": "application/json"},
                    content=b"x" * 33,
                ).status_code
                == 413
            )


@pytest.mark.asyncio
async def test_seventy_kb_context_is_admitted_under_defaults(tmp_path, monkeypatch):
    import spancite.agent.loop as loop

    monkeypatch.setattr(loop, "PROMPT", "x" * 70000)
    initialize(tmp_path / "db")
    raw = ScriptedProvider([submit(empty_report("partial", "insufficient evidence"))])
    priced = PricedProvider(raw, "test", {"input": 3.0, "output": 15.0}, SpendBudget(1.0))
    run = await investigate(
        Incident(title="large context", start=0, end=10),
        Tools(tmp_path / "db"),
        priced,
        Limits(),
        lambda: 0.0,
    )
    assert len(raw.requests) == 1
    request = raw.requests[0]
    assert len(request.model_dump_json().encode()) >= 70000
    assert priced.estimate_input_tokens(request) < 25000
    assert priced.estimate_cost(request) < 0.11
    assert priced.reservation_cost(request) > priced.estimate_cost(request) * 4
    assert run.outcome == "verified"


@pytest.mark.parametrize(
    "quote,current_text,invalid",
    [("v1", "v1", 0), ("v", "v1", 1), ("v1", "v12", 1), (" ", " ", 1)],
)
def test_short_quote_requires_exact_nonempty_full_text(quote, current_text, invalid):
    item = Evidence(
        kind="deploy",
        id="one",
        text="v1" if quote.strip() else " ",
        ts_ns=1,
        service="svc",
        origin="structured",
    )
    ledger = EvidenceLedger()
    ledger.add(Result(items=[item]))
    current = item.model_copy(update={"text": current_text})
    assert (
        verify(example_report("deploy:one", quote), ledger, lambda _: current, 0, 2).invalid
        == invalid
    )


def test_deploy_text_round_trips_and_can_be_quoted(tmp_path):
    initialize(tmp_path / "db")
    with connection(tmp_path / "db") as db:
        db.execute("INSERT INTO deploys VALUES ('one','svc','v1',100,'resource')")
    tools = Tools(tmp_path / "db")
    result = tools.call("correlate_deploys", {"around": 100})
    item = result.items[0]
    assert item.text == "svc deployed version v1 at 100"
    assert tools.resolve(item.ref).text == item.text
    ledger = EvidenceLedger()
    ledger.add(result)
    assert verify(example_report(item.ref, item.text), ledger, tools.resolve, 0, 200).invalid == 0


@pytest.mark.asyncio
async def test_non_oracle_can_earn_credit():
    _, scores = await trial(Scenario(Path("scenarios/synthetic-01-deploy_regression")), "heuristic")
    assert scores["passed"]
    baseline_ceiling({"total": 24, "passed": 1}, minimum_passed=1)
    with pytest.raises(ValueError):
        baseline_ceiling({"total": 24, "passed": 0}, minimum_passed=1)


def test_daily_cap_reset_and_late_refund_do_not_cross_days():
    today = [date(2026, 12, 14)]
    budget = SpendBudget(1.0, daily=True, today=lambda: today[0])
    yesterday = budget.reserve(0.8)
    with pytest.raises(SpendCapExceeded):
        budget.reserve(0.3)
    today[0] = date(2026, 12, 15)
    current = budget.reserve(0.8)
    budget.settle(0.8, 0.1, yesterday)
    assert budget.reserved_usd == 0.8
    assert budget.actual_usd == 0
    budget.settle(0.8, 0.1, current)
    assert budget.reserved_usd == pytest.approx(0.1)
    assert budget.actual_usd == 0.1


@pytest.mark.asyncio
async def test_multiple_providers_share_daily_reservations():
    today = [date(2026, 12, 14)]
    spend = SpendBudget(0.01, daily=True, today=lambda: today[0])

    class FailedProvider:
        name = "test"

        async def complete(self, request):
            raise ValueError("unknown billed usage")

    providers = [
        PricedProvider(FailedProvider(), "test", {"input": 1.0, "output": 1.0}, spend)
        for _ in range(2)
    ]
    request = CompletionRequest(messages=[], tools=[])
    with pytest.raises(ValueError, match="unknown billed"):
        await providers[0].complete(request)
    with pytest.raises(SpendCapExceeded):
        await providers[1].complete(request)
    today[0] = date(2026, 12, 15)
    with pytest.raises(ValueError, match="unknown billed"):
        await providers[1].complete(request)


def test_app_live_providers_share_configured_daily_budget(tmp_path, monkeypatch):
    import spancite.api.app as api
    import spancite.providers.openai as adapter
    from spancite.agent.loop import Investigation

    seen = []
    monkeypatch.setattr(adapter, "OpenAIProvider", lambda _: ScriptedProvider([]))

    async def fake(incident, tools, provider, limits, clock):
        seen.append(provider)
        return Investigation(
            empty_report("partial", "test"), EvidenceLedger(), Usage(), None, (), "test"
        )

    monkeypatch.setattr(api, "investigate", fake)
    settings = Settings(
        database=tmp_path / "db",
        bearer_token=SecretStr("test"),
        provider="openai",
        model="gpt-6.2-sol",
        daily_max_cost_usd=0.75,
    )
    with TestClient(create_app(settings)) as client:
        client.headers["Authorization"] = "Bearer test"
        ident = client.post("/api/incidents", json={"title": "test", "start": 0, "end": 10}).json()[
            "incident_id"
        ]
        for _ in range(2):
            response = client.post(f"/api/incidents/{ident}/investigate")
            assert response.status_code == 202
            # A GET round trip allows the scheduled background task to run.
            assert (
                client.get(f"/api/investigations/{response.json()['investigation_id']}").status_code
                == 200
            )
    assert len(seen) == 2
    assert seen[0].budget is seen[1].budget
    assert seen[0].budget.maximum_usd == 0.75
    assert seen[0].budget.daily
    assert Settings().daily_max_cost_usd == 1.0


def test_malformed_rows_preserve_good_logs_spans_and_briefing(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    ingest(path, payload(), "traces")
    ingest(path, payload(spanId="c" * 16), "traces")
    with connection(path) as db:
        db.execute("UPDATE spans SET attrs='{' WHERE span_id=?", ("b" * 16,))
        db.execute("INSERT INTO logs VALUES ('bad',100,17,'svc','failure','','','{')")
        db.execute("INSERT INTO logs VALUES ('good',101,17,'svc','failure good','','','{}')")
    tools = Tools(path)
    for result in [
        tools.call("get_trace", {"trace_id": "a" * 32}),
        tools.call("search_logs", {"query": "failure"}),
        briefing(Incident(title="test", start=0, end=1000), tools),
    ]:
        assert result.items
        assert result.error == "invalid_stored_data"
        assert result.truncated
        assert "Partial" in result.hint
    trace = tools.call("get_trace", {"trace_id": "a" * 32})
    assert [x.id for x in trace.items] == ["a" * 32 + "/" + "c" * 16]
    logs = tools.call("search_logs", {"query": "failure"})
    assert [x.id for x in logs.items] == ["good"]
    assert logs.total_matched == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "retry_after,expected",
    [
        (None, [0.5, 1.0]),
        ("3", [3.0, 3.0]),
        ("bad", [0.5, 1.0]),
        ("nan", [0.5, 1.0]),
        ("Mon, 14 Dec 2026 00:00:04 GMT", [4.0, 4.0]),
    ],
)
async def test_retry_backoff_honors_retry_after(retry_after, expected):
    sleeps = []

    async def sleep(delay):
        sleeps.append(delay)

    class Transient:
        name = "test"
        calls = 0

        async def complete(self, request):
            self.calls += 1
            if self.calls < 3:
                raise httpx.HTTPStatusError(
                    "retry",
                    request=httpx.Request("POST", "https://example.test"),
                    response=httpx.Response(
                        429, headers={} if retry_after is None else {"Retry-After": retry_after}
                    ),
                )
            return CompletionResponse(usage=Usage(input_tokens=1))

    raw = Transient()
    priced = PricedProvider(
        raw,
        "test",
        {"input": 1.0, "output": 1.0},
        SpendBudget(1.0),
        sleep=sleep,
        jitter=lambda a, b: b / 2,
        wall_time=lambda: 1797206400.0,
    )
    await priced.complete(
        CompletionRequest(messages=[Message(role="user", content="hi")], tools=[])
    )
    assert raw.calls == 3
    assert sleeps == expected
