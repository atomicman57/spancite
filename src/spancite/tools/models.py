from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Evidence(StrictModel):
    kind: Literal["trace", "span", "log", "deploy", "spike"]
    id: str
    text: str
    ts_ns: int
    service: str
    origin: Literal["structured", "free_text"]
    attrs: dict[str, Any] = Field(default_factory=dict)
    source_refs: list[str] = Field(default_factory=list)

    @property
    def ref(self) -> str:
        return f"{self.kind}:{self.id}"


class Result(StrictModel):
    report: dict[str, Any] | None = None
    verification: dict[str, Any] | None = None
    items: list[Evidence] = Field(default_factory=list)
    total_matched: int = 0
    truncated: bool = False
    error: str | None = None
    hint: str = ""
    already_retrieved: bool = False


class Window(StrictModel):
    start: int = Field(ge=0)
    end: int = Field(ge=0)

    @model_validator(mode="after")
    def valid_window(self) -> "Window":
        if not 0 < self.end - self.start <= 86400 * 10**9:
            raise ValueError("window must be positive and at most 24 hours")
        return self


class SearchLogs(StrictModel):
    query: str = Field(min_length=3, max_length=200)
    service: str | None = None
    min_severity: int = Field(default=0, ge=0, le=24)
    trace_id: str | None = Field(default=None, pattern="^[a-f0-9]{32}$")
    start: int = Field(default=0, ge=0)
    end: int = Field(default=2**63 - 1, ge=0)
    limit: int = Field(default=20, ge=1, le=50)


class GetTrace(StrictModel):
    trace_id: str = Field(pattern="^[a-f0-9]{32}$")


class Spikes(Window):
    service: str | None = None
    bucket_seconds: int = Field(default=60, ge=10, le=3600)
    min_count: int = Field(default=2, ge=1)
    limit: int = Field(default=10, ge=1, le=10)


class Deploys(StrictModel):
    around: int = Field(ge=0)
    window_minutes: int = Field(default=30, ge=1, le=120)
    service: str | None = None


class IncidentReport(StrictModel):
    incident_id: str = Field(min_length=1, max_length=100)
