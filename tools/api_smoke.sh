#!/bin/sh
set -eu
base=${BASE_URL:-http://127.0.0.1:8080}
local_token=${SPANCITE_BEARER_TOKEN:?Set the local smoke token}
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
python3 - "$scratch" <<'PY'
import sys
from pathlib import Path
root=Path(sys.argv[1])
for index,line in enumerate(Path('scenarios/synthetic-01-deploy_regression/telemetry.jsonl').read_text().splitlines()):
    (root/('traces.json' if index==0 else 'logs.json')).write_text(line)
PY
for signal in traces logs; do
  curl -fsS "$base/v1/$signal" -H "Authorization: Bearer $local_token" -H 'Content-Type: application/json' --data-binary "@$scratch/$signal.json" >/dev/null
done
incident=$(curl -fsS "$base/api/incidents" -H "Authorization: Bearer $local_token" -H 'Content-Type: application/json' --data-binary @scenarios/synthetic-01-deploy_regression/incident.json | python3 -c 'import json,sys; print(json.load(sys.stdin)["incident_id"])')
run=$(curl -fsS -X POST "$base/api/incidents/$incident/investigate" -H "Authorization: Bearer $local_token" | python3 -c 'import json,sys; print(json.load(sys.stdin)["investigation_id"])')
for _ in $(seq 1 30); do
  curl -fsS "$base/api/investigations/$run" -H "Authorization: Bearer $local_token" > "$scratch/run.json"
  if python3 - "$scratch/run.json" <<'PY'
import json,sys
r=json.load(open(sys.argv[1]))
raise SystemExit(0 if r['status']=='complete' and r['verification']['raw_invalid']==0 else 1)
PY
  then
    curl -fsS "$base/api/incidents/$incident/report" -H "Authorization: Bearer $local_token" -H 'Accept: text/markdown'
    echo 'curl-only API replay: complete; zero raw invalid citations'
    exit 0
  fi
  sleep 1
done
echo 'API replay did not complete' >&2
exit 1
