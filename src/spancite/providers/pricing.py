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

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        # Reserve a conservative byte-based upper bound plus protocol overhead.
        # Reservations are never returned, including on failed/time-out requests.
        input_bound = 2 * len(request.model_dump_json().encode()) + 4096
        upper = (
            input_bound * self.prices["input"] + request.max_output_tokens * self.prices["output"]
        ) / 1_000_000
        self.budget.reserve(upper * 3)
        response = await self.provider.complete(request)
        cost = (
            response.usage.input_tokens * self.prices["input"]
            + response.usage.output_tokens * self.prices["output"]
        ) / 1_000_000
        response.usage.cost_usd = cost
        self.budget.actual_usd += cost
        self.transcripts.append(
            {
                "request": request.model_dump(mode="json"),
                "response": response.model_dump(mode="json"),
            }
        )
        if cost > upper:
            raise SpendCapExceeded("provider exceeded reservation; stop and review pricing")
        return response


def load_prices(path: Path, model: str, today: date) -> dict[str, float]:
    data = json.loads(path.read_text())
    age = (today - date.fromisoformat(data["as_of"])).days
    if not 0 <= age <= 90:
        raise ValueError("price table is stale or future-dated; review official pricing")
    prices: dict[str, float] = data["models"][model]
    if any(value <= 0 for value in prices.values()):
        raise ValueError("prices must be positive")
    return prices
