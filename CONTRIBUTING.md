# Contributing

Use Python 3.13 and uv. Run `uv sync --locked --all-extras` then `make check`.
Tests must work without provider keys. Never put telemetry from real users or secrets in fixtures.

Use conventional commits and one blueprint step per PR. Never force-push. Merge in order with merge commits. New behavior needs tests in the same commit and a changelog entry. Document design decisions with context, decision, alternatives, consequences and conditions for reconsideration. Pin Actions to full SHAs and update via Dependabot.
