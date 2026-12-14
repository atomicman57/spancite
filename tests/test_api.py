import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from spancite.api.app import create_app
from spancite.config import Settings
from spancite.evals.scenario import Scenario
from spancite.store.db import connection, initialize
from spancite.store.investigations import recover


def settings(tmp_path):
    return Settings(database=tmp_path / "api.db", bearer_token=SecretStr("test-only"))


def test_curl_equivalent_replay_e2e(tmp_path):
    config = settings(tmp_path)
    fixture = Scenario(Path("scenarios/synthetic-01-deploy_regression"))
    with TestClient(create_app(config)) as client:
        assert client.get("/readyz").status_code == 200
        assert client.post("/api/incidents", json={}).status_code == 401
        client.headers["Authorization"] = "Bearer test-only"
        for p in fixture.payloads:
            route = "traces" if "resourceSpans" in p else "logs"
            assert client.post("/v1/" + route, json=p).status_code == 200
        assert client.post("/v1/traces", content=b"protobuf").status_code == 415
        assert client.post("/v1/traces", json=[]).status_code == 400
        ident = client.post("/api/incidents", json=fixture.incident.model_dump()).json()[
            "incident_id"
        ]
        response = client.post(f"/api/incidents/{ident}/investigate")
        assert response.status_code == 202
        run_id = response.json()["investigation_id"]
        for _ in range(100):
            data = client.get(f"/api/investigations/{run_id}").json()
            if data["status"] != "running":
                break
            time.sleep(0.01)
        assert data["status"] == "complete"
        assert data["steps"]
        report = client.get(f"/api/incidents/{ident}/report", headers={"Accept": "text/markdown"})
        assert "span:" in report.text
        assert "spancite_investigations_total" in client.get("/metrics").text
        assert client.get("/api/investigations/missing").status_code == 404
        assert client.get("/api/incidents/missing/report").status_code == 404


def test_recovery_and_openapi(tmp_path):
    config = settings(tmp_path)
    initialize(config.database)
    with connection(config.database) as db:
        db.execute("INSERT INTO investigations(investigation_id,status) VALUES ('old','running')")
    assert recover(config.database) == 1
    with connection(config.database) as db:
        assert db.execute("SELECT status FROM investigations").fetchone()[0] == "failed"
    assert create_app(config).openapi() == json.loads(
        Path("tests/snapshots/openapi.json").read_text()
    )
    with pytest.raises(ValueError):
        create_app(Settings(bearer_token=None))
