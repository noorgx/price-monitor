# Python services: Scrapy workers (with Chromium for Playwright), scheduler, alert worker, API.
FROM mcr.microsoft.com/playwright/python:v1.66.0-noble
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_LINK_MODE=copy PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY scrapy.cfg ./
COPY db db
COPY monitor monitor
COPY scripts scripts
USER pwuser
