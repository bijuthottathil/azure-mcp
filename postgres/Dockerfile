# DEMO ONLY: PostgreSQL with made-up data inside. It goes back to that data whenever it restarts in Azure.
# Never build real data into an image: whoever can pull the image can read it.
# Build it from the folder above:  docker build -f postgres/Dockerfile .

# The SQL is the same for every processor, so this part always runs on the one that builds it.
FROM --platform=$BUILDPLATFORM python:3.13-slim AS data
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /bin/uv
WORKDIR /app
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PATH="/app/.venv/bin:$PATH"
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-cache
COPY scripts ./scripts
RUN python -m scripts.export_postgres > /data.sql

FROM postgres:17
ENV POSTGRES_DB=digital_twin
# PostgreSQL runs these once, in this order, when its data folder is empty.
COPY --from=data /data.sql /docker-entrypoint-initdb.d/1-data.sql
COPY postgres/reader.sql /docker-entrypoint-initdb.d/2-reader.sql
