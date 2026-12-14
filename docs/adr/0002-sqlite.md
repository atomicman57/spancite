# 0002: SQLite

## Context

One writer and a few local readers need structured filters and substring search.

## Decision

Use STRICT SQLite tables, WAL, FTS5 trigram and parameterized SQL. Tool connections set query_only. Inferred deploys are first observations of service versions, never authoritative deploy events.

## Alternatives

DuckDB favors scans; Postgres adds a server and supports multiple writers.

## Consequences

Single node and writer. Live WAL readers still need writable shared-memory infrastructure. Retention is explicit CLI pruning.

## What would change my mind

A committed benchmark showing single-writer saturation or a multi-node requirement.
