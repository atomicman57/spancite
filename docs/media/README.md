# README media

Re-recorded offline on 2026-12-14 with the CLI rendering fix in this PR.

- `offline-replay.gif`: actual CLI execution showing `export SPANCITE_DATABASE="$(mktemp -d)/demo.sqlite"` before the README's ingest, investigate
  and eval commands against `scenarios/hookrelay-429-storm`. An isolated temporary
  SQLite database was selected with `SPANCITE_DATABASE`; both provider key
  environment variables were unset. Replay completed with three fixture span
  citations; the offline evaluator reported `24/24 passed; $0`.
- `incident-report.png`: terminal frame from that recording after the cited
  incident report completed. The span references are bundled fixture evidence,
  not account identifiers. The escaped quote text is the CLI's actual output.

The replay transcript is a fixture oracle, not a model prediction or a model
accuracy measurement. No model endpoint or paid API was called.

Terminal capture: `asciinema rec --window-size 106x37` (asciicast v2), rendered
with `agg --font-size 13 --theme github-dark --fps-cap 5 --idle-time-limit 2`.
The PNG was extracted from the report frame, without rewriting its content.
Idle pauses are shortened for playback. Every GIF frame and the PNG were
inspected before commit; they contain only the application terminal output.
