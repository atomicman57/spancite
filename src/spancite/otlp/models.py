from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class WireModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Span(WireModel):
    traceId: str = Field(pattern=r"^[0-9a-fA-F]{32}$")
    spanId: str = Field(pattern=r"^[0-9a-fA-F]{16}$")
    parentSpanId: str = Field(default="", pattern=r"^(?:[0-9a-fA-F]{16})?$")
    name: str = Field(max_length=8192)
    kind: int = Field(default=0, strict=True, ge=0, le=5)
    startTimeUnixNano: int = Field(ge=0)
    endTimeUnixNano: int = Field(ge=0)
    attributes: list[dict[str, Any]] = Field(default_factory=list)
    status: dict[str, Any] = Field(default_factory=dict)
    events: list[dict[str, Any]] = Field(default_factory=list)

    @model_validator(mode="after")
    def times(self) -> "Span":
        if self.endTimeUnixNano < self.startTimeUnixNano:
            raise ValueError("end precedes start")
        code = self.status.get("code", 0)
        if type(code) is not int or code not in (0, 1, 2):
            raise ValueError("status code must be an integer enum")
        if int(self.traceId, 16) == 0 or int(self.spanId, 16) == 0:
            raise ValueError("zero ids are invalid")
        return self


class Log(WireModel):
    timeUnixNano: int = Field(ge=0)
    severityNumber: int = Field(default=0, strict=True, ge=0, le=24)
    body: dict[str, Any] = Field(default_factory=dict)
    traceId: str = Field(default="", pattern=r"^(?:[0-9a-fA-F]{32})?$")
    spanId: str = Field(default="", pattern=r"^(?:[0-9a-fA-F]{16})?$")
    attributes: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("timeUnixNano", mode="before")
    @classmethod
    def integer_timestamp(cls, value: Any) -> Any:
        if isinstance(value, bool) or isinstance(value, float):
            raise ValueError("timestamp must be an integer or decimal string")
        return value
