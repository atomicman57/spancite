import sqlite3

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_ingest import payload

from spancite.store.db import connection, initialize
from spancite.store.ingest import ingest
from spancite.tools.models import Result
from spancite.tools.registry import Tools, cap


def test_readonly_and_spikes(tmp_path):
    path = tmp_path / "tools.db"
    initialize(path)
    p = payload(status={"code": 2, "message": "receiver 429"})
    ingest(path, p, "traces")
    tools = Tools(path)
    before = path.read_bytes()
    with connection(path, readonly=True) as db, pytest.raises(sqlite3.OperationalError):
        db.execute("DELETE FROM spans")
    assert tools.call("search_logs", {"query": "ab"}).error == "invalid_arguments"
    assert tools.call("execute_sql", {"sql": "DELETE FROM spans"}).error == "unknown_tool"
    trace = tools.call("get_trace", {"trace_id": "a" * 32})
    assert trace.items[0].attrs["status_code"] == 2
    spike = tools.call("list_error_spikes", {"start": 0, "end": 10**9, "min_count": 1})
    assert spike.items[0].attrs["observed_count"] == 1
    assert spike.items[0].attrs["baseline_count"] == 0
    deploy = tools.call("correlate_deploys", {"around": 100})
    assert deploy.items[0].attrs["correlation_only"] is True
    assert tools.resolve(trace.items[0].ref) is not None
    assert path.read_bytes() == before


@given(st.dictionaries(st.text(max_size=10), st.integers(), max_size=10))
def test_unknown_arguments_never_execute(tmp_path_factory, args):
    assert Tools(tmp_path_factory.getbasetemp() / "missing.db").call("forbidden", args).error


def test_cap_is_json_not_sliced():
    assert len(cap(Result()).model_dump_json().encode()) <= 8192


def test_critical_path_handles_overlap_and_cycles():
    from spancite.tools.critical_path import critical_path

    def row(key, parent, start, end):
        return dict(span_id=key, parent_span_id=parent, start_ns=start, end_ns=end)

    assert critical_path(
        [row("root", "", 0, 100), row("short", "root", 1, 10), row("long", "root", 10, 90)]
    ) == ["root", "long"]
    assert critical_path([]) == []
    assert len(critical_path([row("a", "b", 0, 10), row("b", "a", 0, 10)])) == 2


def test_search_total_is_not_page_size(tmp_path):
    path = tmp_path / "pages.db"
    initialize(path)
    logs = {
        "resourceLogs": [
            {
                "scopeLogs": [
                    {
                        "logRecords": [
                            {
                                "timeUnixNano": str(1700000000000000000 + i),
                                "body": {"stringValue": "failure observed"},
                            }
                            for i in range(60)
                        ]
                    }
                ]
            }
        ]
    }
    ingest(path, logs, "logs")
    result = Tools(path).call("search_logs", {"query": "failure", "limit": 2})
    assert result.total_matched == 60
    assert len(result.items) == 2
    assert result.truncated
