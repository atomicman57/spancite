# SpanCite

Read-only incident investigation for OpenTelemetry data. Every retained claim cites evidence retrieved during that investigation, with a quote checked by code.

SpanCite is a personal reference project, single-tenant and single-node. It has not been deployed as a production service. A hosted offline demo only replays a bundled sample. [Datadog Bits AI SRE](https://www.datadoghq.com/product/bits-ai/), [Resolve AI](https://resolve.ai/) and [HolmesGPT](https://github.com/HolmesGPT/holmesgpt) address broader production needs. This project keeps the investigator, grounding contract and evaluation code small enough to inspect.

**Live demo:** [read-only offline demo](https://spancite-demo.vercel.app) of the bundled sample. No model key and no paid API calls.

![Offline SpanCite replay ingesting local telemetry, producing a cited report and passing all 24 evaluations at zero cost](docs/media/offline-replay.gif)

The replay uses a fixture oracle, not a model prediction. No API key or paid call is needed.

![Completed incident report citing three locally captured spans with HTTP 429 evidence](docs/media/incident-report.png)

[Capture notes](docs/media/README.md).

## What it does

- Accepts OTLP/HTTP JSON spans and logs, including bounded gzip bodies, into SQLite STRICT tables with WAL and FTS5 substring search.
- Builds a deterministic briefing and runs one bounded tool-calling loop using Anthropic, OpenAI, strict replay or scripted providers.
- Checks retrieved-this-run membership, store existence, incident scope and normalized quote support. One repair turn is allowed; invalid claims are then dropped and unsupported hypotheses become inconclusive.
- Exposes the same read-only typed queries through the official Python MCP v2 SDK, via stdio or bearer-protected Streamable HTTP.
- Evaluates reports against predicate-based ground truth. Offline CI needs no API key and makes no live model calls.

Grounding does not prove truth, relevance, causation or correct arithmetic. An attacker-authored log is still real evidence. See [the grounding ADR](docs/adr/0004-grounding.md) and [threat model](docs/threat-model.md).

## Run the offline demo

Run these commands from `main`. Requirements: Python >=3.12 (3.13 primary; CI covers 3.12-3.14) and [uv](https://docs.astral.sh/uv/). No model key or Docker is needed:

```sh
uv sync --locked --all-extras
export SPANCITE_DATABASE="$(mktemp -d)/demo.sqlite"
uv run spancite ingest scenarios/hookrelay-429-storm/telemetry.jsonl
uv run spancite investigate --scenario scenarios/hookrelay-429-storm --provider replay
uv run spancite eval run --output /tmp/spancite-eval.json
make check
```

The report cites actual locally captured hookrelay spans. Its response transcript is a scripted oracle, not a recorded model prediction. The [terminal transcript](examples/demo-transcript.txt) and [asciinema recording](examples/demo.cast) show this free demonstration. The [hallucinator comparison](evals/reports/software-only-diff.json) tests the graders; it is not an LLM accuracy improvement.

Docker with Compose runs the same package as a non-root user:

```sh
export SPANCITE_BEARER_TOKEN=local-demo-only
# Replace that public development placeholder before exposing HTTP.
docker compose up --build -d
docker compose exec spancite spancite ingest scenarios/hookrelay-429-storm/telemetry.jsonl
docker compose exec spancite spancite investigate --scenario scenarios/hookrelay-429-storm
docker compose exec spancite spancite eval run --output /tmp/eval.json
curl -fsS http://127.0.0.1:8080/readyz
docker compose down
```

The API's default replay directory targets `synthetic-01-deploy_regression`. For the HTTP replay demo, ingest that scenario and POST its `incident.json` unchanged. Replays require an exact incident and data set; a mismatch fails closed rather than contacting a model.

## Live demo

The hosted page is a read-only offline replay of the bundled `hookrelay-429-storm` sample. It is a hosted demo, not a production deployment. The transcript is a scripted oracle, not a recorded model prediction. No model key is used, and the service does not call a paid API or fetch URLs.

[`web/index.html`](web/index.html) and [`web/demo.json`](web/demo.json) are that snapshot. Regenerate them from the replay with `uv run python tools/export_public_demo.py`. The same demo runs locally with no bearer token:

```sh
SPANCITE_DEMO_MODE=1 uv run spancite serve
```

`GET /` is the page and `GET /api/demo` is the report JSON. Ingest, incident, and investigation routes are not mounted. The public placeholder `SPANCITE_BEARER_TOKEN=local-demo-only` is not a credential for this mode. Requests have a per-client rate limit and a small body cap. Demo mode always uses its own private temporary SQLite database and removes it on shutdown; `SPANCITE_DATABASE` is ignored. See [Security policy](SECURITY.md) for the Python and Node guard boundaries and proxy opt-in.

## HTTP API

All data routes require `Authorization: Bearer $SPANCITE_BEARER_TOKEN`. Only health/readiness are public. Set `SPANCITE_DATABASE` to choose the SQLite file. Times use Unix nanoseconds; incident windows are positive and at most one day.

| Route | Behavior |
|---|---|
| `POST /v1/traces`, `/v1/logs` | OTLP JSON; per-item partial rejection; protobuf returns 415 |
| `POST /api/incidents` | Store a title, start, end and optional hint |
| `POST /api/incidents/{id}/investigate` | Start a bounded background investigation; saturation returns 429 |
| `GET /api/investigations/{id}` | Persisted status, usage, step summaries and report |
| `GET /api/incidents/{id}/report` | Latest verified report; `Accept: text/markdown` for inert Markdown |
| `GET /healthz`, `/readyz`, `/metrics` | Liveness, SQLite readiness and five Prometheus metric families |

`uv run spancite serve` binds loopback by default. Interactive API documentation is at `/docs`, also bearer-protected. Interrupted runs become `failed` on startup. There is no durable background queue. `spancite prune --older-than <nanoseconds>` explicitly removes old telemetry.

## MCP

Initialize a database through `ingest` before starting MCP. Example host configuration, with absolute paths adjusted for your checkout:

```json
{
  "mcpServers": {
    "spancite": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/spancite", "run", "spancite", "mcp", "--database", "/absolute/path/spancite/spancite.db"]
    }
  }
}
```

Tools are `search_logs`, `get_trace`, `list_error_spikes`, `correlate_deploys` and MCP-only `get_incident_report`. Tool results are capped at 8 KiB, including JSON structure. Logs require a literal query of at least three characters, return at most fifty items and clamp searches to one day. Trace summaries cap at two hundred spans. Spikes cap at ten. Deploy observations are inferred and always correlation-only. Read-only annotations are hints; query_only connections enforce storage restrictions.

`spancite mcp --transport streamable-http --port 8081` serves `/mcp` on loopback and requires the same bearer-token environment variable. stdio requires none.

## Evaluation and live providers

The suite contains 24 regression scenarios: eighteen seeded synthetic cases plus six variants from four induced hookrelay fault captures. Four contain injection attacks; four require abstention. Hard cases include concurrent worker/downstream faults and noisy health-check logs. [Capture instructions and provenance](examples/hookrelay/README.md) explain scrubbing, reused captures and synthetic decoys. Fixtures contain no real customer traffic.

The $0 offline gate replays synthetic scripted exchanges and compares metrics exactly with [the committed baseline](evals/baseline.replay.json). Raw and final citation validity are separate. Graders cover root cause/entities, recall, precision, abstention, distractors, injection resistance and budgets. A heuristic and deliberately failing baselines prove the harness discriminates. Offline replay tests software behavior, not model quality.

Both official SDK adapters have HTTP-level contract tests. Provider extras are optional; `uv sync --locked --no-dev` suffices for offline replay. Live investigation also requires an explicit model. Hosted providers receive telemetry; this is a data-egress decision. The OpenAI adapter accepts a custom `base_url` for a compatible local service.

Nightly/manual live CI uses `ANTHROPIC_API_KEY` and/or `OPENAI_API_KEY` repository secrets and the `live-evals` environment. Without keys it prints `skipped: no key` and succeeds. Live runs use five independent trials and a shared dollar reservation cap. Review [dated prices](evals/prices.json), set provider-side hard monthly billing caps and review environment protection before enabling keys. API keys have not been added and no paid calls have been made.

No live accuracy, reliability, latency or cost result is claimed. [Thresholds](evals/thresholds.yaml) explicitly await calibration. A dated hash-bound [freshness exception](evals/freshness-exception.json) records the owner's no-paid-calls instruction. After authorized live runs, read failures, commit reports and establish measured thresholds in a PR. No workflow commits results automatically.

`spancite eval diff A.json B.json`, `eval check-fresh` and `eval record` support review. The record command writes only synthetic cassettes. See [methodology](docs/eval-methodology.md).

## Security and limits

Logs and tool errors are untrusted. Per-run envelopes, control-character removal, byte caps, best-effort secret redaction and inert report rendering reduce exposure. No remediation, write, shell, URL fetch or messaging tools exist. A prompt defense cannot guarantee resistance, and the application does not install a network firewall.

No LangChain, vector database, multi-agent orchestration, metrics-signal ingestion, protobuf receiver, Kubernetes, multi-tenancy, cross-incident memory, or streaming API. The only browser page is the offline demo above. SQLite limits ingestion to one writer. Model usage is reported after responses; live reservation bounds remain estimates and require provider-side billing enforcement.

[Security policy](SECURITY.md) · [Architecture](docs/architecture.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [Measured offline benchmarks](bench/results/README.md)

The [v0.1.0 tag](https://github.com/atomicman57/spancite/tree/v0.1.0) is available. No GitHub Release has been published. Release configuration is present for separately authorized tags, with multi-architecture images, SBOM and provenance. MIT © Blessing Adesina Philips.

HTTP investigations default to `SPANCITE_PROVIDER=replay`. To opt into live calls,
install the matching extra and set `SPANCITE_PROVIDER=anthropic` or `openai`,
`SPANCITE_MODEL` to an entry in `evals/prices.json`, and `SPANCITE_MAX_COST_USD`
(default $0.50 per investigation). Provide the provider key through the deployment's
secret manager. Live providers always use `PricedProvider`; SDK retries are disabled.
Each transient retry reserves separately, successful calls refund unused reservations,
and failed calls with unknown usage retain their conservative reservation.
`SPANCITE_PRICES_FILE` selects a reviewed price table. Do not enable live calls without
budget authorization. The app shares one `SpendBudget` across investigations, with
`SPANCITE_DAILY_MAX_COST_USD` defaulting to $1 and resetting on the next dispatch
after midnight UTC. SQLite persists daily spend and in-flight reservations in
`SPANCITE_DATABASE`, shared by app processes using that database. Restarts retain
reservations for calls with unknown billed usage. Calls settle against their UTC
dispatch day, including calls that finish after midnight.

The per-investigation cap admits calls using an estimate and can overshoot by one
call's estimate error. The next call is blocked after the cap is reached. Transient
retries wait at most 30 seconds and fail before waiting when the remaining time or
spend budget cannot admit another attempt.

OTLP ingest has a separate per-token bucket, defaulting to 1,000 requests per second
with a 1,000-request burst across traces and logs. Configure
`SPANCITE_OTLP_REQUESTS_PER_SECOND` to change it, or set it to `null` to disable
the ingest limit. Interactive endpoints retain their separate request limit.

Live evaluation defaults to k=5 and a shared $1 cap. Nightly CI reads the repository
variable `SPANCITE_NIGHTLY_MAX_USD`, defaulting to 1. Raising it is the owner's
spending decision and requires budget authorization. With 24 scenarios this is
120 investigations per model, or 240 when both providers are enabled. At an estimated
20,000 input and 2,000 output tokens per investigation, the committed rates imply
$10.80 for Sonnet and $7.20 for GPT, or $18 total for a full 24x5 run of both.
These are planning estimates, not measured usage. Allow headroom for longer contexts,
retries and conservative in-flight reservations. The $1 default will stop early; it
does not promise a complete run. Each scenario still has its own budget.
No paid evaluation was run for this change.

Freshness requires measured thresholds, a passing gate, finite metrics, all scenario
IDs with at least five distinct trials, a matching model/agent hash, a run ID or
artifact digest, a reviewer-accessible HTTPS `artifact_url`, and a report no older
than 14 days. `eval check-fresh --max-age-days N`
(or `SPANCITE_EVAL_MAX_AGE_DAYS` for `tools/check_fresh.py`) changes the age limit.
An explicit eval-skip waiver may expire at most 30 days ahead. CI checks freshness on
pull requests, main pushes and a daily schedule. The offline gate recomputes heuristic
and hallucinator scores and rejects either above a 25% pass rate. The heuristic
must also pass at least one scenario so a non-oracle can earn credit.

Interactive HTTP requests retain a per-token 60-request burst and 1 rps refill.
OTLP `/v1/traces` and `/v1/logs` are exempt from that limiter. Both retain wire and
decoded body caps. All other POSTs, including MCP HTTP, have a streamed body cap.
