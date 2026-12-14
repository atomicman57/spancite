import hashlib
import json
import re
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from spancite.otlp.models import Log, Span
from spancite.store.db import connection


def redact(text: str) -> str:
    text = re.sub(r"(?i)(bearer\s+)[\w.\-]+", r"\1[REDACTED]", text)
    text = re.sub(r"(?i)(password\s*=\s*)[^\s,;]+", r"\1[REDACTED]", text)
    return re.sub(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b", "[REDACTED]", text)


def redact_values(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {redact(str(k)): redact_values(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_values(v) for v in value]
    return value


def attribute_value(value: dict[str, Any]) -> Any:
    for key in ("stringValue", "intValue", "doubleValue", "boolValue"):
        if key in value:
            return int(value[key]) if key == "intValue" else value[key]
    if "arrayValue" in value:
        return [attribute_value(v) for v in value["arrayValue"].get("values", [])[:128]]
    if "kvlistValue" in value:
        return attributes(value["kvlistValue"].get("values", []))
    return None


def attributes(items: list[dict[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for item in items[:128]:
        value = item.get("value", {})
        if isinstance(value, dict):
            result[str(item.get("key", ""))[:200]] = attribute_value(value)
    return result


def stable_id(prefix: str, values: Any) -> str:
    return prefix + hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()[:16]


def ingest(path: Path, payload: dict[str, Any], signal: str) -> dict[str, Any]:
    if signal not in ("traces", "logs"):
        raise ValueError("unknown signal")
    rejected = 0
    resources = payload.get("resourceSpans" if signal == "traces" else "resourceLogs", [])
    if not isinstance(resources, list):
        raise ValueError("resource collection must be a list")
    with connection(path) as db:
        for resource in resources:
            attrs = attributes(resource.get("resource", {}).get("attributes", []))
            service = redact(str(attrs.get("service.name", "unknown")))[:200]
            version = redact(str(attrs.get("service.version", "")))[:200]
            scopes = resource.get("scopeSpans" if signal == "traces" else "scopeLogs", [])
            for scope in scopes:
                for raw in scope.get("spans" if signal == "traces" else "logRecords", []):
                    try:
                        if signal == "traces":
                            span = Span.model_validate(raw)
                            db.execute(
                                "INSERT OR IGNORE INTO spans VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                (
                                    span.traceId.lower(),
                                    span.spanId.lower(),
                                    span.parentSpanId.lower(),
                                    service,
                                    version,
                                    redact(span.name)[:2000],
                                    span.kind,
                                    span.startTimeUnixNano,
                                    span.endTimeUnixNano,
                                    span.status.get("code", 0),
                                    redact(str(span.status.get("message", "")))[:2000],
                                    json.dumps(redact_values(attributes(span.attributes))),
                                    json.dumps(redact_values(span.events)),
                                ),
                            )
                            if version:
                                db.execute(
                                    "INSERT INTO deploys VALUES (?,?,?,?,?) ON CONFLICT(deploy_id) "
                                    "DO UPDATE SET first_seen_ns="
                                    "min(first_seen_ns,excluded.first_seen_ns)",
                                    (
                                        stable_id("dp_", [service, version]),
                                        service,
                                        version,
                                        span.startTimeUnixNano,
                                        "inferred_from_resource_version",
                                    ),
                                )
                        else:
                            log = Log.model_validate(raw)
                            body = redact(str(log.body.get("stringValue", "")))[:8192]
                            trace, sid = log.traceId.lower(), log.spanId.lower()
                            db.execute(
                                "INSERT OR IGNORE INTO logs VALUES (?,?,?,?,?,?,?,?)",
                                (
                                    stable_id("lg_", [service, log.timeUnixNano, trace, sid, body]),
                                    log.timeUnixNano,
                                    log.severityNumber,
                                    service,
                                    body,
                                    trace,
                                    sid,
                                    json.dumps(redact_values(attributes(log.attributes))),
                                ),
                            )
                    except (ValidationError, TypeError, ValueError):
                        rejected += 1
    key = "rejectedSpans" if signal == "traces" else "rejectedLogRecords"
    return {
        "partialSuccess": {key: str(rejected), "errorMessage": "invalid items" if rejected else ""}
    }
