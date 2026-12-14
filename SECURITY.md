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
