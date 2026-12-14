# Local measurements

`local.json` contains the measured ingest, bounded spike query and offline replay results, hardware, Python/SQLite versions, source commit, exact source-tree hash and lock hash. It is a small local benchmark, not a capacity claim or live model result. Run `uv run python tools/bench.py` from the repository root.

`failed-fixture-mutation.json` preserves the first measured attempt. Its replay trial failed because the benchmark mutated the in-memory scenario before loading the trial. The corrected benchmark deep-copies its input and asserts the replay succeeds before publishing a measurement. The failed attempt is retained as evidence rather than used for performance claims.

Replay cost is zero and replay latency excludes all model/network latency. No hosted model cost or accuracy measurement exists.
