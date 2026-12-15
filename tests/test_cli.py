import json

from typer.testing import CliRunner

from spancite.cli import app


def test_eval_prints_actual_cost(monkeypatch, tmp_path):
    async def evaluate(*args):
        return {"passed": 2, "total": 3, "cost_usd": 0.125}

    monkeypatch.setattr("spancite.evals.runner.evaluate", evaluate)
    output = tmp_path / "eval.json"
    result = CliRunner().invoke(
        app, ["eval", "run", "--provider", "oracle", "--output", str(output)]
    )
    assert result.exit_code == 0, result.output
    assert "2/3 passed; $0.125000;" in result.output
    assert json.loads(output.read_text())["cost_usd"] == 0.125


def test_eval_shows_sub_cent_costs(monkeypatch, tmp_path):
    async def evaluate(*args):
        return {"passed": 1, "total": 1, "cost_usd": 0.000003}

    monkeypatch.setattr("spancite.evals.runner.evaluate", evaluate)
    result = CliRunner().invoke(
        app, ["eval", "run", "--provider", "oracle", "--output", str(tmp_path / "e.json")]
    )
    assert result.exit_code == 0, result.output
    assert "1/1 passed; $0.000003;" in result.output
