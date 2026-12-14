import structlog
from opentelemetry import trace
from prometheus_client import CollectorRegistry, Counter, Histogram, generate_latest

registry = CollectorRegistry()
investigations = Counter(
    "spancite_investigations_total", "Investigations", ["status"], registry=registry
)
duration = Histogram(
    "spancite_investigation_duration_seconds", "Elapsed seconds", registry=registry
)
tokens = Counter("spancite_llm_tokens_total", "Provider tokens", ["direction"], registry=registry)
tools = Counter("spancite_tool_calls_total", "Read calls", ["tool", "outcome"], registry=registry)
citations = Counter(
    "spancite_citation_failures_total", "Invalid citations", ["stage"], registry=registry
)
tracer = trace.get_tracer("spancite")
log = structlog.get_logger("spancite")


def setup_logging() -> None:
    structlog.configure(
        processors=[structlog.contextvars.merge_contextvars, structlog.processors.JSONRenderer()]
    )


def metrics() -> bytes:
    return generate_latest(registry)


def configure_tracing(endpoint: str | None = None) -> None:
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider

    provider = TracerProvider(resource=Resource.create({"service.name": "spancite"}))
    if endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
    if isinstance(trace.get_tracer_provider(), trace.ProxyTracerProvider):
        trace.set_tracer_provider(provider)
