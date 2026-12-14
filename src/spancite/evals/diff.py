from typing import Any


def diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    flips = {
        key: {"before": before["scenarios"].get(key, {}).get("passed"), "after": value["passed"]}
        for key, value in after["scenarios"].items()
        if before["scenarios"].get(key, {}).get("passed") != value["passed"]
    }
    return {
        "passed_delta": after["passed"] - before["passed"],
        "flips": flips,
        "cost_delta": after["cost_usd"] - before["cost_usd"],
    }
