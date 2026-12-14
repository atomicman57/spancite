import asyncio
import json
import math
import random
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

from spancite.providers.base import CompletionRequest, CompletionResponse, Provider
from spancite.store.db import connection


class SpendCapExceeded(ValueError):
    pass


def utc_day() -> date:
    return datetime.now(UTC).date()


def estimate_input_tokens(request: CompletionRequest) -> int:
    # Admission estimate only. Reservations retain a conservative byte bound.
    return math.ceil(len(request.model_dump_json().encode()) / 4)


@dataclass(slots=True)
class SpendBudget:
    maximum_usd: float
    reserved_usd: float = 0.0
    actual_usd: float = 0.0
    daily: bool = False
    today: Callable[[], date] = utc_day
    database: Path | None = None
    day: date = field(init=False)
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def __post_init__(self) -> None:
        if not math.isfinite(self.maximum_usd) or self.maximum_usd <= 0:
            raise ValueError("spend cap must be finite and positive")
        self.day = self.today()
        if self.database is not None:
            if not self.daily:
                raise ValueError("persistent budgets must be daily")
            self.database.parent.mkdir(parents=True, exist_ok=True)
            with connection(self.database) as db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS daily_spend ("
                    "day TEXT PRIMARY KEY, reserved REAL NOT NULL, actual REAL NOT NULL)"
                )
                row = db.execute(
                    "SELECT reserved, actual FROM daily_spend WHERE day=?", (self.day.isoformat(),)
                ).fetchone()
                if row:
                    self.reserved_usd, self.actual_usd = row

    def _rollover(self) -> None:
        current = self.today()
        if self.daily and current > self.day:
            self.day = current
            self.reserved_usd = self.actual_usd = 0.0

    def _persist(self, amount: float, *, day: date, cost: float | None = None) -> None:
        assert self.database is not None
        with connection(self.database) as db:
            db.execute("BEGIN IMMEDIATE")
            key = day.isoformat()
            db.execute("INSERT OR IGNORE INTO daily_spend VALUES (?, 0, 0)", (key,))
            reserved, actual = db.execute(
                "SELECT reserved, actual FROM daily_spend WHERE day=?", (key,)
            ).fetchone()
            if cost is None:
                if reserved + amount > self.maximum_usd:
                    raise SpendCapExceeded("spend cap reached before dispatch")
                reserved += amount
            else:
                actual += cost
                reserved = max(actual, reserved - max(0.0, amount - cost))
            db.execute(
                "UPDATE daily_spend SET reserved=?, actual=? WHERE day=?", (reserved, actual, key)
            )
            if day == self.day:
                self.reserved_usd, self.actual_usd = reserved, actual

    def check(self, amount: float) -> None:
        with self.lock:
            self._rollover()
            reserved = self.reserved_usd
            if self.database is not None:
                with connection(self.database, readonly=True) as db:
                    row = db.execute(
                        "SELECT reserved FROM daily_spend WHERE day=?", (self.day.isoformat(),)
                    ).fetchone()
                    reserved = row[0] if row else 0.0
            if reserved + amount > self.maximum_usd:
                raise SpendCapExceeded("spend cap reached before retry wait")

    def reserve(self, amount: float) -> date:
        with self.lock:
            self._rollover()
            if not math.isfinite(amount) or amount < 0:
                raise ValueError("reservation must be finite and nonnegative")
            if self.database is not None:
                self._persist(amount, day=self.day)
                return self.day
            if self.reserved_usd + amount > self.maximum_usd:
                raise SpendCapExceeded("spend cap reached before dispatch")
            self.reserved_usd += amount
            return self.day

    def settle(self, upper: float, cost: float, day: date) -> None:
        with self.lock:
            self._rollover()
            if self.database is not None:
                self._persist(upper, day=day, cost=cost)
                return
            # A call belongs to its dispatch day; it cannot refund today's reservations.
            if day == self.day:
                self.actual_usd += cost
                self.reserved_usd = max(self.actual_usd, self.reserved_usd - max(0.0, upper - cost))


@dataclass(slots=True)
class PricedProvider:
    provider: Provider
    model: str
    prices: dict[str, float]
    budget: SpendBudget
    transcripts: list[dict[str, Any]] = field(default_factory=list)

    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    jitter: Callable[[float, float], float] = random.uniform
    wall_time: Callable[[], float] = time.time

    @property
    def name(self) -> str:
        return self.provider.name

    def estimate_input_tokens(self, request: CompletionRequest) -> int:
        return estimate_input_tokens(request)

    def estimate_cost(self, request: CompletionRequest) -> float:
        return (
            self.estimate_input_tokens(request) * self.prices["input"]
            + request.max_output_tokens * self.prices["output"]
        ) / 1_000_000

    def reservation_cost(self, request: CompletionRequest) -> float:
        # UTF-8 bytes upper-bound text tokens; allow for wire/schema expansion.
        upper = 2 * len(request.model_dump_json().encode()) + 4096
        return (
            upper * self.prices["input"] + request.max_output_tokens * self.prices["output"]
        ) / 1_000_000

    def retry_delay(self, error: Exception, attempt: int) -> float:
        delay = self.jitter(0.0, 2.0**attempt)
        response = getattr(error, "response", None)
        headers = getattr(response, "headers", None) or getattr(error, "headers", {})
        value = headers.get("retry-after")
        if value is not None:
            try:
                retry_after = float(value)
            except (ValueError, TypeError):
                try:
                    retry_after = parsedate_to_datetime(value).timestamp() - self.wall_time()
                except (ValueError, TypeError, OverflowError):
                    retry_after = 0.0
            if math.isfinite(retry_after):
                delay = max(delay, retry_after)
        return min(30.0, delay)

    async def complete(
        self,
        request: CompletionRequest,
        *,
        max_cost_usd: float | None = None,
        remaining_seconds: float | None = None,
    ) -> CompletionResponse:
        started = time.monotonic()
        upper = self.reservation_cost(request)
        for attempt in range(3):
            if (
                max_cost_usd is not None
                and attempt * upper + self.estimate_cost(request) > max_cost_usd
            ):
                raise SpendCapExceeded("investigation cap reached before retry dispatch")
            day = self.budget.reserve(upper)
            try:
                response = await self.provider.complete(request)
            except Exception as error:
                # Unknown billed usage remains reserved. Only retry transient failures.
                status = getattr(error, "status_code", None) or getattr(
                    getattr(error, "response", None), "status_code", None
                )
                try:
                    import httpx
                except ImportError:
                    transport_error = False
                else:
                    transport_error = isinstance(error.__cause__, httpx.TransportError)
                transient = (
                    isinstance(error, (TimeoutError, ConnectionError))
                    or transport_error
                    or status
                    in (
                        408,
                        409,
                        429,
                        500,
                        502,
                        503,
                        504,
                    )
                )
                if attempt == 2 or not transient:
                    raise
                delay = self.retry_delay(error, attempt)
                if remaining_seconds is not None and delay >= (
                    remaining_seconds - (time.monotonic() - started)
                ):
                    raise TimeoutError(
                        "retry delay exceeds remaining investigation time"
                    ) from error
                if (
                    max_cost_usd is not None
                    and (attempt + 1) * upper + self.estimate_cost(request) > max_cost_usd
                ):
                    raise SpendCapExceeded("investigation cap reached before retry wait") from error
                self.budget.check(upper)
                await self.sleep(delay)
                continue
            cost = (
                response.usage.input_tokens * self.prices["input"]
                + response.usage.output_tokens * self.prices["output"]
            ) / 1_000_000
            response.usage.cost_usd = cost + attempt * upper
            self.budget.settle(upper, cost, day)
            self.transcripts.append(
                {
                    "request": request.model_dump(mode="json"),
                    "response": response.model_dump(mode="json"),
                }
            )
            if cost > upper:
                raise SpendCapExceeded("provider exceeded reservation; stop and review pricing")
            return response
        raise AssertionError("unreachable retry state")


def load_prices(path: Path, model: str, today: date) -> dict[str, float]:
    data = json.loads(path.read_text())
    age = (today - date.fromisoformat(data["as_of"])).days
    if not 0 <= age <= 90:
        raise ValueError("price table is stale or future-dated; review official pricing")
    prices: dict[str, float] = data["models"][model]
    if any(value <= 0 for value in prices.values()):
        raise ValueError("prices must be positive")
    return prices
