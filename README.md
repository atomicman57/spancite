# SpanCite

Read-only incident investigator for OpenTelemetry data. Claims cite retrieved spans or logs and a deterministic verifier checks their quotes.

This is a personal reference project, single-tenant and single-node. Datadog Bits AI SRE, Resolve AI and HolmesGPT address broader production needs. Use established tools for production; this project makes the investigator and its evaluation code small enough to inspect.

## Scope

Python, SQLite, OTLP/HTTP JSON, a bounded investigator, Anthropic and OpenAI adapters, MCP, deterministic citation verification and free offline replay evaluations.

No remediation, shell or network tools, vector database, agent framework, multi-agent orchestration, Kubernetes, multi-tenancy, cross-incident memory, streaming API or web UI. Grounding does not prove correctness. Hosted model use sends telemetry outside your machine.

Implementation arrives in blueprint steps 0 through 12. No release or model-quality result is claimed.
