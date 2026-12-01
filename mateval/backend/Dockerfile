# MatEval Backend Dockerfile —— 独立 FastAPI 服务
# 写法照 ontostudio/backend/Dockerfile：uv 基础镜像 + 先拷清单再 sync --frozen（层缓存友好）。
# 构建上下文 = mateval/backend/。

ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.11.1
FROM ${UV_IMAGE} AS uv-source

FROM python:3.12-slim-bookworm

ARG UV_INDEX_URL=https://pypi.org/simple

COPY --from=uv-source /uv /uvx /usr/local/bin/

ENV LANG=C.UTF-8
ENV LC_ALL=C.UTF-8
ENV PYTHONIOENCODING=utf-8
ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml uv.lock ./

# --no-dev: 生产镜像不带 pytest / ruff；--no-install-project: 项目为 virtual 包
RUN --mount=type=cache,target=/root/.cache/uv \
    UV_INDEX_URL="${UV_INDEX_URL}" UV_HTTP_TIMEOUT="${UV_HTTP_TIMEOUT:-600}" \
    uv sync --frozen --no-dev --no-install-project

COPY app ./app
COPY alembic.ini ./alembic.ini
COPY alembic ./alembic

RUN mkdir -p /data/evidence

EXPOSE 8040

CMD ["uv", "run", "--no-sync", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8040"]
