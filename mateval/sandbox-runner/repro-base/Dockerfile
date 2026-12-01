# 复现运行时基线镜像（白名单缺省项）。
# 构建：docker build -f repro-base/Dockerfile -t mateval-repro-python:3.12.7-r1 repro-base
#
# 为什么不直接用 all-in-one-sandbox：那是给 Agent 用的通用工作站（13.1 GB，带浏览器/
# VNC/Jupyter），而复现只需要「固定版本的 Python + 数值栈」。镜像钉到具体 tag，
# 是为了让「同一份快照换个时间重跑」真的能复述出同一个环境。

ARG PYTHON_IMAGE=python:3.12.7-slim-bookworm
FROM ${PYTHON_IMAGE}

ARG PIP_INDEX_URL=https://pypi.org/simple

ENV LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONIOENCODING=utf-8 \
    MPLBACKEND=Agg

# 版本全部钉死：复现评价比的是「同一环境能否复算出同一结果」，依赖版本必须可复述。
RUN pip install --no-cache-dir --index-url "${PIP_INDEX_URL}" \
    numpy==2.1.3 \
    pandas==2.2.3 \
    scipy==1.14.1 \
    scikit-learn==1.5.2

# 执行器以 65534:65534（nobody）运行，工作目录必须由它可写。
RUN mkdir -p /work && chown 65534:65534 /work

USER 65534:65534
WORKDIR /work
