# Security policy

SpanCite is a personal reference project, not a production deployment. There are no released versions. Security fixes target the latest `main`.

Report vulnerabilities through GitHub private vulnerability reporting. If that is unavailable, open a "Security contact request" issue without exploit details. Include the affected commit, impact and reproduction privately. This is maintained in spare time without a response SLA.

## Current posture

The investigator has read-only query tools, no shell, URL fetcher, remediation or messaging tools. Store queries use separate query_only connections and bound parameters. The default HTTP API requires a static bearer token; health and readiness disclose no incident data. `SPANCITE_DEMO_MODE=1` is an explicit offline exception: it serves only the bundled sample, ignores bearer tokens, forces the replay provider, and does not export traces or fetch URLs. Do not point that mode at private telemetry. stdio MCP trusts the local process owner. The default HTTP API and MCP are single-tenant and should be bound to loopback or placed behind a TLS gateway.

Tool fields and JSON outputs have caps. Ingest supports bounded gzip expansion and best-effort redaction. Report Markdown escapes HTML and syntax and removes URLs. Injection fixtures test behavior but do not guarantee resistance. Real attacker-authored evidence can satisfy the grounding verifier.

Provider calls transmit telemetry. Use synthetic data or a reviewed OpenAI-compatible local endpoint for sensitive incidents. Enforce OS-level provider-only egress if network containment is required; the application does not install a firewall. Do not send real secrets, even with redaction enabled. Payload logging is off. Provider errors and logs never include credential values.

Containers run as a non-root user. Actions are SHA-pinned; uv.lock records dependency artifacts. Dependabot proposes weekly updates. CI audits Python dependencies and scans the container. Release configuration supports SBOM and provenance, but no release or tag has been created.

Live evals are absent from PR execution and require owner-controlled secrets. Dollar reservations are conservative estimates and cannot replace provider-side hard billing caps. Review dated prices and model names before authorizing live runs.

The image removes runtime pip and upgrades Debian security packages during build. Trivy's secret scanner has one narrow allow-rule for the official Anthropic SDK's exact `{"type": "service_account"}` type-only documentation example. It contains no credential fields. No vulnerability IDs or real credential patterns are suppressed.

The Python offline demo uses a private temporary database for each app lifespan;
`SPANCITE_DATABASE` is never used for sample ingestion. The directory is removed
on shutdown. Demo guards use a global token bucket plus at most 4,096 client
buckets, evicting idle clients after five minutes and the least recently used
client when full. Eviction permits a returning client a fresh burst; the global
bucket remains the aggregate bound.

`spancite serve` with `SPANCITE_DEMO_MODE=1` runs the Python `DemoGuard`.
`node web/server.mjs` runs the independent Node guard for committed static assets.
A static hosting provider does not execute either guard unless configured to run
that server. Both servers ignore `X-Forwarded-For` by default. Set
`SPANCITE_DEMO_TRUST_FORWARDED_FOR=1` only behind a trusted proxy that overwrites the
header with the client address or appends the connecting client address, and
blocks direct access. Passing the header through unchanged makes it spoofable.
The last `X-Forwarded-For` entry supplied by that proxy identifies the client;
earlier entries are client-controlled and ignored, and an invalid last entry
falls back to the connecting address.
The Python demo disables Uvicorn's implicit proxy-header processing. Both demo
servers support HEAD on their GET routes.
