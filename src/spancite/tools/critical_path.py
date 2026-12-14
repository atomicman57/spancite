from collections.abc import Mapping, Sequence
from typing import Any


def critical_path(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """Longest parent chain weighted by exclusive time. Missing parents become roots."""
    nodes = {row["span_id"]: row for row in rows}
    children: dict[str, list[str]] = {key: [] for key in nodes}
    for key, row in nodes.items():
        if row["parent_span_id"] in nodes and row["parent_span_id"] != key:
            children[row["parent_span_id"]].append(key)

    def longest(key: str, visiting: frozenset[str]) -> tuple[int, list[str]]:
        if key in visiting:
            return 0, []
        row = nodes[key]
        intervals = sorted(
            (max(row["start_ns"], nodes[c]["start_ns"]), min(row["end_ns"], nodes[c]["end_ns"]))
            for c in children[key]
        )
        covered = 0
        last = row["start_ns"]
        for start, end in intervals:
            covered += max(0, end - max(last, start))
            last = max(last, end)
        exclusive = max(0, row["end_ns"] - row["start_ns"] - covered)
        best = max(
            (longest(c, visiting | {key}) for c in sorted(children[key])),
            default=(0, []),
            key=lambda pair: pair[0],
        )
        return exclusive + best[0], [key, *best[1]]

    roots = sorted(k for k, row in nodes.items() if row["parent_span_id"] not in nodes)
    return max(
        (longest(k, frozenset()) for k in roots or sorted(nodes)),
        default=(0, []),
        key=lambda pair: pair[0],
    )[1]
