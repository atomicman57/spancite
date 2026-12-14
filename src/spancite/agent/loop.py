import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import ValidationError

from spancite.agent.briefing import briefing as build_briefing
from spancite.agent.budget import Budget, Limits
from spancite.agent.guard import envelope, new_boundary
from spancite.agent.ledger import EvidenceLedger
from spancite.agent.prompt import PROMPT, SUBMIT
from spancite.agent.report import Incident, Report, empty_report
from spancite.agent.verify import Verification, verify
from spancite.providers.base import CompletionRequest, Message, Provider, ToolCall, Usage
from spancite.providers.pricing import PricedProvider, SpendCapExceeded, estimate_input_tokens
from spancite.telemetry import tools as tool_metric
from spancite.telemetry import tracer
from spancite.tools.models import Evidence, Result
from spancite.tools.registry import AGENT_TOOLS, Tools, specs


@dataclass(frozen=True, slots=True)
class Investigation:
    report: Report
    ledger: EvidenceLedger
    usage: Usage
    raw: Verification | None
    steps: tuple[dict[str, str], ...]
    outcome: str


async def investigate(
    incident: Incident, tools: Tools, provider: Provider, limits: Limits, clock: Callable[[], float]
) -> Investigation:
    budget = Budget(limits, clock)
    ledger = EvidenceLedger()
    messages = [Message(role="system", content=PROMPT)]
    briefing = build_briefing(incident, tools)
    ledger.add(briefing)
    boundary = new_boundary()
    messages.append(
        Message(
            role="user",
            content=json.dumps(
                {"incident": incident.model_dump(), "briefing": briefing.model_dump()}
            ),
        )
    )
    messages[-1].content = envelope(messages[-1].content, boundary, "briefing")
    cache: dict[str, Result] = {}
    steps: list[dict[str, str]] = []
    repairs = 0
    raw: Verification | None = None
    outcome = "max_steps"

    def resolve(ref: str) -> Evidence | None:
        item = ledger.items.get(ref)
        if item and item.kind == "spike":
            # Aggregates only resolve if still recomputable from the same window.
            fresh = tools.call("list_error_spikes", {"start": incident.start, "end": incident.end})
            return next((x for x in fresh.items if x.ref == ref), None)
        return tools.resolve(ref)

    def finish(report: Report) -> Investigation:
        if briefing.error or briefing.truncated:
            report.not_investigated = report.not_investigated[:19] + [
                "partial_briefing: " + (briefing.error or briefing.hint or "truncated")
            ]
            if report.status == "complete":
                report.status = "partial"
        return Investigation(report, ledger, budget.usage, raw, tuple(steps), outcome)

    locks: dict[str, asyncio.Lock] = {}

    async def execute(call: ToolCall) -> Result:
        key = json.dumps([call.name, call.arguments], sort_keys=True)
        lock = locks.setdefault(key, asyncio.Lock())
        async with lock:
            if key in cache:
                return cache[key].model_copy(update={"already_retrieved": True})
            with tracer.start_as_current_span("execute_tool " + call.name) as span:
                span.set_attribute("gen_ai.operation.name", "execute_tool")
                span.set_attribute("gen_ai.tool.name", call.name)
                span.set_attribute("gen_ai.tool.call.id", call.id)
                result = (
                    await asyncio.to_thread(tools.call, call.name, call.arguments)
                    if call.name in AGENT_TOOLS
                    else Result(error="unknown_tool")
                )
            tool_metric.labels(
                call.name if call.name in AGENT_TOOLS else "unknown", result.error or "ok"
            ).inc()
            ledger.add(result)
            cache[key] = result
            return result

    # One final submit-only turn follows step exhaustion, within the remaining resource budget.
    for step in range(limits.max_steps + 1):
        reason = budget.exhausted()
        if reason:
            outcome = reason
            return finish(empty_report("budget_exhausted", reason))
        forced = step == limits.max_steps
        request = CompletionRequest(
            messages=messages,
            tools=[*specs(), SUBMIT],
            tool_choice="submit_report" if forced else None,
            max_output_tokens=min(2048, limits.max_output_tokens - budget.usage.output_tokens),
        )
        input_bound = estimate_input_tokens(request)
        if budget.usage.input_tokens + input_bound > limits.max_input_tokens:
            outcome = "input_tokens"
            return finish(empty_report("budget_exhausted", outcome))
        if isinstance(provider, PricedProvider):
            if budget.usage.cost_usd + provider.estimate_cost(request) > limits.max_cost_usd:
                outcome = "cost"
                return finish(empty_report("budget_exhausted", outcome))
        try:
            async with asyncio.timeout(
                max(0.001, limits.wall_clock_seconds - (clock() - budget.started))
            ):
                with tracer.start_as_current_span(
                    "chat " + str(getattr(provider, "model", provider.name))
                ) as chat_span:
                    chat_span.set_attribute("gen_ai.operation.name", "chat")
                    if isinstance(provider, PricedProvider):
                        reply = await provider.complete(
                            request,
                            max_cost_usd=limits.max_cost_usd - budget.usage.cost_usd,
                            remaining_seconds=limits.wall_clock_seconds
                            - (clock() - budget.started),
                        )
                    else:
                        reply = await provider.complete(request)
        except TimeoutError:
            outcome = "wall_clock"
            return finish(empty_report("budget_exhausted", outcome))
        except SpendCapExceeded:
            outcome = "cost"
            return finish(empty_report("budget_exhausted", outcome))
        except Exception:
            outcome = "provider_error"
            return finish(empty_report("failed", outcome))
        budget.charge(reply.usage)
        steps.append({"kind": "model", "name": provider.name, "stop_reason": reply.stop_reason})
        if budget.exhausted():
            outcome = budget.exhausted() or "budget"
            return finish(empty_report("budget_exhausted", outcome))
        if reply.stop_reason in ("refusal", "error"):
            outcome = reply.stop_reason
            return finish(empty_report("failed", outcome))
        if not reply.calls:
            if forced or (
                len(messages) > 1 and messages[-1].content == "Use a tool or submit_report."
            ):
                outcome = "empty_reply"
                return finish(empty_report("partial", outcome))
            messages.append(Message(role="user", content="Use a tool or submit_report."))
            continue
        # Preserve valid provider message history, including every accepted tool call.
        if len(reply.calls) > limits.max_calls_per_step:
            outcome = "tool_call_limit"
            return finish(empty_report("budget_exhausted", outcome))
        seen_ids: set[str] = set()
        calls = []
        for call in reply.calls:
            if call.id not in seen_ids:
                calls.append(call)
                seen_ids.add(call.id)
        messages.append(
            Message(
                role="assistant",
                content=reply.text,
                calls=calls,
                provider_state=reply.provider_state,
            )
        )
        submit = next((c for c in calls if c.name == "submit_report"), None)
        if submit and len(calls) > 1:
            outcome = "mixed_terminal_calls"
            return finish(empty_report("partial", outcome))
        if submit:
            try:
                report = Report.model_validate_json(json.dumps(submit.arguments))
            except ValidationError:
                report = empty_report("partial", "malformed_report")
                outcome = "malformed_report"
                return finish(report)
            checked = verify(report, ledger, resolve, incident.start, incident.end)
            if raw is None:
                raw = checked
            if checked.errors and repairs == 0 and not forced:
                repairs += 1
                messages.append(
                    Message(
                        role="tool",
                        call_id=submit.id,
                        content=json.dumps({"repair": checked.errors}),
                    )
                )
                continue
            outcome = "verified" if not checked.errors else "partial"
            return finish(checked.report)
        if forced:
            return finish(empty_report("budget_exhausted", "max_steps"))
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(execute(c)) for c in calls]
        for call, task in zip(calls, tasks, strict=True):
            result = task.result()
            steps.append({"kind": "tool", "name": call.name, "error": result.error or ""})
            messages.append(
                Message(
                    role="tool",
                    call_id=call.id,
                    content=envelope(result.model_dump_json(), boundary),
                )
            )
    return finish(empty_report("budget_exhausted", "max_steps"))
