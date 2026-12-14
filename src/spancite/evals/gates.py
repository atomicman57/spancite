from typing import Any


def offline_gate(actual: dict[str, Any], baseline: dict[str, Any]) -> None:
    if actual != baseline:
        raise ValueError("offline baseline changed; inspect eval diff and consciously re-record")
    if not actual["total"] or actual["passed"] != actual["total"]:
        raise ValueError("offline regression failure")


def baseline_ceiling(
    report: dict[str, Any], maximum_pass_rate: float = 0.25, *, minimum_passed: int = 0
) -> None:
    if (
        not report["total"]
        or report["passed"] < minimum_passed
        or report["passed"] / report["total"] > maximum_pass_rate
    ):
        raise ValueError("negative baseline scored above allowed pass rate")
