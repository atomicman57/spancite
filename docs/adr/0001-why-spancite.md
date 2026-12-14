# 0001: Why build SpanCite

## Context

Bits AI SRE, Resolve AI and HolmesGPT already investigate incidents. This project studies the evidence contract and evaluation code, rather than competing with their production coverage.

## Decision

Build one read-only Python investigator with mechanically verified citations and a deterministic offline gate.

## Alternatives

Use existing products for production. A framework would hide the loop that this reference is intended to explain.

## Consequences

Single-node, single-tenant, OTLP JSON only. No write tools or autonomous remediation. Offline replay validates software behavior, not model quality.

## What would change my mind

If the investigator cannot stay inspectable, contribute the verifier and scenarios to an existing project instead.
