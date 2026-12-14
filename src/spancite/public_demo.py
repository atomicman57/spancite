"""Offline public demo: bundled replay only, no model calls and no URL fetches."""

import asyncio
import json
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from html import escape
from pathlib import Path
from typing import Any

from spancite.agent.loop import investigate
from spancite.agent.report import Report
from spancite.evals.scenario import Scenario
from spancite.providers.replay import ReplayProvider
from spancite.store.db import initialize
from spancite.store.ingest import ingest
from spancite.tools.registry import Tools

REPOSITORY = "https://github.com/atomicman57/spancite"
SCENARIO_DIR = Path("scenarios") / "hookrelay-429-storm"

_STYLE = """
:root { color-scheme: light dark; }
body { margin: 0; background: Canvas; color: CanvasText;
  font: 16px/1.5 system-ui, sans-serif; }
main { max-width: 44rem; margin: 0 auto; padding: 1.25rem 1.25rem 3rem; }
.banner { display: inline-block; margin: 0; padding: 0.15rem 0.6rem;
  border: 1px solid; border-radius: 999px; font-size: 0.85rem; }
h1 { font-size: 1.7rem; line-height: 1.2; margin: 0.8rem 0 0.4rem; }
h2 { font-size: 1.05rem; margin: 1.4rem 0 0.3rem; }
a { color: inherit; }
.card { margin-top: 1rem; padding-top: 0.2rem; border-top: 1px solid; }
.quote { white-space: pre-wrap; overflow-wrap: anywhere;
  font-family: ui-monospace, monospace; font-size: 0.85rem; }
""".strip()


@dataclass(frozen=True, slots=True)
class DemoView:
    scenario_id: str
    title: str
    start_ns: int
    end_ns: int
    report: Report

    def public_dict(self) -> dict[str, Any]:
        return {
            "mode": "offline-demo",
            "scenario_id": self.scenario_id,
            "repository": REPOSITORY,
            "transcript": "scripted-oracle",
            "provider": "replay",
            "note": demo_note(self.scenario_id),
            "incident": {
                "title": self.title,
                "start_ns": self.start_ns,
                "end_ns": self.end_ns,
                "start_utc": utc_iso(self.start_ns),
                "end_utc": utc_iso(self.end_ns),
            },
            "report": self.report.model_dump(mode="json"),
        }


def demo_note(scenario_id: str) -> str:
    return (
        f"Offline replay of the bundled {scenario_id} sample. "
        "The transcript is a scripted oracle, not a recorded model prediction. "
        "No model key is used and this service does not call a paid API or fetch URLs. "
        "This is a hosted demo, not a production deployment."
    )


def utc_iso(ns: int) -> str:
    seconds, rem = divmod(int(ns), 1_000_000_000)
    when = datetime.fromtimestamp(seconds, UTC)
    return when.strftime("%Y-%m-%dT%H:%M:%S") + f".{rem:09d}Z"


def locate_scenario(roots: Sequence[Path]) -> Path:
    seen: set[Path] = set()
    for root in roots:
        for parent in (root, *root.parents):
            if parent in seen:
                continue
            seen.add(parent)
            candidate = parent / SCENARIO_DIR
            if (candidate / "incident.json").is_file() and (candidate / "cassettes").is_dir():
                return candidate
    raise FileNotFoundError("bundled hookrelay-429-storm scenario is not available")


def bundled_scenario() -> Path:
    return locate_scenario((Path(__file__).resolve(), Path.cwd().resolve()))


def ingest_scenario(database: Path, scenario: Scenario) -> None:
    initialize(database)
    for payload in scenario.payloads:
        signal = "traces" if "resourceSpans" in payload else "logs"
        ingest(database, payload, signal)


async def build_demo(database: Path) -> DemoView:
    scenario = Scenario(bundled_scenario())
    await asyncio.to_thread(ingest_scenario, database, scenario)
    result = await investigate(
        scenario.incident,
        Tools(database),
        ReplayProvider(scenario.path / "cassettes"),
        scenario.truth.budgets,
        time.monotonic,
    )
    incident = scenario.incident
    return DemoView(
        scenario_id=scenario.truth.id,
        title=incident.title,
        start_ns=incident.start,
        end_ns=incident.end,
        report=result.report,
    )


def dump_demo(view: DemoView) -> str:
    return json.dumps(view.public_dict(), indent=2, sort_keys=True) + "\n"


def render_demo_page(view: DemoView) -> str:
    lines = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta name="referrer" content="no-referrer">',
        (
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
            "style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">"
        ),
        "<title>SpanCite offline demo</title>",
        "<style>",
        _STYLE,
        "</style>",
        "</head>",
        "<body>",
        "<main>",
        ('<p class="banner">Offline demo · scripted replay · not a production deployment</p>'),
        "<h1>SpanCite</h1>",
        f"<p>{escape(demo_note(view.scenario_id))}</p>",
        (
            f'<p><a href="{REPOSITORY}">Source repository</a>'
            ' · <a href="demo.json">Report JSON</a></p>'
        ),
        "<h2>Sample</h2>",
        f"<p>Scenario: {escape(view.scenario_id)}</p>",
        f"<p>Incident: {escape(view.title)}</p>",
        (f"<p>Window: {escape(utc_iso(view.start_ns))} to {escape(utc_iso(view.end_ns))}</p>"),
        f"<p>Report status: {escape(view.report.status)}</p>",
        (
            "<p>Report status is the verifier outcome for this scripted replay, "
            "not a production reliability measurement. Grounding checks that retained "
            "claims quote evidence from this run. It does not prove cause.</p>"
        ),
        "<h2>Summary</h2>",
        f"<p>{escape(view.report.summary)}</p>",
        "<h2>Impact</h2>",
        f"<p>{escape(view.report.impact)}</p>",
        "<h2>Hypotheses</h2>",
    ]
    for hypothesis in view.report.hypotheses:
        lines.append('<section class="card">')
        lines.append(f"<h2>{escape(hypothesis.statement)}</h2>")
        lines.append(
            "<p>"
            f"{escape(hypothesis.verdict)}, {escape(hypothesis.confidence)}"
            f" · {escape(hypothesis.category.value)}"
            "</p>"
        )
        if hypothesis.entities:
            lines.append(f"<p>Entities: {escape(', '.join(hypothesis.entities))}</p>")
        for claim in hypothesis.claims:
            refs = ", ".join(ref.ref for ref in claim.evidence)
            lines.append(f"<p>{escape(claim.text)}</p>")
            lines.append(f"<p>Evidence: {escape(refs)}</p>")
            lines.append(f'<pre class="quote">{escape(claim.quote)}</pre>')
        lines.append("</section>")
    if view.report.not_investigated:
        lines.append("<h2>Not investigated</h2>")
        for item in view.report.not_investigated:
            lines.append(f"<p>{escape(item)}</p>")
    lines.extend(["</main>", "</body>", "</html>", ""])
    return "\n".join(lines)
