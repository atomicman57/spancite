# Threat model

An attacker can control log bodies and span attributes. They may forge delimiters, emit tool-call JSON, hide instructions with bidi characters, request secret exfiltration via Markdown images or overwhelm context.

The investigator has no write, URL, shell or communication tools. SQLite queries are parameterized and read-only. Tool output is capped and enveloped. Reports escape HTML and Markdown and remove all URLs, including cited URLs. Redaction is best-effort, not a secret detector. Never ingest real secrets.

Envelope boundaries are random per run. Replay canonicalization replaces only envelope attributes, not embedded telemetry. This makes offline transcripts repeatable without weakening runtime separation.

Grounding proves retrieval, existence, scope and quote support. It does not establish causation, truth, numeric arithmetic or injection resistance. The adversarial scenarios grade root cause and canary absence separately. Provider network egress requires an OS/container firewall if operating on sensitive telemetry.
