import json
from pathlib import Path

from spancite.agent.loop import Investigation
from spancite.store.db import connection


def recover(path: Path) -> int:
    with connection(path) as db:
        cursor = db.execute(
            "UPDATE investigations SET status='failed', "
            "verification=? WHERE status IN ('running','queued')",
            (json.dumps({"error": "interrupted"}),),
        )
        return cursor.rowcount


def persist(path: Path, ident: str, run: Investigation, finished_ns: int) -> None:
    verification = {"raw_invalid": run.raw.invalid if run.raw else 0, "outcome": run.outcome}
    with connection(path) as db:
        db.execute(
            "UPDATE investigations SET status=?,usage=?,report=?,verification=?,finished_ns=? "
            "WHERE investigation_id=?",
            (
                run.report.status,
                run.usage.model_dump_json(),
                run.report.model_dump_json(),
                json.dumps(verification),
                finished_ns,
                ident,
            ),
        )
        for index, step in enumerate(run.steps):
            db.execute(
                "INSERT INTO steps VALUES (?,?,?,?,?,?,?,?,?)",
                (ident, index, step["kind"], step["name"], "{}", json.dumps(step), 0, 0, 0),
            )
        for ref, item in run.ledger.items.items():
            db.execute(
                "INSERT OR IGNORE INTO evidence VALUES (?,?,?,?)", (ident, ref, item.kind, 0)
            )
