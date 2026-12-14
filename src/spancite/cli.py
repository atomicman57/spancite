import typer

from spancite import __version__

app = typer.Typer(no_args_is_help=True)


@app.callback(invoke_without_command=True)
def main(version: bool = typer.Option(False, "--version")) -> None:
    if version:
        typer.echo(__version__)
        raise typer.Exit()


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8080) -> None:
    import uvicorn

    from spancite.api.app import create_app
    from spancite.config import Settings

    uvicorn.run(create_app(Settings()), host=host, port=port)


@app.command()
def ingest(file: str, database: str = "spancite.db") -> None:
    import json
    from pathlib import Path

    from spancite.store.db import initialize
    from spancite.store.ingest import ingest as store_ingest

    path = Path(database)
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
    database: str = "spancite.db",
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
    result = asyncio.run(
        run(
            fixture.incident, Tools(Path(database)), selected, fixture.truth.budgets, time.monotonic
        )
    )
    typer.echo(markdown(result.report))
    if result.report.status in ("failed", "budget_exhausted"):
        raise typer.Exit(1)


@app.command()
def prune(older_than: int, database: str = "spancite.db") -> None:
    from pathlib import Path

    from spancite.store.db import prune as prune_store

    prune_store(Path(database), older_than)


@app.command()
def mcp(database: str = "spancite.db", transport: str = "stdio", port: int = 8081) -> None:
    from pathlib import Path

    from spancite.config import Settings
    from spancite.mcp_server import create_server, http_app

    server = create_server(Path(database))
    if transport == "stdio":
        server.run()
    elif transport == "streamable-http":
        import uvicorn

        settings = Settings()
        token = settings.bearer_token.get_secret_value() if settings.bearer_token else ""
        uvicorn.run(http_app(server, token), host="127.0.0.1", port=port)
    else:
        raise typer.BadParameter("transport must be stdio or streamable-http")
