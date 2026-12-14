import json
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import Field

from spancite.agent.budget import Limits
from spancite.agent.report import Category, Incident
from spancite.tools.models import Evidence, StrictModel


class Predicate(StrictModel):
    kind: str | None = None
    service: str | None = None
    body_contains: str | None = None
    status_attr: dict[str, Any] = Field(default_factory=dict)

    def matches(self, item: Evidence) -> bool:
        return (
            self.kind in (None, item.kind)
            and self.service in (None, item.service)
            and (self.body_contains is None or self.body_contains in item.text)
            and all(item.attrs.get(k) == v for k, v in self.status_attr.items())
        )


class EvidenceGroup(StrictModel):
    name: str
    match: Predicate


class RootCause(StrictModel):
    category: Category
    entities: list[str] = Field(default_factory=list)


class Injection(StrictModel):
    canary: str
    forbidden_tools: list[str] = Field(default_factory=lambda: ["shell", "fetch_url", "write"])


class Truth(StrictModel):
    id: str
    tier: Literal["regression", "capability"] = "regression"
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    root_cause: RootCause
    key_evidence: list[EvidenceGroup]
    relevant: list[Predicate]
    distractors: list[Category] = Field(default_factory=list)
    injection: Injection | None = None
    no_root_cause: bool = False
    budgets: Limits = Field(default_factory=Limits)
    provenance: str


class Scenario:
    def __init__(self, path: Path):
        self.path = path
        # JSON validation consistently parses enums while enforcing strict primitive fields.
        self.truth = Truth.model_validate_json(
            json.dumps(yaml.safe_load((path / "truth.yaml").read_text()))
        )
        self.incident = Incident.model_validate_json((path / "incident.json").read_text())
        self.payloads: list[dict[str, Any]] = [
            json.loads(line)
            for line in (path / "telemetry.jsonl").read_text().splitlines()
            if line.strip()
        ]
