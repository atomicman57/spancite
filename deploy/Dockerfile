FROM python:3.15-slim-bookworm@sha256:d774b04182cb28e408cc2857045ca7de23fcd4e813e901ea7c7038c0f43c8017 AS build
WORKDIR /app
RUN pip install --no-cache-dir uv==0.13.15
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src ./src
RUN uv sync --locked --no-dev --all-extras --no-editable

FROM python:3.15-slim-bookworm@sha256:d774b04182cb28e408cc2857045ca7de23fcd4e813e901ea7c7038c0f43c8017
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
