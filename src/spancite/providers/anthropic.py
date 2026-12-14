from typing import Any

from spancite.providers.base import (
    CompletionRequest,
    CompletionResponse,
    StopReason,
    ToolCall,
    Usage,
)
from spancite.providers.wire import tool_schemas


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, model: str, *, client: Any = None, temperature: float | None = None):
        if client is None:
            from anthropic import AsyncAnthropic

            client = AsyncAnthropic(max_retries=0)
        self.client = client
        self.model = model
        self.temperature = temperature

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        messages: list[dict[str, Any]] = []
        content: list[dict[str, Any]]
        system = "\n".join(m.content for m in request.messages if m.role == "system")
        for message in request.messages:
            if message.role == "system":
                continue
            if message.role == "tool":
                content = [
                    {
                        "type": "tool_result",
                        "tool_use_id": message.call_id,
                        "content": message.content,
                    }
                ]
                role = "user"
            else:
                role = message.role
                content = [{"type": "text", "text": message.content}] if message.content else []
                content.extend(
                    {"type": "tool_use", "id": call.id, "name": call.name, "input": call.arguments}
                    for call in message.calls
                )
            messages.append({"role": role, "content": content})
        kwargs: dict[str, Any] = {
            "model": self.model,
            "system": system,
            "messages": messages,
            "max_tokens": request.max_output_tokens,
            "tools": [
                {
                    "name": t["name"],
                    "description": t["description"],
                    "input_schema": t["schema"],
                    "strict": True,
                }
                for t in tool_schemas(request)
            ],
        }
        if request.tool_choice:
            kwargs["tool_choice"] = {"type": "tool", "name": request.tool_choice}
        if self.temperature is not None:
            kwargs["temperature"] = self.temperature
        raw = (await self.client.messages.create(**kwargs)).model_dump()
        calls = [
            ToolCall(id=b["id"], name=b["name"], arguments=b["input"])
            for b in raw["content"]
            if b["type"] == "tool_use"
        ]
        text = "".join(b["text"] for b in raw["content"] if b["type"] == "text")
        raw_reason = raw.get("stop_reason", "end_turn")
        reason: StopReason = "end_turn"
        if raw_reason in ("refusal", "max_tokens", "tool_use"):
            reason = raw_reason
        usage = raw["usage"]
        return CompletionResponse(
            calls=calls,
            text=text,
            stop_reason=reason,
            usage=Usage(
                input_tokens=(
                    usage["input_tokens"]
                    + (usage.get("cache_read_input_tokens", 0) or 0)
                    + (usage.get("cache_creation_input_tokens", 0) or 0)
                ),
                output_tokens=usage["output_tokens"],
                cached_input_tokens=usage.get("cache_read_input_tokens", 0) or 0,
            ),
        )
