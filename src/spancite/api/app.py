import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import date
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse
from structlog.contextvars import bind_contextvars, clear_contextvars

from spancite.agent.budget import Limits
from spancite.agent.loop import investigate
from spancite.agent.prompt import prompt_hash
from spancite.agent.render import markdown
from spancite.agent.report import Incident, Report
from spancite.config import Settings
from spancite.http_security import BearerMiddleware
from spancite.otlp.decode import PayloadTooLarge, decode
from spancite.providers.base import Provider
from spancite.providers.pricing import PricedProvider, SpendBudget, load_prices
from spancite.providers.replay import ReplayProvider
from spancite.store.db import connection, initialize
from spancite.store.ingest import ingest
from spancite.store.investigations import persist, recover
from spancite.telemetry import (
    citations,
    configure_tracing,
    duration,
    investigations,
    log,
    metrics,
    setup_logging,
    tokens,
    tracer,
)
from spancite.tools.registry import Tools


def create_app(settings: Settings, factory: Callable[[], Provider] | None = None) -> FastAPI:
    if settings.bearer_token is None or not settings.bearer_token.get_secret_value():
        raise ValueError("Set SPANCITE_BEARER_TOKEN before serving HTTP")
    tasks: set[asyncio.Task[None]] = set()
    spend = SpendBudget(settings.daily_max_cost_usd, daily=True, database=settings.database)

    def configured_provider() -> Provider:
        if settings.provider == "replay":
            return ReplayProvider(settings.replay_directory)
        provider: Provider
        if settings.provider == "anthropic":
            from spancite.providers.anthropic import AnthropicProvider

            provider = AnthropicProvider(settings.model)
        else:
            from spancite.providers.openai import OpenAIProvider

            provider = OpenAIProvider(settings.model)
        return PricedProvider(
            provider,
            settings.model,
            load_prices(settings.prices_file, settings.model, date.today()),
            spend,
        )

    provider_factory = factory or configured_provider
    limits = Limits(max_cost_usd=settings.max_cost_usd)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        initialize(settings.database)
        recover(settings.database)
        setup_logging()
        configure_tracing(settings.otlp_endpoint)
        yield
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    app = FastAPI(title="SpanCite", version="0.0.0", lifespan=lifespan)
    app.add_middleware(
        BearerMiddleware,
        token=settings.bearer_token.get_secret_value(),
        max_body_bytes=settings.max_body_bytes,
        otlp_requests_per_second=settings.otlp_requests_per_second,
    )

    @app.get("/healthz")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    def ready() -> dict[str, str]:
        with connection(settings.database, readonly=True) as db:
            db.execute("SELECT count(*) FROM spans").fetchone()
        return {"status": "ready"}

    @app.get("/metrics")
    def metric_route() -> Response:
        return Response(metrics(), media_type="text/plain; version=0.0.4")

    async def receive(request: Request, signal: str) -> JSONResponse:
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            raise HTTPException(415, "Use OTLP/HTTP JSON; configure collector encoding: json")
        encoding = request.headers.get("content-encoding", "")
        if encoding not in ("", "gzip"):
            raise HTTPException(415, "Only gzip or uncompressed JSON supported")
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > settings.max_body_bytes:
                raise HTTPException(413, "body exceeds cap")
        try:
            payload = decode(
                bytes(body), compressed=encoding == "gzip", cap=settings.max_body_bytes
            )
            result = await asyncio.to_thread(ingest, settings.database, payload, signal)
        except PayloadTooLarge as error:
            raise HTTPException(413, str(error)) from error
        except (ValueError, TypeError, AttributeError, KeyError, OSError) as error:
            raise HTTPException(400, "Malformed OTLP JSON") from error
        return JSONResponse(result)

    @app.post("/v1/traces")
    async def traces(request: Request) -> JSONResponse:
        return await receive(request, "traces")

    @app.post("/v1/logs")
    async def logs(request: Request) -> JSONResponse:
        return await receive(request, "logs")

    @app.post("/api/incidents", status_code=201)
    def incident_route(incident: Incident) -> dict[str, str]:
        ident = uuid.uuid4().hex
        with connection(settings.database) as db:
            db.execute(
                "INSERT INTO incidents VALUES (?,?,?,?,?,?)",
                (
                    ident,
                    incident.title,
                    incident.start,
                    incident.end,
                    incident.hint,
                    time.time_ns(),
                ),
            )
        return {"incident_id": ident}

    async def run(ident: str, incident: Incident, provider: Provider) -> None:
        bind_contextvars(investigation_id=ident)
        started = time.monotonic()
        try:
            with tracer.start_as_current_span("invoke_agent spancite") as span:
                span.set_attribute("gen_ai.operation.name", "invoke_agent")
                span.set_attribute("gen_ai.agent.name", "spancite")
                bind_contextvars(trace_id=f"{span.get_span_context().trace_id:032x}")
                result = await investigate(
                    incident, Tools(settings.database), provider, limits, time.monotonic
                )
            await asyncio.to_thread(persist, settings.database, ident, result, time.time_ns())
            investigations.labels(result.report.status).inc()
            tokens.labels("input").inc(result.usage.input_tokens)
            tokens.labels("output").inc(result.usage.output_tokens)
            citations.labels("raw").inc(result.raw.invalid if result.raw else 0)
            log.info("investigation_finished", status=result.report.status)
        except asyncio.CancelledError:
            with connection(settings.database) as db:
                db.execute(
                    "UPDATE investigations SET status='failed',verification=? "
                    "WHERE investigation_id=?",
                    ('{"error":"interrupted"}', ident),
                )
            raise
        except Exception:
            with connection(settings.database) as db:
                db.execute(
                    "UPDATE investigations SET status='failed',verification=? "
                    "WHERE investigation_id=?",
                    ('{"error":"internal"}', ident),
                )
            log.error("investigation_failed")
        finally:
            duration.observe(time.monotonic() - started)
            clear_contextvars()

    @app.post("/api/incidents/{incident_id}/investigate", status_code=202)
    async def start(incident_id: str) -> dict[str, str]:
        if len(tasks) >= settings.max_concurrency:
            raise HTTPException(429, "Investigator capacity reached; retry later")
        with connection(settings.database) as db:
            row = db.execute(
                "SELECT * FROM incidents WHERE incident_id=?", (incident_id,)
            ).fetchone()
            if not row:
                raise HTTPException(404, "incident not found")
            incident = Incident(
                title=row["title"],
                start=row["window_start_ns"],
                end=row["window_end_ns"],
                hint=row["hint"],
            )
            provider = provider_factory()
            ident = uuid.uuid4().hex
            db.execute(
                "INSERT INTO investigations VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    ident,
                    incident_id,
                    "running",
                    provider.name,
                    "",
                    prompt_hash(str(getattr(provider, "model", ""))),
                    limits.model_dump_json(),
                    "{}",
                    None,
                    None,
                    time.time_ns(),
                    None,
                ),
            )
        task = asyncio.create_task(run(ident, incident, provider))
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        return {"investigation_id": ident}

    @app.get("/api/investigations/{investigation_id}")
    def get_investigation(investigation_id: str) -> dict[str, Any]:
        with connection(settings.database, readonly=True) as db:
            row = db.execute(
                "SELECT * FROM investigations WHERE investigation_id=?", (investigation_id,)
            ).fetchone()
            if not row:
                raise HTTPException(404, "investigation not found")
            data = dict(row)
            data["steps"] = [
                dict(s)
                for s in db.execute(
                    "SELECT step_no,kind,name,response FROM steps "
                    "WHERE investigation_id=? ORDER BY step_no",
                    (investigation_id,),
                )
            ]
        for key in ("report", "verification", "usage", "budget"):
            data[key] = json.loads(data[key]) if data[key] else None
        return data

    @app.get("/api/incidents/{incident_id}/report", response_model=None)
    def get_report(incident_id: str, request: Request) -> Any:
        with connection(settings.database, readonly=True) as db:
            row = db.execute(
                "SELECT report FROM investigations WHERE incident_id=? "
                "AND report IS NOT NULL ORDER BY finished_ns DESC LIMIT 1",
                (incident_id,),
            ).fetchone()
        if not row:
            raise HTTPException(404, "report not found")
        report = Report.model_validate_json(row[0])
        if "text/markdown" in request.headers.get("accept", ""):
            return PlainTextResponse(markdown(report), media_type="text/markdown")
        return report

    return app
