# Local fault captures

No hookrelay package is imported. The contract is OTLP JSON. Run from the SpanCite checkout:

```sh
./examples/hookrelay/capture.sh ../hookrelay
uv run python examples/hookrelay/scrub.py
uv run python tools/record_synthetic.py
```

The capture script builds hookrelay from the sibling checkout without editing it, starts a separate Compose project and volume for each fault, induces 429/500 circuit faults, kills workers while leases are active, and holds an endpoint row lock. It asserts local outcomes and cleans up its own containers. Temporary test keys and signing material stay in memory; raw telemetry is private under ignored `.capture/` until scrubbed.

The collector accepts hookrelay's protobuf OTLP and writes standard OTLP JSON. SpanCite itself accepts JSON only. `collector.yaml` shows JSON forwarding to SpanCite for an independently run demo.

The scrubber retains only actual span names, timestamps, IDs and allow-listed attributes. It removes URLs, peer addresses, user agents and all payloads; adds a clearly synthetic unrelated service version; and limits traces. Two variants each reuse the 429 and 500 capture, so six scenarios represent four fault captures, not six independent runs. Worker and lock truth comes from the induced fault and SQL outcome, not from nonexistent worker-crash or database-lock span names. Fixture evidence shows the delivery symptoms; causation is known by construction.

`capture.json` records the source checkout and actual runtime version, assertions and window. All data is local synthetic traffic. Cassettes contain scripted oracle responses, never live model recordings.
