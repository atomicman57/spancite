from typing import Any


def offline_gate(actual: dict[str, Any], baseline: dict[str, Any]) -> None:
    if actual != baseline:
        raise ValueError("offline baseline changed; inspect eval diff and consciously re-record")
    if not actual["total"] or actual["passed"] != actual["total"]:
        raise ValueError("offline regression failure")
