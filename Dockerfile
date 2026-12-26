# One image for both apps. The command decides which one runs.
FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /bin/uv
WORKDIR /app
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH" HOST=0.0.0.0
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-cache
COPY gateway ./gateway
COPY mcp_servers ./mcp_servers
COPY agents ./agents
COPY scripts/__init__.py scripts/seed.py scripts/seed_digital_twin.py ./scripts/
RUN python -m compileall -q gateway mcp_servers agents && useradd --system app
USER app
CMD ["python", "-m", "gateway.main"]
