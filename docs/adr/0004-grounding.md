# 0004: Grounding is not correctness

## Context

Plausible incident summaries can cite imaginary or irrelevant evidence.

## Decision

Check retrieved-this-run membership, store existence, quote support and incident scope. Allow one repair turn; then remove invalid claims and downgrade unsupported hypotheses. Record raw invalid citation rates before repair.

## Alternatives

An LLM judge is neither deterministic nor free. It may supplement later live reviews.

## Consequences

Real but irrelevant or attacker-authored evidence can pass. Eval precision and root-cause graders assess relevance and correctness separately. Numeric statements require aggregate evidence; substring support alone cannot validate arithmetic.

## What would change my mind

Measured copying errors may justify shorter per-run handles instead of portable IDs.
