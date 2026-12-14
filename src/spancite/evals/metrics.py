import math
from typing import Any


def percentile(values: list[float], p: float) -> float:
    return sorted(values)[max(0, math.ceil(len(values) * p) - 1)] if values else 0.0


def reliability(trials: list[dict[str, Any]]) -> dict[str, float]:
    if not trials:
        return {"pass_at_k": 0.0, "pass_power_k": 0.0}
    groups: dict[str, list[bool]] = {}
    for trial in trials:
        groups.setdefault(trial["scenario"], []).append(trial["grades"]["passed"])
    return {
        "pass_at_k": sum(any(x) for x in groups.values()) / len(groups),
        "pass_power_k": sum(all(x) for x in groups.values()) / len(groups),
    }
