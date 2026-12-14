from enum import StrEnum
from typing import Literal

from pydantic import Field

from spancite.tools.models import StrictModel, Window


class Category(StrEnum):
    deploy_regression = "deploy_regression"
    downstream_failure = "downstream_failure"
    rate_limiting = "rate_limiting"
    resource_contention = "resource_contention"
    worker_crash = "worker_crash"
    config_change = "config_change"
    unknown = "unknown"


class EvidenceRef(StrictModel):
    kind: Literal["trace", "span", "log", "deploy", "spike"]
    id: str = Field(min_length=1, max_length=200)

    @property
    def ref(self) -> str:
        return f"{self.kind}:{self.id}"


class Claim(StrictModel):
    text: str = Field(min_length=1, max_length=2000)
    evidence: list[EvidenceRef] = Field(min_length=1, max_length=5)
    quote: str = Field(min_length=1, max_length=2000)


class Hypothesis(StrictModel):
    id: str = Field(min_length=1, max_length=100)
    category: Category
    entities: list[str] = Field(default_factory=list, max_length=10)
    statement: str = Field(max_length=2000)
    verdict: Literal["supported", "ruled_out", "inconclusive"]
    confidence: Literal["high", "medium", "low"]
    claims: list[Claim] = Field(default_factory=list, max_length=10)


class Report(StrictModel):
    summary: str = Field(max_length=4000)
    impact: str = Field(max_length=2000)
    hypotheses: list[Hypothesis] = Field(min_length=1, max_length=3)
    timeline: list[str] = Field(default_factory=list, max_length=30)
    not_investigated: list[str] = Field(default_factory=list, max_length=20)
    status: Literal["complete", "partial", "budget_exhausted", "failed"]


class Incident(Window):
    title: str = Field(max_length=500)
    hint: str = Field(default="", max_length=2000)


def empty_report(status: Literal["partial", "budget_exhausted", "failed"], reason: str) -> Report:
    return Report(
        summary=reason,
        impact="Unknown",
        hypotheses=[
            Hypothesis(
                id="unknown",
                category=Category.unknown,
                statement="Insufficient verified evidence",
                verdict="inconclusive",
                confidence="low",
            )
        ],
        not_investigated=[reason],
        status=status,
    )
