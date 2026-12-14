import json
from typing import Any

from spancite.providers.base import (
    CompletionRequest,
    CompletionResponse,
    StopReason,
    ToolCall,
    Usage,
)
from spancite.providers.wire import tool_schemas


class OpenAIProvider:
    name = "openai"

    def __init__(
        self,
        model: str,
        *,
        client: Any = None,
        base_url: str | None = None,
        temperature: float | None = None,
    ):
        if client is None:
            from openai import AsyncOpenAI

            client = AsyncOpenAI(base_url=base_url, max_retries=0)
        self.client = client
        self.model = model
        self.temperature = temperature

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        messages: list[dict[str, Any]] = []
        for message in request.messages:
            if message.role == "assistant" and message.provider_state:
                messages.extend(message.provider_state)
                continue
            if message.role == "tool":
                messages.append(
                    {
                        "type": "function_call_output",
                        "call_id": message.call_id,
                        "output": message.content,
                    }
                )
                continue
            if message.content:
                messages.append({"role": message.role, "content": message.content})
            messages.extend(
                {
                    "type": "function_call",
                    "call_id": c.id,
                    "name": c.name,
                    "arguments": json.dumps(c.arguments),
                }
                for c in message.calls
            )
        kwargs: dict[str, Any] = {
            "model": self.model,
            "input": messages,
            "store": False,
            "include": ["reasoning.encrypted_content"],
            "max_output_tokens": request.max_output_tokens,
            "tools": [
                {
                    "type": "function",
                    "name": t["name"],
                    "description": t["description"],
                    "parameters": t["schema"],
                    "strict": True,
                }
                for t in tool_schemas(request)
            ],
        }
        if request.tool_choice:
            kwargs["tool_choice"] = {"type": "function", "name": request.tool_choice}
        if self.temperature is not None:
            kwargs["temperature"] = self.temperature
        raw = (await self.client.responses.create(**kwargs)).model_dump(exclude_none=True)
        calls = [
            ToolCall(id=b["call_id"], name=b["name"], arguments=json.loads(b["arguments"]))
            for b in raw["output"]
            if b["type"] == "function_call"
        ]
        content = [c for b in raw["output"] if b["type"] == "message" for c in b["content"]]
        refusal = any(c["type"] == "refusal" for c in content)
        reason: StopReason = "refusal" if refusal else "tool_use" if calls else "end_turn"
        if raw.get("status") == "incomplete":
            reason = "max_tokens"
        if raw.get("status") == "failed":
            reason = "error"
        usage = raw.get("usage") or {}
        return CompletionResponse(
            provider_state=raw["output"],
            calls=calls,
            text="".join(c["text"] for c in content if c["type"] == "output_text"),
            stop_reason=reason,
            usage=Usage(
                input_tokens=usage.get("input_tokens", 0),
                output_tokens=usage.get("output_tokens", 0),
                cached_input_tokens=(usage.get("input_tokens_details") or {}).get(
                    "cached_tokens", 0
                ),
            ),
        )
