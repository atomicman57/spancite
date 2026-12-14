import typer

from spancite import __version__
from spancite.config import Settings

app = typer.Typer(no_args_is_help=True)


@app.callback(invoke_without_command=True)
def main(version: bool = typer.Option(False, "--version")) -> None:
    if version:
        typer.echo(__version__)
        raise typer.Exit()


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8080) -> None:
    import uvicorn

    from spancite.api.demo import application
    from spancite.config import Settings

    settings = Settings()
    uvicorn.run(application(settings), host=host, port=port, proxy_headers=not settings.demo_mode)


@app.command()
def ingest(file: str, database: str | None = None) -> None:
    import json
    from pathlib import Path

    from spancite.store.db import initialize
    from spancite.store.ingest import ingest as store_ingest

    path = Path(database) if database else Settings().database
    initialize(path)
    for line in Path(file).read_text().splitlines():
        payload = json.loads(line)
        typer.echo(
            json.dumps(
                store_ingest(path, payload, "traces" if "resourceSpans" in payload else "logs")
            )
        )


@app.command()
def investigate(
    scenario: str = "scenarios/synthetic-01-deploy_regression",
    database: str | None = None,
    provider: str = "replay",
    model: str = "",
) -> None:
    import asyncio
    import time
    from pathlib import Path

    from spancite.agent.loop import investigate as run
    from spancite.agent.render import markdown
    from spancite.evals.scenario import Scenario
    from spancite.providers.base import Provider
    from spancite.providers.replay import ReplayProvider
    from spancite.tools.registry import Tools

    selected: Provider
    fixture = Scenario(Path(scenario))
    if provider == "replay":
        selected = ReplayProvider(fixture.path / "cassettes")
    elif provider == "anthropic":
        from spancite.providers.anthropic import AnthropicProvider

        selected = AnthropicProvider(model)
    elif provider == "openai":
        from spancite.providers.openai import OpenAIProvider

        selected = OpenAIProvider(model)
    else:
        raise typer.BadParameter("provider must be replay, anthropic, or openai")
    if provider != "replay":
        from datetime import date

        from spancite.providers.pricing import PricedProvider, SpendBudget, load_prices

        selected = PricedProvider(
            selected,
            model,
            load_prices(Path("evals/prices.json"), model, date.today()),
            SpendBudget(fixture.truth.budgets.max_cost_usd),
        )
    result = asyncio.run(
        run(
            fixture.incident,
            Tools(Path(database) if database else Settings().database),
            selected,
            fixture.truth.budgets,
            time.monotonic,
        )
    )
    typer.echo(markdown(result.report))
    if result.report.status in ("failed", "budget_exhausted"):
        raise typer.Exit(1)


@app.command()
def prune(older_than: int, database: str | None = None) -> None:
    from pathlib import Path

    from spancite.store.db import prune as prune_store

    prune_store((Path(database) if database else Settings().database), older_than)


@app.command()
def mcp(database: str | None = None, transport: str = "stdio", port: int = 8081) -> None:
    from pathlib import Path

    from spancite.config import Settings
    from spancite.mcp_server import create_server, http_app

    server = create_server(Path(database) if database else Settings().database)
    if transport == "stdio":
        server.run()
    elif transport == "streamable-http":
        import uvicorn

        settings = Settings()
        token = settings.bearer_token.get_secret_value() if settings.bearer_token else ""
        uvicorn.run(http_app(server, token), host="127.0.0.1", port=port)
    else:
        raise typer.BadParameter("transport must be stdio or streamable-http")


eval_app = typer.Typer(no_args_is_help=True)
app.add_typer(eval_app, name="eval")


@eval_app.command("run")
def eval_run(
    provider: str = "replay",
    live: bool = False,
    k: int = 5,
    max_usd: float = 1.0,
    output: str = "evals/current.json",
    check: bool = True,
) -> None:
    import asyncio
    import json
    from pathlib import Path

    from spancite.evals.gates import offline_gate
    from spancite.evals.runner import evaluate

    if live:
        from spancite.evals.live import run_live

        raise typer.Exit(
            asyncio.run(run_live(Path("scenarios"), Path(output), k=k, max_usd=max_usd))
        )
    if provider not in ("replay", "oracle", "heuristic", "hallucinator", "injection-compliant"):
        raise typer.BadParameter("unknown offline baseline")
    result = asyncio.run(evaluate(Path("scenarios"), provider))
    Path(output).write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
    if check and provider == "replay":
        offline_gate(result, json.loads(Path("evals/baseline.replay.json").read_text()))
    typer.echo(
        f"{result['passed']}/{result['total']} passed; ${result['cost_usd']:.4f}; "
        "synthetic software proof only"
    )


@eval_app.command("record")
def eval_record() -> None:
    import runpy

    runpy.run_path("tools/record_synthetic.py", run_name="__main__")
    typer.echo("Recorded synthetic scripted cassettes. No live model calls.")


@eval_app.command("diff")
def eval_diff(before: str, after: str) -> None:
    import json
    from pathlib import Path

    from spancite.evals.diff import diff

    typer.echo(
        json.dumps(
            diff(json.loads(Path(before).read_text()), json.loads(Path(after).read_text())),
            sort_keys=True,
            indent=2,
        )
    )


@eval_app.command("check-fresh")
def eval_fresh(max_age_days: int = 14) -> None:
    from datetime import date
    from pathlib import Path

    from spancite.evals.freshness import check_fresh

    typer.echo(
        check_fresh(
            Path("evals/reports"),
            Path("evals/freshness-exception.json"),
            date.today(),
            max_age_days=max_age_days,
        )
    )
