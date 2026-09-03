# syntax=docker/dockerfile:1.7

ARG UV_VERSION=0.11.18
FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

FROM python:3.12-slim-bookworm

ARG DEBIAN_MIRROR=http://deb.debian.org/debian
ARG DEBIAN_SECURITY_MIRROR=http://deb.debian.org/debian-security
ARG PYPI_INDEX_URL=https://pypi.org/simple
ARG PYPI_PACKAGE_BASE_URL=https://pypi.org

ENV PATH="/opt/artifex/backend/.venv/bin:${PATH}" \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy

WORKDIR /opt/artifex/backend

COPY --from=uv /uv /uvx /bin/
COPY backend/pyproject.toml backend/uv.lock backend/README.md ./

RUN --mount=type=cache,target=/root/.cache/uv \
    sed -i \
      "s#https://pypi.tuna.tsinghua.edu.cn#${PYPI_PACKAGE_BASE_URL}#g" \
      uv.lock \
    && uv sync \
      --frozen \
      --default-index "${PYPI_INDEX_URL}" \
      --no-dev \
      --no-install-project

RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt/lists,sharing=locked \
    sed -i \
      -e "s|http://deb.debian.org/debian-security|${DEBIAN_SECURITY_MIRROR}|g" \
      -e "s|http://deb.debian.org/debian|${DEBIAN_MIRROR}|g" \
      /etc/apt/sources.list.d/debian.sources \
    && export DEBIAN_FRONTEND=noninteractive \
    && .venv/bin/playwright install-deps chromium

RUN .venv/bin/playwright install chromium

COPY backend/src ./src
COPY backend/alembic.ini ./alembic.ini
COPY backend/tools/neo4j_migrate.py backend/tools/setup_agent_checkpoints.py ./tools/
COPY database /opt/artifex/database

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync \
      --frozen \
      --default-index "${PYPI_INDEX_URL}" \
      --no-dev \
    && groupadd --gid 10001 artifex \
    && useradd --uid 10001 --gid artifex --create-home --shell /usr/sbin/nologin artifex \
    && mkdir -p /opt/artifex/runtime \
    && chown -R artifex:artifex /opt/artifex/runtime \
    && chmod -R a+rX /ms-playwright

EXPOSE 8000

# 启动依赖检查会真实调用每个 LLM profile，单个 profile 最长 timeout × (max_retries + 1)
# （出厂配置 180s，各 profile 并发检查），期间 /api/v1/health 还没开始应答。
# start-period 必须盖住这个上限，否则网络不佳时容器会在真正就绪前被判 unhealthy。
HEALTHCHECK --interval=30s --timeout=5s --start-period=240s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=4).read()"

USER artifex

CMD ["uvicorn", "artifex.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "172.16.0.0/12,127.0.0.1"]
