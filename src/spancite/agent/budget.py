from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import Field

from spancite.providers.base import Usage
from spancite.tools.models import StrictModel


class Limits(StrictModel):
    max_steps: int = Field(default=12, ge=1, le=100)
    max_calls_per_step: int = Field(default=4, ge=1, le=10)
    max_input_tokens: int = Field(default=150000, ge=1)
    max_output_tokens: int = Field(default=16000, ge=1)
    max_cost_usd: float = Field(default=0.5, ge=0)
    wall_clock_seconds: float = Field(default=120.0, gt=0)


@dataclass(slots=True)
class Budget:
    limits: Limits
    clock: Callable[[], float]
    usage: Usage = field(default_factory=Usage)
    started: float = field(init=False)

    def __post_init__(self) -> None:
        self.started = self.clock()

    def exhausted(self) -> str | None:
        for used, limit, reason in (
            (self.usage.input_tokens, self.limits.max_input_tokens, "input_tokens"),
            (self.usage.output_tokens, self.limits.max_output_tokens, "output_tokens"),
            (self.usage.cost_usd, self.limits.max_cost_usd, "cost"),
            (self.clock() - self.started, self.limits.wall_clock_seconds, "wall_clock"),
        ):
            if used >= limit:
                return reason
        return None

    def charge(self, usage: Usage) -> None:
        for key in type(usage).model_fields:
            setattr(self.usage, key, getattr(self.usage, key) + getattr(usage, key))
