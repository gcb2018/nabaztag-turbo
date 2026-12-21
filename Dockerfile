# Nabaztag Turbo brain: the page (built with Node) and the Python brain in one image.
# Run it with compose.yaml: `docker compose up -d`, then open http://<this computer>:8765.

FROM node:25-slim AS page
WORKDIR /app
RUN corepack enable
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY . .
RUN pnpm build

FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
WORKDIR /app/brain
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY brain/pyproject.toml brain/uv.lock ./
RUN uv sync --no-dev --frozen --no-install-project
COPY brain/ ./
RUN uv sync --no-dev --frozen
COPY --from=page /app/out /app/out
# Settings, keys, history and recordings live in /config: mount a folder there to keep them.
ENV TURBO_CONFIG_DIR=/config TURBO_WEB=/app/out TURBO_LAN=1 PYTHONUNBUFFERED=1
VOLUME /config
EXPOSE 8765
CMD ["/app/brain/.venv/bin/turbo"]
