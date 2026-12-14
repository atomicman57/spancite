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
