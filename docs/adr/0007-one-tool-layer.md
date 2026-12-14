# 0007: Python MCP with shared tools

## Context

Agent and MCP users need the same bounded queries and evidence definitions.

## Decision

Use the official MCP v2 SDK and the same typed query functions. Register function signatures from the input models and expose the canonical model schemas. A contract test compares MCP tools/list with agent schemas.

## Alternatives

A TypeScript shim adds another language. Making the investigator its own MCP client adds a protocol hop without a security boundary.

## Consequences

stdio requires no token; Streamable HTTP requires a configured bearer token. Tool annotations are untrusted hints. query_only, typed validation and output caps enforce behavior. A per-process token bucket limits all MCP tool calls.

## What would change my mind

A real remote storage service would justify the agent becoming an MCP client.
