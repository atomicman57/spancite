from spancite.agent.guard import inert
from spancite.agent.report import Report


def markdown(report: Report) -> str:
    lines = [
        "# Incident report",
        "",
        inert(report.summary),
        "",
        f"Status: {report.status}",
        "",
        inert(report.impact),
    ]
    for hypothesis in report.hypotheses:
        lines.extend(
            [
                "",
                f"## {inert(hypothesis.statement)}",
                "",
                f"{hypothesis.verdict}, {hypothesis.confidence}",
            ]
        )
        for claim in hypothesis.claims:
            refs = ", ".join(inert(r.ref) for r in claim.evidence)
            lines.extend(["", inert(claim.text), f"Evidence: {refs}", inert(claim.quote)])
    lines.extend(["", "## Not investigated", *[inert(x) for x in report.not_investigated]])
    return "\n".join(lines) + "\n"
