import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from spancite.agent.guard import sanitize
from spancite.store.db import connection
from spancite.store.ingest import stable_id
from spancite.store.json_data import InvalidStoredData, load_attributes
from spancite.tools.critical_path import critical_path
from spancite.tools.models import (
    Deploys,
    Evidence,
    GetTrace,
    IncidentReport,
    Result,
    SearchLogs,
    Spikes,
)

INPUTS: dict[str, type[BaseModel]] = {
    "search_logs": SearchLogs,
    "get_trace": GetTrace,
    "list_error_spikes": Spikes,
    "correlate_deploys": Deploys,
    "get_incident_report": IncidentReport,
}
AGENT_TOOLS = tuple(name for name in INPUTS if name != "get_incident_report")


def specs() -> list[dict[str, Any]]:
    return [
        {
            "name": name,
            "description": f"Read-only {name}. Times are Unix nanoseconds.",
            "input_schema": INPUTS[name].model_json_schema(),
        }
        for name in AGENT_TOOLS
    ]


def clean_values(value: Any) -> Any:
    if isinstance(value, str):
        return sanitize(value, 500)
    if isinstance(value, dict):
        return {sanitize(str(k), 200): clean_values(v) for k, v in list(value.items())[:128]}
    if isinstance(value, list):
        return [clean_values(v) for v in value[:50]]
    return value


def cap(result: Result, maximum: int = 8192) -> Result:
    for item in result.items:
        item.text = sanitize(item.text)
        item.service = sanitize(item.service, 200)
        # Sanitize nested attribute strings without changing numeric values.
        item.attrs = clean_values(item.attrs)
    while len(result.model_dump_json().encode()) > maximum and result.items:
        result.items.pop()
        result.truncated = True
        result.hint = "Narrow the query."
    if len(result.model_dump_json().encode()) > maximum:
        return Result(error="result_too_large", truncated=True, hint="Use the HTTP report API.")
    return result


class Tools:
    def __init__(self, path: Path):
        self.path = path

    def call(self, name: str, arguments: dict[str, Any]) -> Result:
        if name not in INPUTS:
            return Result(error="unknown_tool")
        try:
            args = INPUTS[name].model_validate(arguments)
            if isinstance(args, SearchLogs):
                result = self.search_logs(args)
            elif isinstance(args, GetTrace):
                result = self.get_trace(args)
            elif isinstance(args, Spikes):
                result = self.list_error_spikes(args)
            elif isinstance(args, Deploys):
                result = self.correlate_deploys(args)
            else:
                result = Result(error="report is MCP-only")
            return cap(result)
        except InvalidStoredData:
            return Result(error="invalid_stored_data")
        except (ValidationError, ValueError):
            return Result(error="invalid_arguments")

    def search_logs(self, args: SearchLogs) -> Result:
        # Escape the entire query as one FTS phrase. Operators stay literal.
        phrase = '"' + args.query.replace('"', '""') + '"'
        start = args.start
        end = args.end
        if end == 2**63 - 1:
            with connection(self.path, readonly=True) as db:
                end = db.execute("SELECT coalesce(max(ts_ns),0) FROM logs").fetchone()[0]
            if start == 0:
                start = max(0, end - 86400 * 10**9)
        end = min(end, start + 86400 * 10**9)
        sql = (
            "SELECT l.* FROM logs l JOIN logs_fts f ON l.rowid=f.rowid "
            "WHERE logs_fts MATCH ? AND ts_ns BETWEEN ? AND ? AND severity >= ? "
            "AND (? IS NULL OR service=?) AND (? IS NULL OR trace_id=?) "
            "ORDER BY ts_ns,log_id LIMIT ?"
        )
        params = (
            phrase,
            start,
            end,
            args.min_severity,
            args.service,
            args.service,
            args.trace_id,
            args.trace_id,
        )
        with connection(self.path, readonly=True) as db:
            rows = db.execute(sql, (*params, args.limit + 1)).fetchall()
            count_sql = sql.split("ORDER BY", 1)[0].replace("SELECT l.*", "SELECT count(*)")
            total = db.execute(count_sql, params).fetchone()[0]

        items = []
        invalid = False
        for row in rows[: args.limit]:
            try:
                attrs = load_attributes(row["attrs"])
            except InvalidStoredData:
                invalid = True
                continue
            items.append(
                Evidence(
                    kind="log",
                    id=row["log_id"],
                    text=row["body"][:500],
                    ts_ns=row["ts_ns"],
                    service=row["service"],
                    origin="free_text",
                    attrs=attrs,
                )
            )
        return Result(
            items=items,
            total_matched=total,
            truncated=len(rows) > args.limit or invalid,
            error="invalid_stored_data" if invalid else None,
            hint="Partial result: skipped malformed rows." if invalid else "",
        )

    def get_trace(self, args: GetTrace) -> Result:
        with connection(self.path, readonly=True) as db:
            rows = db.execute(
                "SELECT * FROM spans WHERE trace_id=? "
                "ORDER BY status_code DESC,start_ns,span_id LIMIT 201",
                (args.trace_id,),
            ).fetchall()
        valid = []
        invalid = False
        for row in rows[:200]:
            try:
                valid.append((row, load_attributes(row["attrs"])))
            except InvalidStoredData:
                invalid = True
        path = critical_path([dict(row) for row, _ in valid])
        items = []
        for row, values in valid:
            attrs = {
                k: v
                for k, v in values.items()
                if k in ("delivery_id", "attempt")
                or k.startswith(("http.", "db.", "error.", "retry.", "attempt.", "status."))
            }
            attrs["critical_path_estimate"] = row["span_id"] in path
            attrs.update(
                status_code=row["status_code"],
                parent_span_id=row["parent_span_id"],
                duration_ns=row["end_ns"] - row["start_ns"],
            )
            text = f"{row['name']} {row['status_message']} {json.dumps(attrs, sort_keys=True)}"
            items.append(
                Evidence(
                    kind="span",
                    id=f"{row['trace_id']}/{row['span_id']}",
                    text=text[:2000],
                    ts_ns=row["start_ns"],
                    service=row["service"],
                    origin="structured",
                    attrs=attrs,
                )
            )
        return cap(
            Result(
                items=items,
                total_matched=len(rows),
                truncated=len(rows) > 200 or invalid,
                error="invalid_stored_data" if invalid else None,
                hint=("Partial result: skipped malformed rows. " if invalid else "")
                + "Critical path estimate: exclusive-time parent chain "
                + "/".join(path),
            )
        )

    def list_error_spikes(self, args: Spikes) -> Result:
        width = args.end - args.start
        bucket = args.bucket_seconds * 10**9
        with connection(self.path, readonly=True) as db:
            rows = db.execute(
                "SELECT service,name,status_message,(start_ns / ?) * ? AS bucket,"
                "count(*) AS observed,min(trace_id) AS exemplar FROM spans "
                "WHERE start_ns >= ? AND start_ns < ? AND status_code=2 "
                "AND (? IS NULL OR service=?) GROUP BY service,name,status_message,bucket "
                "HAVING count(*) >= ? ORDER BY observed DESC,service,name,bucket LIMIT ?",
                (
                    bucket,
                    bucket,
                    args.start,
                    args.end,
                    args.service,
                    args.service,
                    args.min_count,
                    args.limit + 1,
                ),
            ).fetchall()
            items = []
            for row in rows[: args.limit]:
                baseline = db.execute(
                    "SELECT count(*) FROM spans WHERE service=? AND name=? "
                    "AND status_message=? AND status_code=2 AND start_ns>=? AND start_ns<?",
                    (
                        row["service"],
                        row["name"],
                        row["status_message"],
                        args.start - width,
                        args.start,
                    ),
                ).fetchone()[0]
                attrs = dict(
                    baseline_count=baseline,
                    observed_count=row["observed"],
                    ratio=row["observed"] / max(1, baseline),
                    exemplar_trace_ids=[row["exemplar"]],
                    operation=row["name"],
                )
                text = f"{row['name']} {row['status_message']} {json.dumps(attrs, sort_keys=True)}"
                items.append(
                    Evidence(
                        kind="spike",
                        id=stable_id(
                            "sp_",
                            [
                                args.model_dump(),
                                row["service"],
                                row["name"],
                                row["status_message"],
                                row["bucket"],
                            ],
                        ),
                        text=text[:2000],
                        ts_ns=row["bucket"],
                        service=row["service"],
                        origin="structured",
                        attrs=attrs,
                        source_refs=["trace:" + row["exemplar"]],
                    )
                )
        return cap(Result(items=items, total_matched=len(rows), truncated=len(rows) > args.limit))

    def correlate_deploys(self, args: Deploys) -> Result:
        width = args.window_minutes * 60 * 10**9
        with connection(self.path, readonly=True) as db:
            rows = db.execute(
                "SELECT * FROM deploys WHERE first_seen_ns BETWEEN ? AND ? "
                "AND (? IS NULL OR service=?) ORDER BY first_seen_ns,deploy_id LIMIT 51",
                (args.around - width, args.around + width, args.service, args.service),
            ).fetchall()
            items = []
            for row in rows[:50]:
                rates = {}
                for label, start, end in (
                    ("before", row["first_seen_ns"] - width, row["first_seen_ns"]),
                    ("after", row["first_seen_ns"], row["first_seen_ns"] + width),
                ):
                    rate = db.execute(
                        "SELECT avg(status_code=2) FROM spans WHERE service=? "
                        "AND start_ns>=? AND start_ns<?",
                        (row["service"], start, end),
                    ).fetchone()[0]
                    rates[label] = rate or 0.0
                items.append(
                    Evidence(
                        kind="deploy",
                        id=row["deploy_id"],
                        text=(
                            f"{row['service']} deployed version {row['version']} "
                            f"at {row['first_seen_ns']}"
                        ),
                        ts_ns=row["first_seen_ns"],
                        service=row["service"],
                        origin="structured",
                        attrs={
                            "source": row["source"],
                            "correlation_only": True,
                            "error_rate": rates,
                        },
                    )
                )
        return cap(Result(items=items, total_matched=len(rows), truncated=len(rows) > 50))

    def resolve(self, ref: str) -> Evidence | None:
        kind, _, ident = ref.partition(":")
        if kind == "span":
            trace, _, _sid = ident.partition("/")
            try:
                result = self.get_trace(GetTrace(trace_id=trace))
            except InvalidStoredData:
                return None
            return next((x for x in result.items if x.id == ident), None)
        with connection(self.path, readonly=True) as db:
            if kind == "trace":
                row = db.execute(
                    "SELECT min(start_ns),service FROM spans WHERE trace_id=?", (ident,)
                ).fetchone()
                if row[0] is not None:
                    return Evidence(
                        kind="trace",
                        id=ident,
                        text=ident,
                        ts_ns=row[0],
                        service=row[1],
                        origin="structured",
                    )
            if kind == "log":
                row = db.execute("SELECT * FROM logs WHERE log_id=?", (ident,)).fetchone()
                if row:
                    return Evidence(
                        kind="log",
                        id=ident,
                        text=row["body"][:500],
                        ts_ns=row["ts_ns"],
                        service=row["service"],
                        origin="free_text",
                    )
            if kind == "deploy":
                row = db.execute("SELECT * FROM deploys WHERE deploy_id=?", (ident,)).fetchone()
                if row:
                    return Evidence(
                        kind="deploy",
                        id=ident,
                        text=(
                            f"{row['service']} deployed version {row['version']} "
                            f"at {row['first_seen_ns']}"
                        ),
                        ts_ns=row["first_seen_ns"],
                        service=row["service"],
                        origin="structured",
                    )
        return None
