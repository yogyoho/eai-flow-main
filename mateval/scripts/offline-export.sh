#!/usr/bin/env bash
# MatEval 离线交付包导出（二期设计 §6.5）。
#
# 在**联网**的构建机执行：
#   mateval/scripts/offline-export.sh [--build] [--tag TAG] [OUT_DIR]
#
# 产物（缺省 dist/mateval-offline/）：
#   images/*.tar          后后端、前端、postgres 基础镜像
#   compose/*.yaml        业务总编排 + MatEval 叠加 + 离线覆盖
#   env/.env.example      MatEval 环境变量模板
#   mcp/server.py         只读 MCP 服务（纯标准库，无额外依赖）
#   MANIFEST.txt          镜像、git 版本与导出时间
#   mateval-offline.tar.gz 以上全部
#
# 断网机器：
#   mkdir -p /opt/mateval && tar -xzf mateval-offline.tar.gz -C /opt/mateval
#   cd /opt/mateval && docker load -i images/*.tar && cp env/.env.example .env
#   填 .env 后按 README 启动，健康检查通过即交付完成。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TAG="${MATEVAL_OFFLINE_TAG:-local}"
BUILD=0
POSITIONAL=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --build) BUILD=1; shift ;;
    --tag) TAG="${2:?--tag 需要一个值}"; shift 2 ;;
    --tag=*) TAG="${1#--tag=}"; shift ;;
    -h | --help)
      sed -n '2,26p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    -*) echo "未知参数：$1" >&2; exit 2 ;;
    *) POSITIONAL+=("$1"); shift ;;
  esac
done

OUT="${OUT_DIR:-${POSITIONAL[0]:-$ROOT/dist/mateval-offline}}"

BACKEND_IMAGE="eai-flow-mateval-backend:${TAG}"
FRONTEND_IMAGE="eai-flow-mateval-frontend:${TAG}"
PG_IMAGE="postgres:16-alpine"

echo "==> 输出目录：$OUT"
rm -rf "$OUT"
mkdir -p "$OUT/images" "$OUT/compose" "$OUT/env" "$OUT/mcp"

if [[ "$BUILD" == "1" ]]; then
  echo "==> 构建镜像"
  docker compose -p eai-docker --env-file "$ROOT/.env" \
    -f "$ROOT/docker/docker-compose.mateval.yaml" build mateval-backend mateval-frontend
fi

for image in "$BACKEND_IMAGE" "$FRONTEND_IMAGE" "$PG_IMAGE"; do
  if ! docker image inspect "$image" >/dev/null 2>&1; then
    echo "缺少镜像：$image。先构建（--build）或 docker pull $PG_IMAGE" >&2
    exit 1
  fi
done

echo "==> 导出镜像"
docker save "$BACKEND_IMAGE" -o "$OUT/images/mateval-backend.tar"
docker save "$FRONTEND_IMAGE" -o "$OUT/images/mateval-frontend.tar"
docker save "$PG_IMAGE" -o "$OUT/images/postgres-16-alpine.tar"

echo "==> 复制编排与模板"
cp "$ROOT/docker/docker-compose.business.yaml" "$OUT/compose/"
cp "$ROOT/docker/docker-compose.mateval.yaml" "$OUT/compose/"
cp "$ROOT/docker/docker-compose.mateval.offline.yaml" "$OUT/compose/"
cp "$ROOT/mateval/deploy/.env.example" "$OUT/env/.env.example"
cp "$ROOT/mateval/deploy/README-offline.md" "$OUT/README.md"
cp "$ROOT/mateval/mcp/server.py" "$OUT/mcp/server.py"

GIT_REV="$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown)"
cat >"$OUT/MANIFEST.txt" <<EOF
MatEval 离线交付包
导出时间：$(date -u +%Y-%m-%dT%H:%M:%SZ)
git：${GIT_REV}
镜像：
  ${BACKEND_IMAGE}
  ${FRONTEND_IMAGE}
  ${PG_IMAGE}
说明：
  数据库需在 business-db 上存在 mateval 库；mateval-db-init 会在首次启动时创建。
  迁移由 mateval-migrate 一次性执行（alembic upgrade head），失败则后端不启动。
EOF

echo "==> 打包"
tar -czf "$ROOT/dist/mateval-offline.tar.gz" -C "$(dirname "$OUT")" "$(basename "$OUT")"
echo "完成：$ROOT/dist/mateval-offline.tar.gz"
