import asyncio
import json
from html import escape
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from spancite.api.demo import DemoGuard, application, create_demo_app
from spancite.config import Settings
from spancite.public_demo import bundled_scenario, locate_scenario, render_demo_page

ROOT = Path(__file__).resolve().parents[1]


def test_demo_service_matches_committed_replay(tmp_path, monkeypatch):
    monkeypatch.setenv("SPANCITE_PROVIDER", "anthropic")
    monkeypatch.setenv("SPANCITE_MODEL", "claude-sonnet")
    monkeypatch.setenv("SPANCITE_OTLP_ENDPOINT", "http://127.0.0.1:9/v1/traces")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-should-not-leak")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-should-not-leak")
    calls: list[str | None] = []
    monkeypatch.setattr(
        "spancite.api.demo.configure_tracing", lambda endpoint=None: calls.append(endpoint)
    )
    app = create_demo_app(tmp_path / "demo.db")
    with TestClient(app) as client:
        page = client.get("/")
        payload = client.get("/api/demo")
        same = client.get("/demo.json")
        denied = client.post(
            "/v1/traces",
            json={"resourceSpans": []},
            headers={"Authorization": "Bearer local-demo-only"},
        )
        assert page.status_code == 200
        assert page.headers["content-type"].startswith("text/html")
        assert page.headers["x-content-type-options"] == "nosniff"
        assert "default-src 'none'" in page.headers["content-security-policy"]
        assert "<script" not in page.text.lower()
        assert "Offline demo" in page.text
        assert "scripted oracle" in page.text
        assert "not a production deployment" in page.text
        assert "local-demo-only" not in page.text
        assert "sk-test-should-not-leak" not in page.text
        assert "sk-ant-test-should-not-leak" not in page.text
        assert payload.status_code == 200
        body = payload.json()
        assert body["mode"] == "offline-demo"
        assert body["provider"] == "replay"
        assert body["transcript"] == "scripted-oracle"
        assert body["scenario_id"] == "hookrelay-429-storm"
        assert body["report"]["status"] == "complete"
        assert same.json() == body
        assert client.get("/healthz").json() == {"status": "ok"}
        assert client.get("/readyz").json() == {"status": "ready"}
        assert denied.status_code == 405
        view = app.state.demo
        assert page.text == render_demo_page(view)
        quote = view.report.hypotheses[0].claims[0].quote
        assert escape(quote) in page.text
        assert (ROOT / "web" / "index.html").read_text() == page.text
        assert json.loads((ROOT / "web" / "demo.json").read_text()) == body
    assert calls == [None]


def test_demo_guard_limits_requests():
    app = FastAPI()

    @app.get("/healthz")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.add_middleware(DemoGuard, burst=1, rate=0.0, global_burst=10, global_rate=0)
    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200
        limited = client.get("/healthz")
        assert limited.status_code == 429
        assert limited.json()["error"] == "rate_limited"


def test_demo_guard_rejects_writes_and_oversized_requests():
    app = FastAPI()

    @app.get("/healthz")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.add_middleware(DemoGuard, burst=20, rate=1)
    with TestClient(app) as client:
        assert client.post("/healthz").status_code == 405
        long = client.get("/healthz", params={"q": "x" * 300})
        assert long.status_code == 414

    status, body = _invoke(
        app,
        headers=[(b"content-length", b"99999")],
    )
    assert status == 413
    assert b"body exceeds cap" in body
    status, _body = _invoke(
        app,
        headers=[(b"transfer-encoding", b"chunked")],
    )
    assert status == 413
    status, _body = _invoke(app, path="/../../etc/passwd")
    assert status == 414


def test_demo_mode_is_read_only_without_a_token(monkeypatch):
    monkeypatch.delenv("SPANCITE_DATABASE", raising=False)
    monkeypatch.delenv("SPANCITE_BEARER_TOKEN", raising=False)
    app = application(Settings(demo_mode=True))
    paths = {getattr(route, "path", "") for route in app.routes}
    assert "/api/demo" in paths
    assert "/v1/traces" not in paths
    assert "/api/incidents" not in paths


def test_default_application_still_requires_a_token():
    with pytest.raises(ValueError, match="SPANCITE_BEARER_TOKEN"):
        application(Settings(bearer_token=None, demo_mode=False))


def test_demo_mode_flag(monkeypatch):
    monkeypatch.setenv("SPANCITE_DEMO_MODE", "1")
    assert Settings().demo_mode is True


def test_demo_database_is_private_and_never_uses_normal_database(monkeypatch, tmp_path):
    normal = tmp_path / "normal.db"
    normal.write_bytes(b"existing database sentinel")
    monkeypatch.setenv("SPANCITE_DATABASE", str(normal))
    first = application(Settings(demo_mode=True))
    second = application(Settings(demo_mode=True))
    with TestClient(first), TestClient(second):
        a = first.state.demo_database
        b = second.state.demo_database
        assert a != b and a != normal and b != normal
        assert a.parent.stat().st_mode & 0o077 == 0
        assert a.exists() and b.exists()
        assert normal.read_bytes() == b"existing database sentinel"
    assert not a.exists() and not b.exists()


def test_head_routes_have_get_status_headers_and_no_body(tmp_path):
    with TestClient(create_demo_app(tmp_path / "head.db")) as client:
        for path in ["/", "/index.html", "/api/demo", "/demo.json", "/healthz", "/readyz"]:
            get = client.get(path)
            head = client.head(path)
            assert head.status_code == get.status_code == 200
            assert head.headers["content-type"] == get.headers["content-type"]
            assert head.content == b""


def test_client_buckets_evict_idle_and_lru_and_ignore_spoofed_headers():
    tick = [0.0]
    guard = DemoGuard(FastAPI(), burst=1, rate=0, max_clients=2, clock=lambda: tick[0])

    def scope(host, forwarded=b"198.51.100.1"):
        return {"client": (host, 9), "headers": [(b"x-forwarded-for", forwarded)]}

    assert guard._allow_client(scope("a"))
    assert guard._allow_client(scope("b"))
    assert not guard._allow_client(scope("a", b"198.51.100.2"))
    assert guard._allow_client(scope("c"))
    assert list(guard.clients) == ["a", "c"]
    tick[0] = 301
    assert guard._allow_client(scope("d"))
    assert list(guard.clients) == ["d"]
    trusted = DemoGuard(FastAPI(), burst=1, rate=0, trust_forwarded_for=True)
    assert trusted._allow_client(scope("proxy"))
    assert trusted._allow_client(scope("proxy", b"198.51.100.2, 192.0.2.1"))
    assert trusted._allow_client(scope("proxy", b"bad"))
    assert list(trusted.clients) == ["198.51.100.1", "192.0.2.1", "proxy"]


def test_trusted_forwarded_for_uses_the_hop_the_proxy_appended():
    guard = DemoGuard(FastAPI(), burst=1, rate=0, trust_forwarded_for=True)

    def scope(*values):
        return {"client": ("proxy", 9), "headers": [(b"X-Forwarded-For", v) for v in values]}

    assert guard._allow_client(scope(b"192.0.2.7"))
    # A client cannot rotate buckets by prepending addresses, in one field or
    # in a repeated one placed before the proxy's field.
    assert not guard._allow_client(scope(b"198.51.100.9, 192.0.2.7"))
    assert not guard._allow_client(scope(b"198.51.100.8", b"192.0.2.7"))
    # An invalid last hop falls back to the socket peer, never to earlier,
    # client-supplied entries.
    assert guard._allow_client(scope(b"192.0.2.7", b"not-an-ip"))
    assert not guard._allow_client(scope(b"192.0.2.7, not-an-ip"))
    assert list(guard.clients) == ["192.0.2.7", "proxy"]


def test_bundled_scenario_ignores_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    found = bundled_scenario()
    assert found.name == "hookrelay-429-storm"
    assert (found / "incident.json").is_file()


def test_locate_scenario_uses_a_later_root(tmp_path):
    root = tmp_path / "app"
    scenario = root / "scenarios" / "hookrelay-429-storm"
    (scenario / "cassettes").mkdir(parents=True)
    (scenario / "incident.json").write_text("{}")
    package = tmp_path / "elsewhere" / "pkg" / "public_demo.py"
    assert locate_scenario((package, root)) == scenario


def test_missing_scenario_fails_closed(tmp_path):
    with pytest.raises(FileNotFoundError):
        locate_scenario((tmp_path / "missing.py",))


def _invoke(
    app: FastAPI,
    *,
    method: str = "GET",
    path: str = "/healthz",
    query: bytes = b"",
    headers: list[tuple[bytes, bytes]] | None = None,
) -> tuple[int, bytes]:
    status: dict[str, int] = {}
    chunks: list[bytes] = []

    async def receive() -> dict[str, object]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, object]) -> None:
        if message["type"] == "http.response.start":
            code = message["status"]
            if isinstance(code, int):
                status["code"] = code
        elif message["type"] == "http.response.body":
            body = message.get("body", b"")
            if isinstance(body, bytes):
                chunks.append(body)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": query,
        "headers": headers or [],
        "client": ("203.0.113.5", 9),
        "server": ("test", 80),
    }

    asyncio.run(app(scope, receive, send))
    return status["code"], b"".join(chunks)


def test_demo_rate_limit_ignores_ipv6_zone_ids():
    from spancite.api.demo import DemoGuard

    for trusted in (False, True):
        guard = DemoGuard(FastAPI(), burst=1, rate=0, trust_forwarded_for=trusted)

        def scope(zone):
            address = f"fe80::1234%{zone}"
            return {"client": (address, 9), "headers": [(b"x-forwarded-for", address.encode())]}

        assert guard._allow_client(scope("interface-a"))
        assert not guard._allow_client(scope("interface-b"))
        assert not guard._allow_client(
            {"client": ("fe80::1234", 9), "headers": [(b"x-forwarded-for", b"fe80::1234")]}
        )
