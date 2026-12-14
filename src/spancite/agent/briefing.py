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
    logs = []
    invalid = False
    for row in rows:
        try:
            attrs = load_attributes(row["attrs"])
        except InvalidStoredData:
            invalid = True
            continue
        logs.append(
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
    items = [*spikes.items, *logs, *deploys.items]
    return cap(
        Result(
            items=items,
            total_matched=spikes.total_matched + len(rows) + deploys.total_matched,
            truncated=invalid
            or bool(spikes.error or deploys.error)
            or spikes.truncated
            or deploys.truncated,
            error="invalid_stored_data" if invalid else spikes.error or deploys.error,
            hint="Partial result: skipped malformed rows."
            if invalid
            else "; ".join(
                f"{name}: {result.error or result.hint or 'truncated'}"
                for name, result in (("list_error_spikes", spikes), ("correlate_deploys", deploys))
                if result.error or result.truncated
            ),
        )
    )
