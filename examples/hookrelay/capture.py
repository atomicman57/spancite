"""Capture only isolated local hookrelay faults. Never edits the sibling checkout."""

import argparse
import hashlib
import json
import os
import subprocess
import time
import urllib.request
import uuid
from pathlib import Path


def capture(sibling: Path, output: Path, fault: str, image: str) -> None:
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    project = "hookrelay-test-spancite-" + fault + "-" + image
    config = {
        "receivers": {"otlp": {"protocols": {"http": {"endpoint": "0.0.0.0:4318"}}}},
        "exporters": {"file": {"path": "/capture/telemetry.jsonl"}},
        "service": {"pipelines": {"traces": {"receivers": ["otlp"], "exporters": ["file"]}}},
    }
    import yaml

    (output / "collector.yaml").write_text(yaml.safe_dump(config))
    override = {
        "services": {
            s: {"environment": {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector:4318"}}
            for s in ("relay", "worker")
        }
    }
    override["services"]["collector"] = {
        "image": "otel/opentelemetry-collector-contrib:0.167.0",
        "user": "0:0",
        "command": ["--config=/capture/collector.yaml"],
        "volumes": [f"{output}:/capture"],
    }
    (output / "override.yaml").write_text(yaml.safe_dump(override))
    env = os.environ.copy()
    env.update(
        VERSION=image,
        RELAY_API_PORT="0",
        RELAY_POSTGRES_PORT="0",
        RELAY_RECEIVER_PORT="0",
        RELAY_CONCURRENCY="2",
        RELAY_POLL_INTERVAL="50ms",
        RELAY_REAP_EVERY="200ms",
        RELAY_ATTEMPT_TIMEOUT="3s",
        RELAY_SOFT_STOP="1s",
        RELAY_RETRY_SCHEDULE="0s,200ms,200ms,200ms,200ms,200ms,200ms,200ms",
        RELAY_RATE_LIMIT_RPS="1000",
        RELAY_RATE_LIMIT_BURST="1000",
    )
    compose = [
        "docker",
        "compose",
        "-p",
        project,
        "-f",
        str(sibling / "deploy/compose.yaml"),
        "-f",
        str(output / "override.yaml"),
    ]

    def command(*args, timeout=120):
        return subprocess.check_output(
            [*compose, *args], env=env, stderr=subprocess.DEVNULL, text=True, timeout=timeout
        ).strip()

    def sql(statement):
        return command(
            "exec", "-T", "postgres", "psql", "-U", "relay", "-d", "relay", "-Atc", statement
        )

    key = "capture-local-" + uuid.uuid4().hex

    def http(base, path, body, auth=False):
        data = json.dumps(body).encode() if not isinstance(body, str) else body.encode()
        headers = {"Content-Type": "application/json", "Idempotency-Key": uuid.uuid4().hex}
        if auth:
            headers["Authorization"] = "Bearer " + key
        req = urllib.request.Request(base + path, data=data, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as response:
            raw = response.read()
            return json.loads(raw) if raw else None

    def wait_for(test, seconds=40):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if test():
                return
            time.sleep(0.1)
        raise RuntimeError("local fault assertion timed out: " + fault)

    provenance = {
        "fault": fault,
        "source_commit": subprocess.check_output(
            ["git", "-C", str(sibling), "rev-parse", "HEAD"], text=True
        ).strip(),
        "assertions": [],
        "runtime_version": subprocess.check_output(
            ["docker", "run", "--rm", "hookrelay:" + image, "--version"], text=True
        ).strip(),
    }
    try:
        command("up", "-d", "--wait", "--wait-timeout", "120")
        api = "http://127.0.0.1:" + command("port", "relay", "8080").rsplit(":", 1)[-1]
        receiver = "http://127.0.0.1:" + command("port", "fakereceiver", "9090").rsplit(":", 1)[-1]
        digest = hashlib.sha256(key.encode()).hexdigest()
        tenant = sql(
            "INSERT INTO tenants(name,api_key_hash) "
            f"VALUES ('capture',decode('{digest}','hex')) RETURNING id"
        ).splitlines()[0]
        endpoint = http(api, "/v1/endpoints", {"url": "http://fakereceiver:9090/hook"}, True)
        http(receiver, "/admin/secret", endpoint["secret"])
        start = time.time_ns()
        mode = (
            "429"
            if fault == "429"
            else "500"
            if fault == "500"
            else "slow"
            if fault == "worker"
            else "ok"
        )
        http(receiver, "/admin/mode", {"mode": mode, "retry_after": "1", "delay": "20s"})
        locker = None
        if fault == "lock":
            locker = subprocess.Popen(
                [
                    *compose,
                    "exec",
                    "-T",
                    "postgres",
                    "psql",
                    "-U",
                    "relay",
                    "-d",
                    "relay",
                    "-c",
                    f"BEGIN; SELECT id FROM endpoints WHERE id='{endpoint['id']}' FOR UPDATE; "
                    "SELECT pg_sleep(3); COMMIT;",
                ],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            time.sleep(0.3)
        for _ in range(10):
            http(
                api, "/v1/messages", {"event_type": "capture", "payload": {"synthetic": True}}, True
            )
        if fault in ("429", "500"):
            wait_for(
                lambda: (
                    sql(
                        "SELECT circuit_open_until>now() FROM endpoints "
                        f"WHERE id='{endpoint['id']}'"
                    )
                    == "t"
                )
            )
            provenance["assertions"].append("receiver fault opened circuit")
        elif fault == "worker":
            workers = command("ps", "-q", "worker").splitlines()
            victim = workers[0]
            hostname = subprocess.check_output(
                ["docker", "inspect", "--format", "{{.Config.Hostname}}", victim], text=True
            ).strip()
            wait_for(
                lambda: (
                    int(
                        sql(
                            "SELECT count(*) FROM deliveries WHERE state='running' "
                            f"AND locked_by LIKE '{hostname}-%'"
                        )
                    )
                    > 0
                )
            )
            command("kill", "-s", "SIGKILL", "worker")
            http(receiver, "/admin/mode", {"mode": "ok"})
            wait_for(
                lambda: (
                    int(
                        sql(
                            "SELECT count(*) FROM deliveries "
                            "WHERE message_id IN (SELECT id FROM messages "
                            f"WHERE tenant_id='{tenant}') "
                            "AND state<>'succeeded'"
                        )
                    )
                    == 0
                )
            )
            provenance["assertions"].append(
                "workers SIGKILL while leases active; all tenant deliveries recovered"
            )
        else:
            if locker:
                assert locker.wait(timeout=10) == 0
            wait_for(
                lambda: (
                    int(
                        sql(
                            "SELECT count(*) FROM deliveries "
                            "WHERE message_id IN (SELECT id FROM messages "
                            f"WHERE tenant_id='{tenant}') "
                            "AND state<>'succeeded'"
                        )
                    )
                    == 0
                )
            )
            provenance["assertions"].append(
                "endpoint FOR UPDATE held for 3 seconds; delivery resumed"
            )
        time.sleep(6)
        provenance.update(start_ns=start, end_ns=time.time_ns())
        # Logs remain private until the explicit scrub/export step.
        (output / "logs.txt").write_text(
            command("logs", "--no-color", "--no-log-prefix", "relay", "worker")
        )
        (output / "provenance.json").write_text(json.dumps(provenance, indent=2) + "\n")
        print(f"Captured {fault}: {len(provenance['assertions'])} local assertions passed")
    finally:
        command("down", "-v", "--remove-orphans")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("sibling", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--fault", choices=["429", "500", "worker", "lock"], required=True)
    parser.add_argument("--image", default="spancite-capture")
    args = parser.parse_args()
    capture(args.sibling, args.output, args.fault, args.image)
