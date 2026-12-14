import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path


def initialize(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with connection(path) as db:
        db.executescript(files("spancite.store").joinpath("schema.sql").read_text())


@contextmanager
def connection(path: Path, *, readonly: bool = False) -> Iterator[sqlite3.Connection]:
    db = sqlite3.connect(
        path.resolve().as_uri() + "?mode=ro" if readonly else str(path), uri=readonly, timeout=5
    )
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    if readonly:
        db.execute("PRAGMA query_only=ON")
    try:
        with db:
            yield db
    finally:
        db.close()


def prune(path: Path, older_than: int) -> None:
    with connection(path) as db:
        db.execute("DELETE FROM spans WHERE end_ns < ?", (older_than,))
        db.execute("DELETE FROM logs WHERE ts_ns < ?", (older_than,))
        db.execute("DELETE FROM deploys WHERE first_seen_ns < ?", (older_than,))
