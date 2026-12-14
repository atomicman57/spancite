# README media

Captured on 2026-12-14 from source `ef0cc036bb154d8475b2b9cbb1c2b7e4f24babe8`.

- `offline-replay.gif`: actual CLI execution of the README's ingest, investigate
  and eval commands against `scenarios/hookrelay-429-storm`. An isolated temporary
  SQLite database was selected with `SPANCITE_DATABASE`; both provider key
  environment variables were unset. Replay completed with three fixture span
  citations; the offline evaluator reported `24/24 passed; $0`.
- `incident-report.png`: terminal frame from that recording after the cited
  incident report completed. The span references are bundled fixture evidence,
  not account identifiers. The escaped quote text is the CLI's actual output.

The replay transcript is a fixture oracle, not a model prediction or a model
accuracy measurement. No model endpoint or paid API was called.

Terminal capture: `asciinema rec --window-size 100x35` (asciicast v2), rendered
with `agg --font-size 14 --theme github-dark --fps-cap 8 --idle-time-limit 2`.
The PNG was extracted from the report frame, without rewriting its content.
Idle pauses are shortened for playback. Every GIF frame and the PNG were
inspected before commit; they contain only the application terminal output.
