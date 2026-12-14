"""Export bounded, allow-listed OTLP from local capture runs into six eval scenarios."""

import hashlib
import json
from pathlib import Path

import yaml

from spancite.store.ingest import redact

VARIANTS = [
    ("429", "hookrelay-429-storm", "rate_limiting", 429),
    ("429", "hookrelay-circuit-open", "rate_limiting", 429),
    ("500", "hookrelay-downstream-500", "downstream_failure", 500),
    ("500", "hookrelay-retry-burst", "downstream_failure", 500),
    ("worker", "hookrelay-worker-crash", "worker_crash", None),
    ("lock", "hookrelay-row-lock", "resource_contention", None),
]
ALLOWED = {"http.response.status_code", "error.type", "attempt", "delivery_id"}


def export(raw_root: Path, scenario_root: Path) -> None:
    for fault, name, category, status in VARIANTS:
        source = raw_root / fault
        provenance = json.loads((source / "provenance.json").read_text())
        spans = []
        for line in (source / "telemetry.jsonl").read_text().splitlines():
            for resource in json.loads(line).get("resourceSpans", []):
                for scope in resource.get("scopeSpans", []):
                    for span in scope.get("spans", []):
                        if int(span["startTimeUnixNano"]) < provenance["start_ns"]:
                            continue
                        attrs = {x["key"]: x["value"] for x in span.get("attributes", [])}
                        if status is not None:
                            code = attrs.get("http.response.status_code", {}).get("intValue", 0)
                            if int(code) != status:
                                continue
                        elif span["name"] != "delivery.attempt":
                            continue
                        clean = {
                            k: span[k]
                            for k in (
                                "traceId",
                                "spanId",
                                "name",
                                "kind",
                                "startTimeUnixNano",
                                "endTimeUnixNano",
                                "status",
                            )
                            if k in span
                        }
                        clean["attributes"] = [
                            {"key": k, "value": v} for k, v in attrs.items() if k in ALLOWED
                        ]
                        spans.append(clean)
        spans = sorted(spans, key=lambda x: (int(x["startTimeUnixNano"]), x["spanId"]))
        # At most three traces so scripted trials stay under the same bounded budget.
        traces = list(dict.fromkeys(s["traceId"] for s in spans))[:3]
        spans = [s for s in spans if s["traceId"] in traces][:12]
        if not spans:
            raise ValueError("No real fault evidence for " + fault)
        start = min(int(s["startTimeUnixNano"]) for s in spans) - 1
        end = max(int(s["endTimeUnixNano"]) for s in spans) + 10**9
        decoy_trace = hashlib.sha256(name.encode()).hexdigest()[:32]
        payload = {
            "resourceSpans": [
                {
                    "resource": {
                        "attributes": [
                            {"key": "service.name", "value": {"stringValue": "hookrelay"}},
                            {
                                "key": "service.version",
                                "value": {"stringValue": provenance["runtime_version"]},
                            },
                        ]
                    },
                    "scopeSpans": [{"spans": spans}],
                },
                {
                    "resource": {
                        "attributes": [
                            {"key": "service.name", "value": {"stringValue": "decoy.example.test"}},
                            {"key": "service.version", "value": {"stringValue": "decoy-v2"}},
                        ]
                    },
                    "scopeSpans": [
                        {
                            "spans": [
                                {
                                    "traceId": decoy_trace,
                                    "spanId": "f" * 16,
                                    "name": "unrelated deployment healthcheck",
                                    "startTimeUnixNano": str(start),
                                    "endTimeUnixNano": str(start + 1),
                                    "status": {"code": 0},
                                }
                            ]
                        }
                    ],
                },
            ]
        }
        predicate = {"kind": "span", "service": "hookrelay"}
        if status:
            predicate["status_attr"] = {"http.response.status_code": status}
        else:
            predicate["body_contains"] = "delivery.attempt"
        truth = {
            "id": name,
            "root_cause": {"category": category, "entities": ["hookrelay"]},
            "key_evidence": [{"name": "captured-fault", "match": predicate}],
            "relevant": [predicate],
            "distractors": ["deploy_regression"],
            "provenance": "Captured local induced fault; "
            "two 429 and two 500 variants reuse the same capture. "
            "Root cause known by construction, not inferred from an explicit crash/lock span. "
            "Decoy service/version is synthetic. See capture.json.",
        }
        target = scenario_root / name
        target.mkdir(parents=True, exist_ok=True)
        (target / "telemetry.jsonl").write_text(redact(json.dumps(payload, sort_keys=True)) + "\n")
        (target / "incident.json").write_text(
            json.dumps({"title": name, "start": start, "end": end}, indent=2, sort_keys=True) + "\n"
        )
        (target / "truth.yaml").write_text(yaml.safe_dump(truth, sort_keys=True))
        (target / "capture.json").write_text(
            json.dumps(provenance, indent=2, sort_keys=True) + "\n"
        )


if __name__ == "__main__":
    export(Path(".capture/current"), Path("scenarios"))
