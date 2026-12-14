#!/bin/sh
set -eu
# All generated files, databases and containers belong to SpanCite.
cd "$(dirname "$0")/../.."
sibling=${1:-../hookrelay}
revision=$(git -C "$sibling" rev-parse HEAD)
docker build -t hookrelay:spancite-capture --build-arg "VERSION=$revision" -f "$sibling/deploy/Dockerfile" "$sibling"
for fault in 429 500 worker lock; do
  uv run --all-extras python examples/hookrelay/capture.py "$sibling" ".capture/$fault" --fault "$fault"
done
