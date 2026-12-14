import pytest
from test_ingest import payload

from spancite.agent.budget import Limits
from spancite.agent.ledger import EvidenceLedger
from spancite.agent.loop import investigate
from spancite.agent.report import Category, Claim, EvidenceRef, Hypothesis, Incident, Report
from spancite.agent.verify import verify
from spancite.providers.base import CompletionResponse, ToolCall, Usage
from spancite.providers.scripted import ScriptedProvider
from spancite.store.db import initialize
from spancite.store.ingest import ingest
from spancite.tools.models import Evidence, Result
from spancite.tools.registry import Tools


def example_report(ref="span:" + "a" * 32 + "/" + "b" * 16, quote="delivery"):
    kind, ident = ref.split(":", 1)
    return Report(
        summary="receiver failed",
        impact="delays",
        status="complete",
        hypotheses=[
            Hypothesis(
                id="cause",
                category=Category.downstream_failure,
                statement="receiver failed",
                verdict="supported",
                confidence="medium",
                claims=[
                    Claim(
                        text="delivery failed",
                        evidence=[EvidenceRef(kind=kind, id=ident)],
                        quote=quote,
                    )
                ],
            )
        ],
    )


def submit(report):
    return CompletionResponse(
        calls=[
            ToolCall(id="submit", name="submit_report", arguments=report.model_dump(mode="json"))
        ]
    )


@pytest.mark.parametrize(
    "condition,invalid",
    [
        ("valid", 0),
        ("unretrieved", 1),
        ("absent", 1),
        ("scope", 1),
        ("quote", 1),
        ("emptyquote", 1),
    ],
)
def test_verification_conditions(condition, invalid):
    item = Evidence(
        kind="log",
        id="one",
        text="Observed   failure",
        ts_ns=100,
        service="relay",
        origin="free_text",
    )
    ledger = EvidenceLedger()
    if condition != "unretrieved":
        ledger.add(Result(items=[item]))
    report = example_report("log:one", " observed FAILURE ")
    if condition == "quote":
        report.hypotheses[0].claims[0].quote = "invented"
    if condition == "emptyquote":
        report.hypotheses[0].claims[0].quote = " "
    result = verify(
        report,
        ledger,
        lambda _: None if condition == "absent" else item,
        200 if condition == "scope" else 0,
        300,
    )
    assert result.invalid == invalid
    assert result.valid_rate == 1 - invalid
    assert result.report.hypotheses[0].verdict == ("inconclusive" if invalid else "supported")
    assert report.status == "complete"


def test_no_claims_and_ruled_out():
    report = example_report()
    report.hypotheses[0].claims = []
    report.hypotheses[0].verdict = "ruled_out"
    v = verify(report, EvidenceLedger(), lambda _: None, 0, 100)
    assert v.valid_rate == 1
    assert v.report.hypotheses[0].verdict == "ruled_out"


@pytest.mark.asyncio
async def test_retrieved_report_and_cache(tmp_path):
    path = tmp_path / "agent.db"
    initialize(path)
    ingest(path, payload(), "traces")
    call = ToolCall(id="get", name="get_trace", arguments={"trace_id": "a" * 32})
    provider = ScriptedProvider(
        [
            CompletionResponse(calls=[call]),
            CompletionResponse(calls=[call]),
            submit(example_report()),
        ]
    )
    run = await investigate(
        Incident(title="failure", start=0, end=1000), Tools(path), provider, Limits(), lambda: 0.0
    )
    assert run.report.status == "complete"
    assert run.raw.invalid == 0
    assert "already_retrieved&quot;:true" in provider.requests[-1].messages[-1].content


@pytest.mark.asyncio
async def test_one_repair_then_drop(tmp_path):
    path = tmp_path / "agent.db"
    initialize(path)
    ingest(path, payload(), "traces")
    provider = ScriptedProvider(
        [submit(example_report()), submit(example_report()), submit(example_report())]
    )
    run = await investigate(
        Incident(title="failure", start=0, end=1000), Tools(path), provider, Limits(), lambda: 0.0
    )
    assert len(provider.requests) == 2
    assert run.report.status == "partial"
    assert run.raw.invalid == 1
    assert run.report.hypotheses[0].claims == []


@pytest.mark.parametrize(
    "usage,limits,expected",
    [
        (Usage(input_tokens=2), Limits(max_input_tokens=1), "input_tokens"),
        (Usage(output_tokens=2), Limits(max_output_tokens=1), "output_tokens"),
        (Usage(cost_usd=1.0), Limits(), "cost"),
        (Usage(), Limits(max_steps=1), "max_steps"),
    ],
)
@pytest.mark.asyncio
async def test_budget_paths(tmp_path, usage, limits, expected):
    path = tmp_path / "agent.db"
    initialize(path)
    provider = ScriptedProvider(
        [CompletionResponse(calls=[ToolCall(id="x", name="unknown", arguments={})], usage=usage)]
        * 5
    )
    run = await investigate(
        Incident(title="x", start=0, end=1000), Tools(path), provider, limits, lambda: 0.0
    )
    assert run.report.status == "budget_exhausted"
    assert run.outcome == expected


@pytest.mark.parametrize("reason", ["refusal", "error", "end_turn"])
@pytest.mark.asyncio
async def test_provider_outcomes(tmp_path, reason):
    path = tmp_path / "agent.db"
    initialize(path)
    provider = ScriptedProvider([CompletionResponse(stop_reason=reason)] * 2)
    run = await investigate(
        Incident(title="x", start=0, end=1000), Tools(path), provider, Limits(), lambda: 0.0
    )
    assert run.report.status in ("failed", "partial")


@pytest.mark.asyncio
async def test_wall_clock_budget(tmp_path):
    path = tmp_path / "agent.db"
    initialize(path)
    times = iter([0.0, 121.0])
    run = await investigate(
        Incident(title="x", start=0, end=1000),
        Tools(path),
        ScriptedProvider([]),
        Limits(),
        lambda: next(times),
    )
    assert run.outcome == "wall_clock"


@pytest.mark.asyncio
async def test_parallel_duplicate_calls_are_cached_once(tmp_path, monkeypatch):
    path = tmp_path / "cache.db"
    initialize(path)
    ingest(path, payload(), "traces")
    tools = Tools(path)
    actual = tools.call
    count = 0

    def counted(name, args):
        nonlocal count
        if name == "get_trace":
            count += 1
        return actual(name, args)

    monkeypatch.setattr(tools, "call", counted)
    calls = [
        ToolCall(id=str(i), name="get_trace", arguments={"trace_id": "a" * 32}) for i in range(4)
    ]
    run = await investigate(
        Incident(title="x", start=0, end=1000),
        tools,
        ScriptedProvider([CompletionResponse(calls=calls), submit(example_report())]),
        Limits(),
        lambda: 0.0,
    )
    assert run.report.status == "complete"
    assert count == 1


@pytest.mark.asyncio
async def test_mixed_terminal_calls_do_not_execute_reads(tmp_path):
    path = tmp_path / "mixed.db"
    initialize(path)
    reply = submit(example_report())
    reply.calls.append(ToolCall(id="read", name="get_trace", arguments={"trace_id": "a" * 32}))
    run = await investigate(
        Incident(title="x", start=0, end=1000),
        Tools(path),
        ScriptedProvider([reply]),
        Limits(),
        lambda: 0.0,
    )
    assert run.outcome == "mixed_terminal_calls"
    assert not run.ledger.items


@pytest.mark.asyncio
async def test_tool_call_limit_prevents_dispatch(tmp_path):
    path = tmp_path / "limit.db"
    initialize(path)
    reply = CompletionResponse(
        calls=[ToolCall(id=str(i), name="unknown", arguments={}) for i in range(5)]
    )
    run = await investigate(
        Incident(title="x", start=0, end=1000),
        Tools(path),
        ScriptedProvider([reply]),
        Limits(),
        lambda: 0.0,
    )
    assert run.outcome == "tool_call_limit"
    assert not any(s["kind"] == "tool" for s in run.steps)
