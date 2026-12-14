import asyncio
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from test_agent import example_report, submit

from spancite.agent.briefing import briefing
from spancite.agent.budget import Limits
from spancite.agent.ledger import EvidenceLedger
from spancite.agent.loop import investigate
from spancite.agent.report import Incident, empty_report
from spancite.agent.verify import verify
from spancite.api.app import create_app
from spancite.config import Settings
from spancite.evals.live import run_live
from spancite.http_security import BearerMiddleware
from spancite.providers.base import CompletionRequest, CompletionResponse
from spancite.providers.pricing import PricedProvider, SpendBudget, SpendCapExceeded
from spancite.providers.scripted import ScriptedProvider
from spancite.store.db import connection, initialize
from spancite.tools.models import Evidence, Result
from spancite.tools.registry import Tools


@pytest.mark.parametrize("value", ["nan", "inf", "1e400"])
@pytest.mark.parametrize("field", ["MAX_COST_USD", "DAILY_MAX_COST_USD"])
def test_nonfinite_env_caps(monkeypatch, field, value):
    monkeypatch.setenv("SPANCITE_" + field, value)
    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.parametrize("value", ["nan", "inf", "1e400"])
def test_nonfinite_cli_caps(value, tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY")}
    result = subprocess.run(
        [
            sys.executable,
            "tools/live_eval.py",
            "--max-usd",
            value,
            "--output",
            str(tmp_path / "out"),
        ],
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "finite" in result.stderr
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("1e400")])
def test_nonfinite_direct_caps(value, tmp_path):
    with pytest.raises(ValueError, match="finite"):
        SpendBudget(value)
    with pytest.raises(ValueError, match="finite"):
        asyncio.run(run_live(Path("scenarios"), tmp_path, max_usd=value))


@pytest.mark.parametrize(
    "origin,current_origin",
    [
        ("free_text", "free_text"),
        ("structured", "free_text"),
        ("free_text", "structured"),
        ("structured", "structured"),
    ],
)
def test_short_quote_requires_structured_origin(origin, current_origin):
    item = Evidence(kind="log", id="one", text="x", ts_ns=1, service="svc", origin=origin)
    ledger = EvidenceLedger()
    ledger.add(Result(items=[item]))
    checked = verify(
        example_report(item.ref, "x"),
        ledger,
        lambda _: item.model_copy(update={"origin": current_origin}),
        0,
        2,
    )
    assert checked.invalid == (0 if origin == current_origin == "structured" else 1)


def test_daily_budget_persists_and_settles_dispatch_day(tmp_path):
    path = tmp_path / "db"
    today = [date(2026, 12, 14)]

    def budget():
        return SpendBudget(1.0, daily=True, database=path, today=lambda: today[0])

    first = budget()
    old_day = first.reserve(0.8)
    restarted = budget()
    with pytest.raises(SpendCapExceeded):
        restarted.reserve(0.3)
    today[0] = date(2026, 12, 15)
    restarted.reserve(0.7)
    first.settle(0.8, 0.2, old_day)
    assert budget().reserved_usd == 0.7
    with connection(path) as db:
        rows = db.execute("SELECT * FROM daily_spend ORDER BY day").fetchall()
    assert tuple(rows[0]) == ("2026-12-14", pytest.approx(0.2), pytest.approx(0.2))
    assert tuple(rows[1]) == ("2026-12-15", 0.7, 0.0)
    today[0] = date(2026, 12, 14)
    assert budget().actual_usd == 0.2
    with pytest.raises(SpendCapExceeded):
        budget().reserve(0.9)


def test_daily_budget_atomic_across_instances(tmp_path):
    path = tmp_path / "db"
    budgets = [SpendBudget(1.0, daily=True, database=path) for _ in range(20)]

    def reserve(budget):
        try:
            budget.reserve(0.2)
            return True
        except SpendCapExceeded:
            return False

    with ThreadPoolExecutor(max_workers=10) as pool:
        assert sum(pool.map(reserve, budgets)) == 5
    assert SpendBudget(1.0, daily=True, database=path).reserved_usd == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_buffered_body_delivered_once_then_original_receive():
    incoming = iter(
        [
            {"type": "http.request", "body": b"one", "more_body": True},
            {"type": "http.request", "body": b"two", "more_body": False},
            {"type": "http.disconnect"},
        ]
    )

    async def receive():
        return next(incoming)

    async def send(message):
        pass

    async def app(scope, receive, send):
        assert await receive() == {"type": "http.request", "body": b"onetwo", "more_body": False}
        assert await receive() == {"type": "http.disconnect"}

    await BearerMiddleware(app, "test")(
        {
            "type": "http",
            "path": "/api/incidents",
            "method": "POST",
            "headers": [(b"authorization", b"Bearer test")],
        },
        receive,
        send,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["time", "investigation", "daily", "success"])
async def test_retry_delay_bounds_and_admission(failure):
    sleeps = []

    class Transient:
        name = "test"
        calls = 0

        async def complete(self, request):
            self.calls += 1
            if self.calls == 1:
                raise httpx.HTTPStatusError(
                    "retry",
                    request=httpx.Request("POST", "https://example.test"),
                    response=httpx.Response(429, headers={"Retry-After": "999999"}),
                )
            return CompletionResponse()

    async def sleep(delay):
        sleeps.append(delay)

    raw = Transient()
    priced = PricedProvider(raw, "test", {"input": 1.0, "output": 1.0}, SpendBudget(1), sleep=sleep)
    request = CompletionRequest(messages=[], tools=[])
    upper = priced.reservation_cost(request)
    if failure == "daily":
        priced.budget = SpendBudget(upper * 1.5)
    kwargs = {"remaining_seconds": 1} if failure == "time" else {}
    if failure == "investigation":
        kwargs["max_cost_usd"] = upper
    if failure == "success":
        await priced.complete(request, **kwargs)
        assert sleeps == [30]
        assert raw.calls == 2
    else:
        with pytest.raises(TimeoutError if failure == "time" else SpendCapExceeded):
            await priced.complete(request, **kwargs)
        assert sleeps == []
        assert raw.calls == 1


@pytest.mark.parametrize("limit", [2.0, None])
def test_otlp_configurable_limit(tmp_path, monkeypatch, limit):
    import spancite.http_security as security

    monkeypatch.setattr(security, "time", SimpleNamespace(monotonic=lambda: 0.0))
    settings = Settings(
        database=tmp_path / "db", bearer_token=SecretStr("test"), otlp_requests_per_second=limit
    )
    with TestClient(create_app(settings)) as client:
        client.headers["Authorization"] = "Bearer test"
        assert [client.post("/v1/traces", json={}).status_code for _ in range(3)] == (
            [200, 200, 429] if limit else [200, 200, 200]
        )
        assert client.get("/metrics").status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize("tool_name", ["list_error_spikes", "correlate_deploys"])
async def test_briefing_error_label_and_report_partial(tmp_path, monkeypatch, tool_name):
    path = tmp_path / "db"
    initialize(path)
    original = Tools.call

    def call(self, name, args):
        return Result(error="tool_failed") if name == tool_name else original(self, name, args)

    monkeypatch.setattr(Tools, "call", call)
    tools = Tools(path)
    incident = Incident(title="test", start=0, end=10)
    partial = briefing(incident, tools)
    assert partial.error == "tool_failed"
    assert tool_name in partial.hint
    provider = ScriptedProvider([submit(empty_report("partial", "test"))])
    run = await investigate(incident, tools, provider, Limits(), lambda: 0.0)
    assert "partial_briefing: tool_failed" in run.report.not_investigated


@pytest.mark.parametrize("value,expected", [("null", None), ("2000", 2000.0)])
def test_otlp_limit_from_environment(monkeypatch, value, expected):
    monkeypatch.setenv("SPANCITE_OTLP_REQUESTS_PER_SECOND", value)
    assert Settings().otlp_requests_per_second == expected
