# MatEval 复现执行器镜像。
# 构建上下文 = mateval/sandbox-runner/。
# 该容器是唯一挂载 docker socket 的进程；它只接受「按白名单镜像跑一个固定脚本」的请求。

ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.11.1
FROM ${UV_IMAGE} AS uv-source

FROM python:3.12-slim-bookworm

ARG UV_INDEX_URL=https://pypi.org/simple

COPY --from=uv-source /uv /uvx /usr/local/bin/

ENV LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    PYTHONIOENCODING=utf-8 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml uv.lock ./

RUN --mount=type=cache,target=/root/.cache/uv \
    UV_INDEX_URL="${UV_INDEX_URL}" UV_HTTP_TIMEOUT="${UV_HTTP_TIMEOUT:-600}" \
    uv sync --frozen --no-dev --no-install-project

COPY app ./app

EXPOSE 8041

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=4 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8041/healthz', timeout=4).status == 200 else 1)"

CMD ["uv", "run", "--no-sync", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8041"]
