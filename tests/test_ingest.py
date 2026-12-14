import gzip
import json

import pytest
from hypothesis import given
from hypothesis import strategies as st

from spancite.otlp.decode import PayloadTooLarge, decode
from spancite.store.db import connection, initialize, prune
from spancite.store.ingest import ingest, redact


def payload(name="delivery", **extra):
    span = dict(
        traceId="A" * 32,
        spanId="B" * 16,
        name=name,
        startTimeUnixNano="100",
        endTimeUnixNano="200",
        kind=2,
        ignored=True,
    )
    span.update(extra)
    return {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": "relay"}},
                        {"key": "service.version", "value": {"stringValue": "v1"}},
                    ]
                },
                "scopeSpans": [{"spans": [span]}],
            }
        ]
    }


def test_ingest_idempotence_and_partial(tmp_path):
    path = tmp_path / "test.db"
    initialize(path)
    for _ in range(2):
        assert ingest(path, payload(), "traces")["partialSuccess"]["rejectedSpans"] == "0"
    assert ingest(path, payload(kind="SERVER"), "traces")["partialSuccess"]["rejectedSpans"] == "1"
    with connection(path) as db:
        assert db.execute("SELECT trace_id FROM spans").fetchall()[0][0] == "a" * 32
        assert db.execute("SELECT count(*) FROM spans").fetchone()[0] == 1
    prune(path, 201)
    with connection(path) as db:
        assert db.execute("SELECT count(*) FROM spans").fetchone()[0] == 0


def test_gzip_cap_and_shape():
    assert decode(gzip.compress(json.dumps(payload()).encode()), compressed=True) == payload()
    with pytest.raises(PayloadTooLarge):
        decode(gzip.compress(b" " * 10000), compressed=True, cap=100)
    with pytest.raises(ValueError):
        decode(b"[]")


@given(st.text(max_size=100))
def test_redact_idempotent(text):
    assert redact(redact(text)) == redact(text)


def test_logs_fts_and_secret_redaction(tmp_path):
    path = tmp_path / "logs.db"
    initialize(path)
    p = {
        "resourceLogs": [
            {
                "scopeLogs": [
                    {
                        "logRecords": [
                            {
                                "timeUnixNano": "100",
                                "body": {
                                    "stringValue": "circuit opened password=secret Bearer private"
                                },
                            }
                        ]
                    }
                ]
            }
        ]
    }
    ingest(path, p, "logs")
    ingest(path, p, "logs")
    with connection(path) as db:
        row = db.execute(
            "SELECT body FROM logs_fts WHERE logs_fts MATCH ?", ('"ircuit"',)
        ).fetchone()
        assert row and "secret" not in row[0] and "private" not in row[0]
        assert db.execute("SELECT count(*) FROM logs").fetchone()[0] == 1


@pytest.mark.parametrize("stamp", [True, 1.5, "1.0", "-1", str(2**64)])
def test_bad_span_timestamps_are_partial_rejections(tmp_path, stamp):
    path = tmp_path / "bad.db"
    initialize(path)
    result = ingest(path, payload(startTimeUnixNano=stamp), "traces")
    assert result["partialSuccess"]["rejectedSpans"] == "1"


def test_truncated_gzip_is_validation_error():
    with pytest.raises(ValueError, match="invalid gzip"):
        decode(gzip.compress(b"{}")[:5], compressed=True)
