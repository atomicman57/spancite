FROM python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3 AS build
WORKDIR /app
RUN pip install --no-cache-dir uv==0.13.15
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src ./src
RUN uv sync --locked --no-dev --all-extras --no-editable

FROM python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3
ARG VERSION=dev
ENV SPANCITE_VERSION=$VERSION \
    PATH=/app/.venv/bin:$PATH \
    SPANCITE_DATABASE=/data/spancite.db \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/* \
    /usr/local/lib/python3.13/site-packages/pip*
RUN groupadd --gid 10001 spancite && useradd --uid 10001 --gid 10001 --no-create-home spancite \
    && mkdir /data && chown 10001:10001 /data
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY scenarios ./scenarios
COPY evals ./evals
COPY tools ./tools
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/readyz',timeout=2)"]
ENTRYPOINT ["spancite"]
CMD ["serve", "--host", "0.0.0.0"]
