import hmac
import threading
from collections.abc import Callable

from starlette.types import ASGIApp, Receive, Scope, Send


class BearerMiddleware:
    def __init__(self, app: ASGIApp, token: str):
        if not token:
            raise ValueError("HTTP requires a non-empty bearer token")
        self.app = app
        self.token = token

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("path") not in ("/healthz", "/readyz"):
            headers = dict(scope.get("headers", []))
            expected = ("Bearer " + self.token).encode()
            if not hmac.compare_digest(headers.get(b"authorization", b""), expected):
                await send(
                    {
                        "type": "http.response.start",
                        "status": 401,
                        "headers": [(b"content-type", b"application/json")],
                    }
                )
                await send({"type": "http.response.body", "body": b'{"error":"unauthorized"}'})
                return
        await self.app(scope, receive, send)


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
