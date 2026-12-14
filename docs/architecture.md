# Architecture

OTLP JSON ingestion is the only telemetry writer. SQLite STRICT tables hold spans/logs and inferred deploys; FTS5 trigram supports literal log substrings. A separate query_only connection powers every investigative tool. Investigation persistence writes only SpanCite's own results, steps and evidence ledger.

A deterministic briefing includes spikes, error logs and inferred deploys. A single bounded asynchronous loop calls provider-neutral tools in process. MCP exposes the same typed inputs and outputs to external hosts. The investigator never connects to its own MCP server and cannot read old reports as new evidence.

Every run has a fresh ledger. The verifier checks retrieved membership, existence, normalized quote support and incident scope. Invalid claims receive one repair attempt, then are dropped. Unsupported hypotheses become inconclusive. Raw validity stays separate from final validity. Neither proves relevance or causation.

The spike algorithm groups error spans by service, operation, status message and fixed time bucket. baseline_count counts matching errors in the immediately preceding equal-length incident window. ratio is observed_count/max(1,baseline_count); it is a descriptive ratio, not a statistical significance test. Exemplar trace IDs are retrieval hints. Deploy error rates compare equal windows around the first observed version and always carry correlation_only=true.

The API admits at most max_concurrency tasks. Saturation returns 429 instead of queuing an unbounded backlog. Running/queued rows become failed/interrupted on restart; there is no durable job queue. CLI pruning is explicit and uses nanosecond cutoffs. Single node and single writer are deliberate limits.

Five Prometheus metrics count investigations, duration, tokens, tool calls and citation failures. OTel spans use invoke_agent, chat and execute_tool names. The API installs an OTel SDK provider without exporters by default. Set SPANCITE_OTLP_ENDPOINT and install the otel extra to export traces to an explicitly configured local collector. Embedding applications can supply their own SDK provider. Default operation has no telemetry exporter or network traffic. Alert idea: investigate a sustained rise in raw citation failures following a prompt or model update. Do not log prompts or tool payloads to diagnose it by default.

Trace summaries mark a critical-path estimate using the longest parent chain weighted by exclusive span time, subtracting the union of child intervals. Missing parents become roots and cycles terminate. This is a bounded tree estimate, not a reconstruction of an asynchronous causal dependency DAG; truncated traces can change it.
