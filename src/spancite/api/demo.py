"""Read-only HTTP surface for the bundled offline demo."""

import os
import tempfile
import threading
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, cast

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from spancite.api.app import create_app
from spancite.config import Settings
from spancite.http_security import RateLimiter
from spancite.public_demo import DemoView, build_demo, render_demo_page
from spancite.store.db import connection
from spancite.telemetry import configure_tracing, setup_logging

MAX_BODY_BYTES = 4096
MAX_QUERY_BYTES = 256
MAX_PATH_CHARS = 128
_SECURITY_HEADERS = (
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (
        b"content-security-policy",
        b"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'",
    ),
    (b"cache-control", b"public, max-age=60"),
)


class DemoGuard:
    def __init__(
        self,
        app: ASGIApp,
        burst: int = 20,
        rate: float = 0.5,
        global_burst: int = 60,
        global_rate: float = 5.0,
        max_clients: int = 4096,
        clock: Callable[[], float] | None = None,
    ):
        tick = clock or time.monotonic
        self.app = app
        self.burst = burst
        self.rate = rate
        self.max_clients = max_clients
        self.clock = tick
        self.global_limiter = RateLimiter(tick, capacity=global_burst, rate=global_rate)
        self.clients: dict[str, RateLimiter] = {}
        self.lock = threading.Lock()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def guarded(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.extend(_SECURITY_HEADERS)
                message = {**message, "headers": headers}
            await send(message)

        path = scope.get("path", "")
        query = scope.get("query_string", b"")
        if (
            not isinstance(path, str)
            or len(path) > MAX_PATH_CHARS
            or ".." in path
            or "\\" in path
            or len(query) > MAX_QUERY_BYTES
        ):
            await _reject(guarded, 414, b'{"error":"uri_too_long"}')
            return
        lengths = [
            value for key, value in scope.get("headers", []) if key.lower() == b"content-length"
        ]
        if any(key.lower() == b"transfer-encoding" for key, _value in scope.get("headers", [])):
            await _reject(guarded, 413, b'{"error":"body exceeds cap"}')
            return
        if len(lengths) > 1:
            await _reject(guarded, 400, b'{"error":"bad_request"}')
            return
        if lengths:
            try:
                declared = int(lengths[0])
            except ValueError:
                await _reject(guarded, 400, b'{"error":"bad_request"}')
                return
            if declared < 0 or declared > MAX_BODY_BYTES:
                await _reject(guarded, 413, b'{"error":"body exceeds cap"}')
                return
        if not self.global_limiter.allow() or not self._allow_client(scope):
            await _reject(guarded, 429, b'{"error":"rate_limited"}')
            return
        if scope.get("method") not in ("GET", "HEAD"):
            await _reject(guarded, 405, b'{"error":"method_not_allowed"}')
            return
        await self.app(scope, receive, guarded)

    def _allow_client(self, scope: Scope) -> bool:
        client = scope.get("client")
        host = str(client[0]) if isinstance(client, tuple) and client else "unknown"
        with self.lock:
            limiter = self.clients.get(host)
            if limiter is None:
                if len(self.clients) >= self.max_clients:
                    return False
                limiter = RateLimiter(self.clock, capacity=self.burst, rate=self.rate)
                self.clients[host] = limiter
        return limiter.allow()


def demo_database_path(settings: Settings) -> Path:
    if os.environ.get("SPANCITE_DATABASE"):
        return settings.database
    return Path(tempfile.gettempdir()) / "spancite-demo.db"


def create_demo_app(
    database: Path,
    *,
    burst: int = 20,
    rate: float = 0.5,
    global_burst: int = 60,
    global_rate: float = 5.0,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        setup_logging()
        configure_tracing(None)
        app.state.demo = await build_demo(database)
        yield

    app = FastAPI(
        title="SpanCite offline demo",
        version="0.0.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    def view_of(request: Request) -> DemoView:
        return cast(DemoView, request.app.state.demo)

    @app.get("/healthz")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    def ready() -> dict[str, str]:
        with connection(database, readonly=True) as db:
            db.execute("SELECT count(*) FROM spans").fetchone()
        return {"status": "ready"}

    @app.get("/", response_class=HTMLResponse)
    @app.get("/index.html", response_class=HTMLResponse)
    def page(request: Request) -> HTMLResponse:
        return HTMLResponse(render_demo_page(view_of(request)))

    @app.get("/api/demo")
    @app.get("/demo.json")
    def demo_json(request: Request) -> dict[str, Any]:
        return view_of(request).public_dict()

    app.add_middleware(
        DemoGuard,
        burst=burst,
        rate=rate,
        global_burst=global_burst,
        global_rate=global_rate,
    )
    return app


def application(settings: Settings) -> FastAPI:
    if settings.demo_mode:
        return create_demo_app(demo_database_path(settings))
    return create_app(settings)


async def _reject(send: Send, status: int, body: bytes) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json")],
        }
    )
    await send({"type": "http.response.body", "body": body})
