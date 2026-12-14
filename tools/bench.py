"""Measured local benchmark; no model/network calls."""

import asyncio
import copy
import hashlib
import json
import platform
import sqlite3
import subprocess
import tempfile
import time
from pathlib import Path

from spancite.evals.runner import load_fixture, trial
from spancite.evals.scenario import Scenario
from spancite.store.db import connection
from spancite.store.ingest import ingest


def main() -> None:
    fixture = Scenario(Path("scenarios/synthetic-01-deploy_regression"))
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "bench.db"
        tools = load_fixture(fixture, path)
        payload = copy.deepcopy(fixture.payloads[0])
        resource = payload["resourceSpans"][0]
        sample = resource["scopeSpans"][0]["spans"][0]
        resource["scopeSpans"][0]["spans"] = [
            dict(sample, traceId=f"{i + 1:032x}", spanId=f"{i + 1:016x}") for i in range(10000)
        ]
        started = time.perf_counter()
        ingest(path, payload, "traces")
        elapsed = time.perf_counter() - started
        with connection(path, readonly=True) as db:
            count = db.execute("SELECT count(*) FROM spans").fetchone()[0]
        latencies = []
        for _ in range(30):
            started = time.perf_counter()
            tools.call(
                "list_error_spikes", {"start": fixture.incident.start, "end": fixture.incident.end}
            )
            latencies.append(time.perf_counter() - started)
        started = time.perf_counter()
        run, grades = asyncio.run(trial(fixture, "replay"))
        trial_seconds = time.perf_counter() - started
        assert grades["passed"], "benchmark replay must pass before publishing measurements"
        source_hash = hashlib.sha256()
        for file in sorted([*Path("src").rglob("*.py"), *Path("tools").glob("*.py")]):
            source_hash.update(str(file).encode() + file.read_bytes())
        result = {
            "source_tree_hash": source_hash.hexdigest(),
            "lock_hash": hashlib.sha256(Path("uv.lock").read_bytes()).hexdigest(),
            "source": "measured local offline benchmark",
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
            "platform": platform.platform(),
            "processor": platform.processor(),
            "hardware": subprocess.check_output(
                ["sysctl", "-n", "machdep.cpu.brand_string"], text=True
            ).strip()
            if platform.system() == "Darwin"
            else platform.machine(),
            "source_commit": subprocess.check_output(
                ["git", "rev-parse", "HEAD"], text=True
            ).strip(),
            "working_tree": "benchmark added after source commit; see PR head for artifact",
            "ingested_spans": 10000,
            "total_spans": count,
            "ingest_seconds": elapsed,
            "spans_per_second": 10000 / elapsed,
            "spike_latency_seconds": latencies,
            "replay_investigation_seconds": trial_seconds,
            "replay_cost_usd": run.usage.cost_usd,
            "replay_passed": grades["passed"],
            "model_quality_measured": False,
        }
        Path("bench/results/local.json").write_text(
            json.dumps(result, sort_keys=True, indent=2) + "\n"
        )


if __name__ == "__main__":
    main()
