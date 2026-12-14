# 0003: An explicit bounded loop

## Context

Budgets, message history and repairs are the behavior under evaluation.

## Decision

Use a single handwritten loop, typed provider protocol and TaskGroup for bounded read calls.

## Alternatives

LangChain, pydantic-ai and multi-agent planners would hide or broaden the core artifact.

## Consequences

We own provider mapping, caching, budget enforcement and error outcomes. Forced submission is allowed only within remaining resource budgets; provider usage is known after a call and can exceed a cap by that final call. Live evaluations must reserve worst-case call cost before dispatch.

## What would change my mind

Measured capability improvements that justify orchestration complexity.
