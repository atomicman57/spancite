# 0005: Containment before prompt hygiene

## Context

Any service emitting logs can inject instructions into telemetry.

## Decision

No write, shell, URL or messaging tools. Typed allow-listed queries, query_only connections, field and byte caps, per-run envelopes, control-character stripping, secret redaction and inert Markdown rendering.

## Alternatives

Prompt detection cannot guarantee resistance. A second model would add cost without removing tool authority.

## Consequences

A model can still believe attacker-authored evidence. Structured corroboration is requested in the prompt and measured, not assumed. Hosted providers remain a data-egress decision. Run in a network sandbox allowing only the chosen provider to enforce network containment beyond the tool registry.

## What would change my mind

New attack fixtures should refine containment without adding remediation authority.
