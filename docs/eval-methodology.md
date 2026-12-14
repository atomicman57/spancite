# Evaluation methodology

Twenty-four scenarios consist of eighteen seeded synthetic cases and six variants from four local hookrelay captures. Four cases contain prompt injection. Four have insufficient evidence or a benign alert. Trial databases are independent. Regression and capability tiers are explicit in truth schemas; the initial suite is regression-only.

The offline gate compares replay metrics byte-for-byte with the committed baseline. Cassettes are synthetic scripted oracle exchanges. It measures software regression, never LLM quality. Hallucinator and injection-compliant scripts fail; a deterministic deploy/spike heuristic supplies a lower baseline.

Root cause and entities, citation precision and evidence-group recall, abstention, raw versus final citation validity, injection resistance and resource budgets are separate graders. The final verifier removes invalid claims after at most one repair. pass@k means at least one success; pass^k means every trial succeeds.

Live runs use available Anthropic/OpenAI keys, fresh fixture databases and five trials. A shared spend budget reserves a conservative UTF-8 byte-based input bound, full output cap and protocol overhead before each attempt. Admission uses an approximate bytes/4 input estimate plus the output maximum. SDK retries are disabled; the wrapper retries transient failures at most twice with jittered exponential backoff and respects Retry-After. Failed requests keep reservations. CLI live investigations use the same guard. Provider-side hard spending limits are still required because pricing, retries and accounting are external contracts. Prices have an as-of date and expire after ninety days. No live call was made during this build.

Live runs default to a shared $1 cap. Raising `SPANCITE_NIGHTLY_MAX_USD` is the owner's spending decision. At 20,000 input and 2,000 output tokens per investigation, 24x5 trials cost about $10.80 for Sonnet and $7.20 for GPT at the committed rates, plus reservation/retry headroom. No live cost has been measured.

Live reports include an HTTPS `artifact_url` pointing to the CI run artifacts and failure transcripts upload as CI artifacts; nothing commits automatically. Read failed transcripts before changing thresholds. `thresholds.yaml` is explicitly uncalibrated. First complete live results require human review and a PR establishing measured floors and ceilings. The initial freshness exception is hash-bound, reasoned and dated; it expires rather than silently certifying synthetic results as live evidence.

The requested real prompt iteration and before/after model-quality diff remain pending owner authorization for paid calls. The committed scripted failure comparison demonstrates the diff machinery only. Never cite it as an accuracy improvement.
