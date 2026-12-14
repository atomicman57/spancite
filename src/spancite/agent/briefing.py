from spancite.agent.report import Incident
from spancite.store.db import connection
from spancite.store.json_data import InvalidStoredData, load_attributes
from spancite.tools.models import Evidence, Result
from spancite.tools.registry import Tools, cap


def briefing(incident: Incident, tools: Tools) -> Result:
    spikes = tools.call("list_error_spikes", {"start": incident.start, "end": incident.end})
    deploys = tools.call("correlate_deploys", {"around": incident.start})
    with connection(tools.path, readonly=True) as db:
        rows = db.execute(
            "SELECT * FROM logs WHERE ts_ns BETWEEN ? AND ? AND severity>=17 "
            "ORDER BY severity DESC,ts_ns,log_id LIMIT 20",
            (incident.start, incident.end),
        ).fetchall()
    try:
        attrs = [load_attributes(row["attrs"]) for row in rows]
    except InvalidStoredData:
        return Result(error="invalid_stored_data")
    logs = [
        Evidence(
            kind="log",
            id=row["log_id"],
            text=row["body"][:500],
            ts_ns=row["ts_ns"],
            service=row["service"],
            origin="free_text",
            attrs=values,
        )
        for row, values in zip(rows, attrs, strict=True)
    ]
    items = [*spikes.items, *logs, *deploys.items]
    return cap(Result(items=items, total_matched=len(items)))
