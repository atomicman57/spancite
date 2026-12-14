import json
from datetime import date
from pathlib import Path

from spancite.agent.prompt import prompt_hash


def check_fresh(reports: Path, exception: Path | None, today: date) -> str:
    current = prompt_hash()
    for path in sorted(reports.glob("*.json"), reverse=True):
        report = json.loads(path.read_text())
        if (
            report.get("source") == "live"
            and report.get("prompt_hash") == current
            and report.get("complete") is True
        ):
            return "fresh live report: " + path.name
    if exception and exception.exists():
        waiver = json.loads(exception.read_text())
        if (
            waiver.get("prompt_hash") == current
            and waiver.get("reason")
            and today <= date.fromisoformat(waiver["expires"])
        ):
            return "eval-skip: " + str(waiver["reason"])
    raise ValueError("no current live report; an explicit, dated eval-skip exception is required")
