import json
from pathlib import Path

import httpx
import pytest
from mcp import Client

from spancite.http_security import RateLimiter
from spancite.mcp_server import create_server, http_app
from spancite.store.db import initialize
from spancite.tools.registry import INPUTS, specs


@pytest.mark.asyncio
async def test_in_memory_schema_parity_and_hostile_inputs(tmp_path):
    path = tmp_path / "mcp.db"
    initialize(path)
    server = create_server(path)
    async with Client(server, raise_exceptions=True) as client:
        result = await client.list_tools()
        tools = result.tools if hasattr(result, "tools") else result
        schemas = {t.name: t.input_schema for t in tools}
        assert len(schemas) == 5
        for spec in specs():
            assert schemas[spec["name"]] == spec["input_schema"]
        snapshot = {t.name: t.model_dump(mode="json", exclude_none=True) for t in tools}
        assert snapshot == json.loads(Path("tests/snapshots/mcp.json").read_text())
        response = await client.call_tool("get_trace", {"trace_id": "a" * 32})
        assert response.is_error is False
        assert len(str(response)) < 16384
        hostile = await client.call_tool("get_trace", {"trace_id": "DELETE FROM spans"})
        assert hostile.is_error
        assert "get_incident_report" in INPUTS


@pytest.mark.asyncio
async def test_mcp_http_auth(tmp_path):
    path = tmp_path / "mcp.db"
    initialize(path)
    app = http_app(create_server(path), "test-only")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        assert (await client.post("/mcp", json={})).status_code == 401
    with pytest.raises(ValueError):
        http_app(create_server(path), "")


def test_rate_limit_refills():
    now = [0.0]
    limiter = RateLimiter(lambda: now[0], capacity=1)
    assert limiter.allow()
    assert not limiter.allow()
    now[0] = 1.0
    assert limiter.allow()
