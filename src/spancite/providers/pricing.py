import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from spancite.providers.base import CompletionRequest, CompletionResponse, Provider


class SpendCapExceeded(ValueError):
    pass


@dataclass(slots=True)
class SpendBudget:
    maximum_usd: float
    reserved_usd: float = 0.0
    actual_usd: float = 0.0

    def reserve(self, amount: float) -> None:
        if amount < 0 or self.reserved_usd + amount > self.maximum_usd:
            raise SpendCapExceeded("spend cap reached before dispatch")
        self.reserved_usd += amount


@dataclass(slots=True)
class PricedProvider:
    provider: Provider
    model: str
    prices: dict[str, float]
    budget: SpendBudget
    transcripts: list[dict[str, Any]] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.provider.name

    def estimate_input_tokens(self, request: CompletionRequest) -> int:
        # UTF-8 bytes upper-bound text tokens; allow for wire/schema expansion.
        return 2 * len(request.model_dump_json().encode()) + 4096

    def estimate_cost(self, request: CompletionRequest) -> float:
        return (
            self.estimate_input_tokens(request) * self.prices["input"]
            + request.max_output_tokens * self.prices["output"]
        ) / 1_000_000

    async def complete(
        self, request: CompletionRequest, *, max_cost_usd: float | None = None
    ) -> CompletionResponse:
        upper = self.estimate_cost(request)
        for attempt in range(3):
            if max_cost_usd is not None and (attempt + 1) * upper > max_cost_usd:
                raise SpendCapExceeded("investigation cap reached before retry dispatch")
            self.budget.reserve(upper)
            try:
                response = await self.provider.complete(request)
            except Exception as error:
                # Unknown billed usage remains reserved. Only retry transient failures.
                status = getattr(error, "status_code", None)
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
                continue
            cost = (
                response.usage.input_tokens * self.prices["input"]
                + response.usage.output_tokens * self.prices["output"]
            ) / 1_000_000
            response.usage.cost_usd = cost + attempt * upper
            self.budget.actual_usd += cost
            self.budget.reserved_usd = max(
                self.budget.actual_usd, self.budget.reserved_usd - max(0.0, upper - cost)
            )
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
