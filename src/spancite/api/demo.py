"""Read-only HTTP surface for the bundled offline demo."""

import tempfile
import threading
import time
from collections import OrderedDict
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from ipaddress import ip_address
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
        idle_seconds: float = 300,
        trust_forwarded_for: bool = False,
    ):
        tick = clock or time.monotonic
        self.app = app
        self.burst = burst
        self.rate = rate
        self.max_clients = max_clients
        self.clock = tick
        self.global_limiter = RateLimiter(tick, capacity=global_burst, rate=global_rate)
        self.clients: OrderedDict[str, RateLimiter] = OrderedDict()
        self.idle_seconds = idle_seconds
        self.trust_forwarded_for = trust_forwarded_for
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
            if message["type"] == "http.response.body" and scope.get("method") == "HEAD":
                message = {**message, "body": b""}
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
        if self.trust_forwarded_for:
            # The trusted proxy appends the address it accepted the connection
            # from, so only the last hop is not client-controlled. Repeated
            # fields form one comma-separated list (RFC 9110 section 5.3).
            forwarded = b",".join(
                value
                for key, value in scope.get("headers", [])
                if key.lower() == b"x-forwarded-for"
            )
            try:
                host = str(ip_address(forwarded.rsplit(b",", 1)[-1].decode().strip()))
            except ValueError:
                pass
        # Zone IDs describe a local interface, not a different client address.
        host = host.split("%", 1)[0]
        with self.lock:
            now = self.clock()
            while self.clients:
                oldest = next(iter(self.clients))
                if now - self.clients[oldest].last < self.idle_seconds:
                    break
                self.clients.popitem(last=False)
            limiter = self.clients.get(host)
            if limiter is None:
                if len(self.clients) >= self.max_clients:
                    self.clients.popitem(last=False)
                limiter = RateLimiter(self.clock, capacity=self.burst, rate=self.rate)
                self.clients[host] = limiter
            self.clients.move_to_end(host)
            return limiter.allow()


def create_demo_app(
    database: Path | None = None,
    *,
    burst: int = 20,
    rate: float = 0.5,
    global_burst: int = 60,
    global_rate: float = 5.0,
    trust_forwarded_for: bool = False,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        setup_logging()
        configure_tracing(None)
        with tempfile.TemporaryDirectory(prefix="spancite-demo-") as directory:
            app.state.demo_database = database or Path(directory) / "demo.db"
            app.state.demo = await build_demo(app.state.demo_database)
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

    @app.api_route("/healthz", methods=["GET", "HEAD"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.api_route("/readyz", methods=["GET", "HEAD"])
    def ready() -> dict[str, str]:
        with connection(app.state.demo_database, readonly=True) as db:
            db.execute("SELECT count(*) FROM spans").fetchone()
        return {"status": "ready"}

    @app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
    @app.api_route("/index.html", methods=["GET", "HEAD"], response_class=HTMLResponse)
    def page(request: Request) -> HTMLResponse:
        return HTMLResponse(render_demo_page(view_of(request)))

    @app.api_route("/api/demo", methods=["GET", "HEAD"])
    @app.api_route("/demo.json", methods=["GET", "HEAD"])
    def demo_json(request: Request) -> dict[str, Any]:
        return view_of(request).public_dict()

    app.add_middleware(
        DemoGuard,
        burst=burst,
        rate=rate,
        global_burst=global_burst,
        global_rate=global_rate,
        trust_forwarded_for=trust_forwarded_for,
    )
    return app


def application(settings: Settings) -> FastAPI:
    if settings.demo_mode:
        return create_demo_app(trust_forwarded_for=settings.demo_trust_forwarded_for)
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
