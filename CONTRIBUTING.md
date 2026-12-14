# Contributing

Use Python >=3.12 (3.13 primary; CI covers 3.12-3.14) and uv. Run `uv sync --locked --all-extras` then `make check`.
Tests must work without provider keys. Never put telemetry from real users or secrets in fixtures.

Use conventional commits and one blueprint step per PR. Never force-push. Merge in order with merge commits. New behavior needs tests in the same commit and a changelog entry. Document design decisions with context, decision, alternatives, consequences and conditions for reconsideration. Pin Actions to full SHAs and update via Dependabot.

Run `actionlint .github/workflows/*.yml` after workflow edits, `uv run pip-audit` after dependency edits and the Docker smoke when packaging changes. CI runs Python 3.12/3.13/3.14, exact offline replay, fixture regeneration, schema snapshots and 100% branch coverage on the verifier, guard and graders. Core offline replay also runs with no optional provider SDKs or dev dependencies. All unit tests deny network connections.

Live results must be measured and reviewed. Never replace a live report with an oracle or relax a gate to obtain green CI. Preserve failed benchmark runs with an explanation. Use `eval-skip` only with a hash-bound dated reason. Actions must remain SHA-pinned. No AI attribution trailers in commits or PRs.
