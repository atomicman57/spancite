import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from spancite.cli import app
from spancite.config import Settings


def test_defaults_and_secret(monkeypatch):
    monkeypatch.setenv("SPANCITE_BEARER_TOKEN", "test-only")
    assert "test-only" not in repr(Settings())
    assert Settings().max_concurrency == 2


def test_invalid_config():
    with pytest.raises(ValidationError):
        Settings(max_concurrency=0)


def test_version():
    assert CliRunner().invoke(app, ["--version"]).output.strip() == "0.0.0"
