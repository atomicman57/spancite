import hashlib
import hmac
import threading
import time
from collections.abc import Callable
from contextvars import ContextVar

from starlette.types import ASGIApp, Message, Receive, Scope, Send

auth_identity: ContextVar[str] = ContextVar("auth_identity", default="stdio")


class BearerMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        token: str | tuple[str, ...],
        max_body_bytes: int = 4 * 1024 * 1024,
        otlp_requests_per_second: float | None = 1000.0,
    ):
        if not token:
            raise ValueError("HTTP requires a non-empty bearer token")
        self.app = app
        self.tokens = (token,) if isinstance(token, str) else token
        self.max_body_bytes = max_body_bytes
        self.limiters = {
            hashlib.sha256(t.encode()).hexdigest(): RateLimiter(time.monotonic) for t in self.tokens
        }

        self.otlp_limiters = (
            {
                identity: RateLimiter(
                    time.monotonic,
                    capacity=max(1, int(otlp_requests_per_second)),
                    rate=otlp_requests_per_second,
                )
                for identity in self.limiters
            }
            if otlp_requests_per_second is not None
            else {}
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and (
            scope.get("path") not in ("/healthz", "/readyz") or scope.get("method") == "POST"
        ):
            headers = dict(scope.get("headers", []))
            matched = next(
                (
                    t
                    for t in self.tokens
                    if hmac.compare_digest(
                        headers.get(b"authorization", b""), ("Bearer " + t).encode()
                    )
                ),
                None,
            )
            if matched is None:
                await send(
                    {
                        "type": "http.response.start",
                        "status": 401,
                        "headers": [(b"content-type", b"application/json")],
                    }
                )
                await send({"type": "http.response.body", "body": b'{"error":"unauthorized"}'})
                return
            identity = hashlib.sha256(matched.encode()).hexdigest()
            otlp = scope.get("path") in ("/v1/traces", "/v1/logs")
            limiter = self.otlp_limiters.get(identity) if otlp else self.limiters[identity]
            if limiter is not None and not limiter.allow():
                await self.reject(send, 429, b'{"error":"rate_limited"}')
                return
            if scope.get("method") == "POST" and not otlp:
                chunks = []
                size = 0
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return
                    chunk = message.get("body", b"")
                    size += len(chunk)
                    if size > self.max_body_bytes:
                        await self.reject(send, 413, b'{"error":"body exceeds cap"}')
                        return
                    chunks.append(chunk)
                    if not message.get("more_body", False):
                        break

                original_receive = receive
                delivered = False

                async def buffered() -> Message:
                    nonlocal delivered
                    if delivered:
                        return await original_receive()
                    delivered = True
                    return {"type": "http.request", "body": b"".join(chunks), "more_body": False}

                receive = buffered
            reset = auth_identity.set(identity)
            try:
                await self.app(scope, receive, send)
            finally:
                auth_identity.reset(reset)
            return
        await self.app(scope, receive, send)

    @staticmethod
    async def reject(send: Send, status: int, body: bytes) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        await send({"type": "http.response.body", "body": body})


class RateLimiter:
    def __init__(self, clock: Callable[[], float], capacity: int = 60, rate: float = 1.0):
        self.clock = clock
        self.capacity = capacity
        self.rate = rate
        self.tokens = float(capacity)
        self.last = clock()
        self.lock = threading.Lock()

    def allow(self) -> bool:
        with self.lock:
            now = self.clock()
            self.tokens = min(self.capacity, self.tokens + (now - self.last) * self.rate)
            self.last = now
            if self.tokens < 1:
                return False
            self.tokens -= 1
            return True
