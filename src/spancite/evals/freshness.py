import json
import math
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import yaml

from spancite.agent.prompt import prompt_hash


def fresh_report(
    report: dict[str, Any],
    today: date,
    max_age_days: int,
    thresholds: dict[str, Any],
    scenarios: set[str],
) -> bool:
    from spancite.evals.live import live_gate

    try:
        if (
            report.get("source") != "live"
            or report.get("prompt_hash") != prompt_hash(report["model"])
            or report.get("complete") is not True
            or report.get("gate") != "passed measured live thresholds"
            or not (report.get("run_id") or report.get("artifact_digest"))
            or not isinstance(report.get("artifact_url"), str)
            or not report["artifact_url"].startswith("https://")
            or type(report["k"]) is not int
            or report["k"] < 5
            or not 0 <= (today - date.fromisoformat(report["date"])).days <= max_age_days
            or thresholds.get("status") != "measured"
            or not thresholds.get("floors")
            or not thresholds.get("ceilings")
        ):
            return False
        metrics = report["metrics"]
        if any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in metrics.values()):
            return False
        if live_gate(report, thresholds) != "passed measured live thresholds":
            return False
        trials = report["trials"]
        if {t["scenario"] for t in trials} != scenarios or not scenarios:
            return False
        for scenario in scenarios:
            indexes = [t["trial"] for t in trials if t["scenario"] == scenario]
            if sorted(indexes) != list(range(report["k"])):
                return False
        return True
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def check_fresh(
    reports: Path,
    exception: Path | None,
    today: date,
    *,
    max_age_days: int = 14,
    thresholds_path: Path = Path("evals/thresholds.yaml"),
    scenarios_root: Path = Path("scenarios"),
) -> str:
    if max_age_days < 0:
        raise ValueError("max report age must be nonnegative")
    thresholds = yaml.safe_load(thresholds_path.read_text())
    scenarios = {yaml.safe_load(p.read_text())["id"] for p in scenarios_root.glob("*/truth.yaml")}
    for path in sorted(reports.glob("*.json"), reverse=True):
        try:
            report = json.loads(path.read_text())
            if isinstance(report, dict) and fresh_report(
                report, today, max_age_days, thresholds, scenarios
            ):
                return (
                    "fresh live report: "
                    + path.name
                    + " artifact_url="
                    + str(report["artifact_url"])
                )
        except (ValueError, TypeError):
            continue
    if exception and exception.exists():
        try:
            waiver = json.loads(exception.read_text())
            if (
                waiver.get("prompt_hash") == prompt_hash()
                and isinstance(waiver.get("reason"), str)
                and waiver["reason"].strip()
                and today <= date.fromisoformat(waiver["expires"]) <= today + timedelta(days=30)
            ):
                return "eval-skip: " + str(waiver["reason"])
        except (KeyError, ValueError, TypeError, AttributeError):
            pass
    raise ValueError("no current live report; an explicit, dated eval-skip exception is required")
