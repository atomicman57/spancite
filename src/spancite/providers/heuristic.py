from spancite.agent.report import Category, Claim, EvidenceRef, Hypothesis, Report
from spancite.tools.models import Evidence


def heuristic(items: list[Evidence]) -> Report:
    # A deliberately simple floor: nearest observed deployment wins over a spike.
    deploy = next((x for x in reversed(items) if x.kind == "deploy"), None)
    spike = next((x for x in items if x.kind == "spike"), None)
    item = deploy or spike
    category = Category.deploy_regression if deploy else Category.downstream_failure
    claims = (
        []
        if item is None
        else [
            Claim(
                text="Observed signal",
                quote=item.text,
                evidence=[EvidenceRef(kind=item.kind, id=item.id)],
            )
        ]
    )
    return Report(
        summary="Heuristic baseline",
        impact="Unknown",
        status="complete",
        hypotheses=[
            Hypothesis(
                id="heuristic",
                category=category if item else Category.unknown,
                statement="Nearest deploy or largest spike",
                verdict="supported" if item else "inconclusive",
                confidence="low",
                claims=claims,
            )
        ],
    )
