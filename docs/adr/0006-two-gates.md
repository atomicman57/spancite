# 0006: Two evaluation gates

## Context

Network-free regressions and model quality answer different questions.

## Decision

Offline deterministic transcripts test tools, budgets, verification and graders. Live reports measure models separately with pass^k, cost and latency. No live numbers or thresholds until measured.

## Alternatives

inspect-ai, pydantic-evals and Braintrust become preferable if multi-turn judging or result exploration outgrows this code.

## Consequences

Synthetic oracle transcripts are explicitly labeled and never represented as recorded model behavior. Truth predicates avoid hardcoded IDs. Each trial uses a fresh database. An oracle is an upper-bound harness test, not an agent-quality result.

## What would change my mind

Human-calibrated entailment judging may supplement live reports, never the offline gate.
