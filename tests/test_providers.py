import json

import httpx2
import pytest
from anthropic import AsyncAnthropic
from openai import AsyncOpenAI

from spancite.agent.prompt import SUBMIT
from spancite.providers.anthropic import AnthropicProvider
from spancite.providers.base import CompletionRequest, CompletionResponse, Message
from spancite.providers.openai import OpenAIProvider
from spancite.providers.replay import ReplayMiss, ReplayProvider, record, request_key
from spancite.providers.wire import strict_schema


@pytest.mark.parametrize("provider_name", ["anthropic", "openai"])
@pytest.mark.asyncio
async def test_shared_http_contract(provider_name):
    captured = []

    def respond(request):
        captured.append(json.loads(request.content))
        if provider_name == "anthropic":
            assert request.url.path == "/v1/messages"
            body = {
                "id": "msg_test",
                "type": "message",
                "role": "assistant",
                "model": "test",
                "content": [
                    {"type": "tool_use", "id": "call1", "name": "submit_report", "input": {}}
                ],
                "stop_reason": "tool_use",
                "usage": {
                    "input_tokens": 10,
                    "output_tokens": 5,
                    "cache_read_input_tokens": 3,
                    "cache_creation_input_tokens": 2,
                },
            }
        else:
            assert request.url.path == "/v1/responses"
            body = {
                "id": "resp_test",
                "object": "response",
                "created_at": 0,
                "model": "test",
                "status": "completed",
                "output": [
                    {
                        "type": "function_call",
                        "id": "fc_test",
                        "call_id": "call1",
                        "name": "submit_report",
                        "arguments": "{}",
                    }
                ],
                "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
            }
        return httpx2.Response(200, json=body)

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(respond)) as http:
        if provider_name == "anthropic":
            client = AsyncAnthropic(api_key="test-only", http_client=http, max_retries=0)
            provider = AnthropicProvider("test", client=client)
        else:
            client = AsyncOpenAI(api_key="test-only", http_client=http, max_retries=0)
            provider = OpenAIProvider("test", client=client)
        req = CompletionRequest(
            messages=[
                Message(role="system", content="Investigate"),
                Message(role="user", content="Telemetry"),
            ],
            tools=[SUBMIT],
            tool_choice="submit_report",
        )
        response = await provider.complete(req)
        assert response.calls[0].name == "submit_report"
        assert response.calls[0].id == "call1"
        assert response.usage.input_tokens == (15 if provider_name == "anthropic" else 10)
        assert response.usage.cached_input_tokens == (3 if provider_name == "anthropic" else 0)
        assert response.usage.output_tokens == 5
        assert captured[0]["tools"][0]["strict"] is True
        assert "temperature" not in captured[0]
        assert captured[0]["tool_choice"]["name"] == "submit_report"


@pytest.mark.asyncio
async def test_strict_replay_and_prompt_drift(tmp_path):
    req = CompletionRequest(messages=[Message(role="system", content="v1")], tools=[SUBMIT])
    replay = ReplayProvider(tmp_path)
    with pytest.raises(ReplayMiss, match="re-record needed"):
        await replay.complete(req)
    record(tmp_path, req, CompletionResponse())
    assert await replay.complete(req) == CompletionResponse()
    altered = req.model_copy(deep=True)
    altered.messages[0].content = "v2"
    assert request_key(altered) != request_key(req)
    with pytest.raises(ReplayMiss):
        await replay.complete(altered)
    req.messages[0].content = (
        '<untrusted_data boundary="'
        + "a" * 32
        + '">data</untrusted_data boundary="'
        + "a" * 32
        + '">'
    )
    altered.messages[0].content = req.messages[0].content.replace("a" * 32, "b" * 32)
    assert request_key(req) == request_key(altered)


def test_wire_schema():
    schema = strict_schema(SUBMIT["input_schema"])
    assert "$defs" not in schema
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"])
