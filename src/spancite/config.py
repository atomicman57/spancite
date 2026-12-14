from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SPANCITE_", extra="ignore")
    database: Path = Path("spancite.db")
    replay_directory: Path = Path("scenarios/synthetic-01-deploy_regression/cassettes")
    bearer_token: SecretStr | None = None
    max_body_bytes: int = Field(default=4 * 1024 * 1024, gt=0)
    max_concurrency: int = Field(default=2, ge=1, le=16)
    otlp_endpoint: str | None = None
    log_payloads: bool = False
