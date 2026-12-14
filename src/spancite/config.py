from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SPANCITE_", extra="ignore", env_parse_none_str="null"
    )
    database: Path = Path("spancite.db")
    replay_directory: Path = Path("scenarios/synthetic-01-deploy_regression/cassettes")
    bearer_token: SecretStr | None = None
    max_body_bytes: int = Field(default=4 * 1024 * 1024, gt=0)
    max_concurrency: int = Field(default=2, ge=1, le=16)
    otlp_endpoint: str | None = None
    demo_mode: bool = False
    demo_trust_forwarded_for: bool = False
    provider: Literal["replay", "anthropic", "openai"] = "replay"
    model: str = ""
    prices_file: Path = Path("evals/prices.json")
    max_cost_usd: float = Field(default=0.5, gt=0, allow_inf_nan=False)
    daily_max_cost_usd: float = Field(default=1.0, gt=0, allow_inf_nan=False)
    otlp_requests_per_second: float | None = Field(default=1000.0, gt=0, allow_inf_nan=False)
