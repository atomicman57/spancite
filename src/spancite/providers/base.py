from typing import Any, Literal, Protocol

from pydantic import Field

from spancite.tools.models import StrictModel


class Usage(StrictModel):
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cached_input_tokens: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0)


class ToolCall(StrictModel):
    id: str
    name: str
    arguments: dict[str, Any]


class Message(StrictModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    calls: list[ToolCall] = Field(default_factory=list)
    call_id: str = ""
    provider_state: list[dict[str, Any]] = Field(default_factory=list)


class CompletionRequest(StrictModel):
    messages: list[Message]
    tools: list[dict[str, Any]]
    tool_choice: str | None = None
    max_output_tokens: int = Field(default=2048, ge=1)


StopReason = Literal["end_turn", "tool_use", "max_tokens", "refusal", "error"]


class CompletionResponse(StrictModel):
    provider_state: list[dict[str, Any]] = Field(default_factory=list)
    calls: list[ToolCall] = Field(default_factory=list)
    text: str = ""
    usage: Usage = Field(default_factory=Usage)
    stop_reason: StopReason = "tool_use"


class Provider(Protocol):
    @property
    def name(self) -> str: ...

    async def complete(self, request: CompletionRequest) -> CompletionResponse: ...
